#!/usr/bin/env python3
"""Check a local AI Producer workspace without network, media decoding, or rendering."""

import argparse
from fnmatch import fnmatchcase
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit
from caption_carry import caption_refusal_fields
from caption_word_ids import refusal_fields
from editing_script_sync import EDITING_SCRIPT, RAW_AUDIO, _source_path, sync_workspace, validate_workspace
import plan_check
import root_boxes
import source_files
import speaker_effects

CSS_URL = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.I)

# What the service accepts, by extension. Any other type, a script or an .svg included, is
# rejected at signing and refused at commit as unpromotable_type; vector graphics go inline
# in the HTML, and scripts are the ones the project already carries.
PROMOTABLE_SUFFIXES = {
    ".html", ".htm", ".css", ".json",
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif",
    ".woff", ".woff2", ".ttf", ".otf",
    ".mp4", ".mov", ".webm",
    ".mp3", ".wav", ".m4a", ".ogg",
}

# Files the service writes in the same commit that first names them, so a document may load
# one before it exists locally or in the workspace.
SERVICE_WRITTEN = ("public/vendor/three.min.js", speaker_effects.ENGINE)

# A target whose workspace already holds files the service put there ships their list beside
# this script, as glob patterns from the workspace root: the hosted session's project holds
# AIP's runtime scripts and the timeline's waveform peaks. One standing in the tree is the
# service's, so the type check passes it; a missing one is still a missing reference unless
# declared. A target without the list holds none.
SERVICE_FILES = Path(__file__).with_name("service_files.json")


def service_file_patterns():
    if not SERVICE_FILES.is_file():
        return ()
    return tuple(json.loads(SERVICE_FILES.read_text(encoding="utf-8"))["present"])

# The commit's code-drawn rules, judged on a document whose script paints a canvas; the
# composition skill's code-drawn reference explains each code. Comments never count, and
# the clock and determinism rules skip string literals too.
JS_STRING_OR_COMMENT = re.compile(
    r"(?P<str>\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)"
    r"|(?P<block>/\*.*?\*/)|(?P<line>//[^\n]*)", re.S)
DRAWS = re.compile(r"\.\s*getContext\s*\(|\bWebGLRenderer\s*\(")
WEBGL = re.compile(r"""\.\s*getContext\s*\(\s*(['"`])(?:experimental-)?webgl2?\1|\bWebGLRenderer\s*\(""")
RELEASE = re.compile(r"\b(?:loseContext|forceContextLoss)\s*\(")
CLOCK = re.compile(r"\b(?:requestAnimationFrame|setAnimationLoop|setTimeout|setInterval)\b")
NONDETERMINISTIC = re.compile(
    r"\bMath\s*\.\s*random\b|\bDate\s*\.\s*now\b|\bnew\s+Date\b|\bperformance\s*\.\s*now\b")
THREE_SRC = re.compile(r"(?:^|/)three(?:\.min)?\.js$")
# A read of the global that tests it; a bare `const T = window.THREE` at the top level does not.
THREE_GUARD = re.compile(
    r"!\s*window\s*\.\s*THREE\b|\bif\s*\(\s*window\s*\.\s*THREE\b"
    r"|\bwindow\s*\.\s*THREE\s*(?:&&|\|\||\?(?!\.)|[!=]==?)|\btypeof\s+(?:window\s*\.\s*)?THREE\b")
# The `type` values a browser runs as JavaScript, compared without MIME parameters.
EXECUTABLE_SCRIPT_TYPES = {
    "", "module", "application/ecmascript", "application/javascript", "application/x-ecmascript",
    "application/x-javascript", "text/ecmascript", "text/javascript", "text/javascript1.0",
    "text/javascript1.1", "text/javascript1.2", "text/javascript1.3", "text/javascript1.4",
    "text/javascript1.5", "text/jscript", "text/livescript", "text/x-ecmascript", "text/x-javascript",
}


# The files a root speaker `<audio src>` may play: a video's recorded voice or its Enhance voice copy, and
# the addresses the delivery mix writes and repoints it at. Finishing repoints it at the mix of the
# recorded voice, so any other file there is replaced unheard.
MIX_AUDIO = re.compile(r"out/audio/(?:voice-)?[0-9a-f]+\.m4a|out/final_audio\.m4a")
UNMANAGED_SPEAKER_AUDIO = (
    "The speaker <audio src> plays {!r}, a file the delivery mix does not own. The speaker's sound is the "
    "delivery mix: finishing points this src at a mix of the project's recorded voice, so a custom audio "
    "file here is replaced without notice and never heard in the export. Keep it on the recorded voice "
    "(public/source.mp3, public/source.enhanced.mp3, or public/sources/<id>.mp3 for a later video).")


def unmanaged_speaker_audio(elements):
    """One error per local file a root speaker `<audio>` plays that the delivery mix would replace.
    The timeline's own audio tracks (`track-audio`) and other audio elements are not the speaker's."""
    errors = []
    for tag, attrs, depth in elements:
        classes = (attrs.get("class") or "").split()
        if (tag != "audio" or depth or "track-audio" in classes
                or not (attrs.get("id") == "speaker-audio" or source_files.SPEAKER_CLIP in classes)):
            continue
        src = attrs.get("src") or ""
        parts = urlsplit(src)
        path = _source_path(src)
        if (not path or src.startswith(("#", "data:")) or parts.scheme or parts.netloc or path in RAW_AUDIO
                or source_files.LATER_VOICE.match(path) or MIX_AUDIO.fullmatch(path)):
            continue
        item = {"code": "unmanaged_speaker_audio_src", "file": "index.html", "attribute": "src", "actual": src,
                "message": UNMANAGED_SPEAKER_AUDIO.format(src)}
        if item not in errors:
            errors.append(item)
    return errors


class Document(HTMLParser):
    def __init__(self):
        super().__init__()
        self.elements = []
        self.styles = []
        self.scripts = []
        self.motion_scripts = []
        self.motion_open = False
        self.in_style = False
        self.in_script = False
        self.template_depth = 0

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "template":
            self.template_depth += 1
        self.elements.append((tag, values, self.template_depth))
        if "style" in values:
            self.styles.append(values["style"] or "")
        if tag == "style":
            self.in_style = True
        if tag == "script" and "src" not in values:
            declared = (values.get("type") or "").split(";", 1)[0].strip().lower()
            self.in_script = declared in EXECUTABLE_SCRIPT_TYPES
            if self.in_script and "data-aip-motion" in values and not self.template_depth:
                self.motion_scripts.append([values["data-aip-motion"] or "", ""])
                self.motion_open = True

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "style":
            self.in_style = False
        if tag == "script":
            self.in_script = False
            self.motion_open = False
        if tag == "template":
            self.template_depth = max(0, self.template_depth - 1)

    def handle_data(self, data):
        if self.in_style:
            self.styles.append(data)
        if self.in_script:
            self.scripts.append(data)
            if self.motion_scripts and self.motion_open:
                self.motion_scripts[-1][1] += data


def code_drawn(doc):
    """The code-drawn error and warning codes one parsed document earns."""
    source = "\n".join(doc.scripts)
    with_strings = JS_STRING_OR_COMMENT.sub(lambda match: match.group("str") or " ", source)
    code = JS_STRING_OR_COMMENT.sub(" ", source)
    draws = DRAWS.search(with_strings) is not None
    loads_three = any(tag == "script" and THREE_SRC.search((attrs.get("src") or "").split("?")[0])
        for tag, attrs, _ in doc.elements)
    errors, warnings = [], []
    if draws and CLOCK.search(code):
        errors.append("code_drawn_clock")
    if WEBGL.search(with_strings) and not RELEASE.search(code):
        errors.append("webgl_context_not_released")
    if loads_three and not THREE_GUARD.search(code):
        warnings.append("three_used_before_load")
    if draws and NONDETERMINISTIC.search(code):
        warnings.append("code_drawn_nondeterministic")
    return errors, warnings


def check(root, remote_files=()):
    root = Path(root).resolve()
    errors, warnings = [], []
    documents = {}
    declared = set()

    def issue(collection, code, path=None, attribute=None, **detail):
        item = {"code": code}
        if path is not None:
            item["file"] = path.relative_to(root).as_posix()
        if attribute:
            item["attribute"] = attribute
        item.update(detail)
        if item not in collection:
            collection.append(item)

    declared.update((root / name).resolve() for name in SERVICE_WRITTEN)
    for name in remote_files:
        if name.startswith("render-engine/"):
            name = name[len("render-engine/"):]
        candidate = (root / name).resolve()
        if urlsplit(name).scheme or not candidate.is_relative_to(root):
            issue(errors, "invalid_service_file")
        else:
            declared.add(candidate)

    def reference(value, owner, attribute, base=None):
        """Resolve one reference. Media, images, stylesheets and data-* references in
        an HTML document resolve from the root, whichever directory holds it, because
        the editor mounts a composition's template into index.html. A script src and
        a url() in a .css file resolve from their own file, as the export's page load
        and CSS do (the editor re-points a composition's vendor script by file name)."""
        if not value or value.startswith(("#", "data:")):
            return None
        parts = urlsplit(value)
        if parts.scheme or parts.netloc:
            issue(errors, "remote_reference_unsupported", owner, attribute)
            return None
        candidate = ((base or root) / unquote(parts.path)).resolve()
        if not candidate.is_relative_to(root):
            issue(errors, "reference_outside_workspace", owner, attribute)
            return None
        if not candidate.is_file() and candidate not in declared:
            issue(errors, "missing_local_reference", owner, attribute)
        return candidate

    service_files = service_file_patterns()
    for path in sorted(root.rglob("*")):
        # Hidden entries are editor and OS metadata, never part of a publication.
        if not path.is_file() or any(part.startswith(".") for part in path.relative_to(root).parts):
            continue
        suffix = path.suffix.lower()
        relative = path.relative_to(root).as_posix()
        if (suffix not in PROMOTABLE_SUFFIXES and path.resolve() not in declared
                and not any(fnmatchcase(relative, pattern) for pattern in service_files)):
            issue(errors, "unpromotable_type", path)
            continue
        if suffix not in {".html", ".css"}:
            continue
        if not path.resolve().is_relative_to(root):
            issue(errors, "symlink_outside_workspace", path)
            continue
        try:
            source = path.read_text(encoding="utf-8")
        except (UnicodeError, OSError):
            issue(errors, "unreadable_text", path)
            continue
        if suffix == ".css":
            for match in CSS_URL.finditer(source):
                reference(match[2], path, "css-url", base=path.parent)
            continue
        doc = Document()
        doc.feed(source)
        documents[path] = doc
        drawn_errors, drawn_warnings = code_drawn(doc)
        for code in drawn_errors:
            issue(errors, code, path)
        for code in drawn_warnings:
            issue(warnings, code, path)
        for tag, attrs, depth in doc.elements:
            for key in ("src", "href", "data-composition-src", "data-pip-src"):
                if key in attrs:
                    reference(attrs[key], path, key, base=path.parent if tag == "script" else None)
            for key in ("data-start", "data-media-start", "data-duration"):
                if key not in attrs:
                    continue
                try:
                    number = float(attrs[key])
                    valid = math.isfinite(number) and (number > 0 if key == "data-duration" else number >= 0)
                except (ValueError, TypeError):
                    valid = False
                if not valid:
                    issue(errors, "invalid_timing", path, key)
            if tag == "video" and (path != root / "index.html" or depth):
                issue(warnings, "nested_video_requires_player_validation", path)
        for style in doc.styles:
            for match in CSS_URL.finditer(style):
                reference(match[2], path, "css-url")

    index = documents.get(root / "index.html")
    stages = [] if index is None else [attrs for _, attrs, depth in index.elements
        if attrs.get("id") == "stage" and depth == 0]
    if len(stages) != 1 or stages[0].get("data-composition-id") != "finecut-root":
        issue(errors, "missing_or_invalid_root")
    if index is not None:
        for tag, attrs, depth in index.elements:
            if (not depth and tag in {"video", "audio"}
                    and "speaker-clip" in (attrs.get("class") or "").split()
                    and attrs.get("preload") != "none"):
                issue(warnings, "speaker_clip_eager_preload", root / "index.html")
        # Root videos a grid or split stacks in one box: the commit's root_clips_share_box warning.
        # Advice, never a reason the rest of preflight cannot answer: a tree it cannot judge says so.
        try:
            groups = root_boxes.shared_boxes(root, (root / "index.html").read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError, RecursionError):
            issue(warnings, "root_clips_share_box_unchecked", root / "index.html")
            groups = []
        for group in groups:
            issue(warnings, root_boxes.RULE, root / "index.html", clips=group)
        effect_codes = speaker_effects.check(index.elements, index.motion_scripts)
        for code in effect_codes or speaker_effects.sample(index.elements, index.motion_scripts):
            if code == "speaker_effect_anchor_mismatch":
                for detail in speaker_effects.anchor_mismatches(index.elements):
                    issue(errors, code, root / "index.html", **detail)
            else:
                issue(errors, code, root / "index.html")
        # A project cut from several videos: the commit's own refusals, element by element.
        for item in (unmanaged_speaker_audio(index.elements)
                     + source_files.issues(index.elements, source_files.read_script(root))):
            if item not in errors:
                errors.append(item)
    for path, doc in documents.items():
        for _, attrs, _ in doc.elements:
            if "data-composition-src" not in attrs:
                continue
            target = reference(attrs["data-composition-src"], path, "data-composition-src")
            child = documents.get(target)
            if child is None:
                # The caption layer the service built and staged is declared with
                # --remote-file and cannot be read here, so it is reported as a warning.
                # Every other missing composition, declared or not, stays an error: its
                # id and contents were never checked.
                service_caption = (target is not None and target in declared
                    and attrs.get("data-composition-id") == "narrator-captions")
                issue(warnings if service_caption else errors, "composition_not_locally_inspectable", path)
                continue
            identifier = attrs.get("data-composition-id")
            matches = [values for _, values, depth in child.elements
                if depth > 0 and identifier and values.get("data-composition-id") == identifier]
            if len(matches) != 1:
                issue(errors, "composition_id_mismatch", path)
    script = root / EDITING_SCRIPT
    if script.exists() or script in declared:
        try:
            validate_workspace(root)
        except (ValueError, OSError, UnicodeError) as error:
            code = str(error) if isinstance(error, ValueError) else "editing_script_unreadable"
            issue(errors, code, script, **refusal_fields(error), **caption_refusal_fields(error))
    result = {"ok": not errors, "html_files": len(documents), "errors": errors, "warnings": warnings,
              "scope": "Static checks only; no playback, editability, or export validation."}
    # A new project's plan sits beside the workspace; holding the edit to it never blocks the
    # publication, because the plan's own rules decide which choice gives way in a conflict.
    plan = plan_check.plan_path(root)
    if index is not None and plan.is_file():
        try:
            result["plan"] = plan_check.check(plan, index.elements)
        except Exception as error:  # a malformed brief must never cost the workspace its own checks
            result["plan"] = [{"check": "brief", "ok": False,
                               "detail": f"{plan_check.PLAN_FILE} could not be checked ({type(error).__name__})"}]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--remote-file", action="append", default=[],
                        help="Workspace-relative file confirmed staged by the service; repeat per file")
    parser.add_argument("--sync-editing-script", action="store_true",
                        help="Name the speaker clips in index.html and synchronize the fetched editing document "
                             "before checking; upload each file synchronized_files lists with index.html")
    args = parser.parse_args()
    synchronized_files = None
    if args.sync_editing_script:
        try:
            synchronized_files = sync_workspace(args.workspace)["files"]
        except (ValueError, OSError, UnicodeError) as error:
            code = str(error) if isinstance(error, ValueError) else "editing_script_unreadable"
            errors = [{"code": code, **refusal_fields(error), **caption_refusal_fields(error)}]
            # The sync refuses a hand-made speaker audio file under its own code; say why it is refused.
            try:
                doc = Document()
                doc.feed((args.workspace / "index.html").read_text(encoding="utf-8"))
                errors += unmanaged_speaker_audio(doc.elements)
            except (OSError, UnicodeError):
                pass
            print(json.dumps({"ok": False, "errors": errors, "warnings": []}))
            return 1
    result = check(args.workspace, args.remote_file)
    if synchronized_files is not None:
        result["synchronized_files"] = synchronized_files
    print(json.dumps(result, separators=(",", ":")))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Check a local AI Producer workspace without network, media decoding, or rendering."""

import argparse
import json
import math
import re
from fnmatch import fnmatchcase
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

import full_cover_ground
import plan_check
import plan_receipt
import raw_css_text
import root_boxes
import source_files
import speaker_clip_styles
import speaker_effects
import stroke_visibility
from caption_carry import caption_refusal_fields
from caption_word_ids import refusal_fields
from editing_script_sync import (
    EDITING_SCRIPT,
    RAW_AUDIO,
    sync_workspace,
    validate_workspace,
)
from sync_sources import _source_path, _voice_path

CSS_URL = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.IGNORECASE)

PROMOTABLE_SUFFIXES = {
    ".html",
    ".htm",
    ".css",
    ".json",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".avif",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
    ".mp4",
    ".mov",
    ".webm",
    ".mp3",
    ".wav",
    ".m4a",
    ".ogg",
}

SERVICE_WRITTEN = ("public/vendor/three.min.js", speaker_effects.ENGINE)

SERVICE_FILES = Path(__file__).with_name("service_files.json")
# The export's frozen copy of the tree, written by the service and never published from here.
EXPORT_SNAPSHOT = ("out", "export-snapshot")


def service_file_patterns():
    if not SERVICE_FILES.is_file():
        return ()
    return tuple(json.loads(SERVICE_FILES.read_text(encoding="utf-8"))["present"])


# the clock and determinism rules skip string literals too.
JS_STRING_OR_COMMENT = re.compile(
    r"(?P<str>\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)"
    r"|(?P<block>/\*.*?\*/)|(?P<line>//[^\n]*)",
    re.DOTALL,
)
DRAWS = re.compile(r"\.\s*getContext\s*\(|\bWebGLRenderer\s*\(")
WEBGL = re.compile(r"""\.\s*getContext\s*\(\s*(['"`])(?:experimental-)?webgl2?\1|\bWebGLRenderer\s*\(""")
RELEASE = re.compile(r"\b(?:loseContext|forceContextLoss)\s*\(")
CLOCK = re.compile(r"\b(?:requestAnimationFrame|setAnimationLoop|setTimeout|setInterval)\b")
NONDETERMINISTIC = re.compile(r"\bMath\s*\.\s*random\b|\bDate\s*\.\s*now\b|\bnew\s+Date\b|\bperformance\s*\.\s*now\b")
THREE_SRC = re.compile(r"(?:^|/)three(?:\.min)?\.js$")
THREE_GUARD = re.compile(
    r"!\s*window\s*\.\s*THREE\b|\bif\s*\(\s*window\s*\.\s*THREE\b"
    r"|\bwindow\s*\.\s*THREE\s*(?:&&|\|\||\?(?!\.)|[!=]==?)|\btypeof\s+(?:window\s*\.\s*)?THREE\b"
)
EXECUTABLE_SCRIPT_TYPES = {
    "",
    "module",
    "application/ecmascript",
    "application/javascript",
    "application/x-ecmascript",
    "application/x-javascript",
    "text/ecmascript",
    "text/javascript",
    "text/javascript1.0",
    "text/javascript1.1",
    "text/javascript1.2",
    "text/javascript1.3",
    "text/javascript1.4",
    "text/javascript1.5",
    "text/jscript",
    "text/livescript",
    "text/x-ecmascript",
    "text/x-javascript",
}


MIX_AUDIO = re.compile(r"out/audio/(?:voice-)?[0-9a-f]+\.m4a|out/final_audio\.m4a")
UNMANAGED_SPEAKER_AUDIO = (
    "The speaker <audio src> plays {!r}, a file the delivery mix does not own: finishing points this src at a mix "
    "of the recorded voice, so a custom file here is replaced without notice. Keep it on public/source.mp3, "
    "public/source.enhanced.mp3, or public/sources/<id>.mp3 for a later video. For a changed voice the user asked "
    "for, save the file under public/audio/derived/ and mount it in compositions/editing-script.json: mute the "
    'span with muteRanges on the t-av track, and add a type "audio" track with "ownLevel": true, "ducks": false.'
)


UNDRIVEN_NESTED_VIDEO = (
    "This <video> sits inside a composition, and the web preview plays a nested video only as a "
    "data-pip-src view or as managed footage, so this one stays on its first frame in the preview. "
    "Do one of these: move it to a root clip on its own track in index.html; wire it as a "
    "data-pip-src view with no src; or keep it nested as managed footage with src, "
    'class="clip", data-start, data-duration and data-media-start.'
)


def preview_drives_nested_video(elements, index):
    """Whether the web preview has a driver for the nested <video> at *index*: a data-pip-src view, or
    footage with class="clip", data-start and a file in src or a <source> child."""
    attrs = elements[index][1]
    if "data-pip-src" in attrs:
        return True
    if "clip" not in (attrs.get("class") or "").split() or "data-start" not in attrs:
        return False
    sources = [attrs.get("src")]
    for tag, child, _ in elements[index + 1 :]:
        if tag != "source":
            break
        sources.append(child.get("src"))
    return any(src and not src.startswith("data:") for src in sources)


def unmanaged_speaker_audio(elements):
    errors = []
    for tag, attrs, depth in elements:
        classes = (attrs.get("class") or "").split()
        if (
            tag != "audio"
            or depth
            or "track-audio" in classes
            or not (attrs.get("id") == "speaker-audio" or source_files.SPEAKER_CLIP in classes)
        ):
            continue
        src = attrs.get("src") or ""
        parts = urlsplit(src)
        path = _source_path(src)
        if (
            not path
            or src.startswith(("#", "data:"))
            or parts.scheme
            or parts.netloc
            or _voice_path(path) in RAW_AUDIO
            or source_files.LATER_VOICE.match(path)
            or MIX_AUDIO.fullmatch(path)
        ):
            continue
        item = {
            "code": "unmanaged_speaker_audio_src",
            "file": "index.html",
            "attribute": "src",
            "actual": src,
            "message": UNMANAGED_SPEAKER_AUDIO.format(src),
        }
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
    source = "\n".join(doc.scripts)
    with_strings = JS_STRING_OR_COMMENT.sub(lambda match: match.group("str") or " ", source)
    code = JS_STRING_OR_COMMENT.sub(" ", source)
    draws = DRAWS.search(with_strings) is not None
    loads_three = any(
        tag == "script" and THREE_SRC.search((attrs.get("src") or "").split("?")[0]) for tag, attrs, _ in doc.elements
    )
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


def _add_issue(root, collection, code, path=None, attribute=None, **detail):
    item = {"code": code}
    if path is not None:
        item["file"] = path.relative_to(root).as_posix()
    if attribute:
        item["attribute"] = attribute
    item.update(detail)
    if item not in collection:
        collection.append(item)


def _check_reference(state, value, owner, attribute, base=None):
    root, declared, errors, _warnings = state
    if not value or value.startswith(("#", "data:")):
        return None
    parts = urlsplit(value)
    if parts.scheme or parts.netloc:
        _add_issue(root, errors, "remote_reference_unsupported", owner, attribute)
        return None
    candidate = ((base or root) / unquote(parts.path)).resolve()
    if not candidate.is_relative_to(root):
        _add_issue(root, errors, "reference_outside_workspace", owner, attribute)
        return None
    if not candidate.is_file() and candidate not in declared:
        _add_issue(root, errors, "missing_local_reference", owner, attribute)
    return candidate


def _check_element_timing(root, path, attrs, errors):
    for key in ("data-start", "data-media-start", "data-duration"):
        if key not in attrs:
            continue
        try:
            number = float(attrs[key])
            valid = math.isfinite(number) and (number > 0 if key == "data-duration" else number >= 0)
        except (ValueError, TypeError):
            valid = False
        if not valid:
            _add_issue(root, errors, "invalid_timing", path, key)


def _check_html_document(state, path, source):
    root, _declared, errors, warnings = state
    doc = Document()
    doc.feed(source)
    drawn_errors, drawn_warnings = code_drawn(doc)
    for code in drawn_errors:
        _add_issue(root, errors, code, path)
    for code in drawn_warnings:
        _add_issue(root, warnings, code, path)
    for position, (tag, attrs, depth) in enumerate(doc.elements):
        for key in ("src", "href", "data-composition-src", "data-pip-src"):
            if key in attrs:
                _check_reference(
                    state,
                    attrs[key],
                    path,
                    key,
                    base=path.parent if tag == "script" else None,
                )
        _check_element_timing(root, path, attrs, errors)
        if tag == "video" and (path != root / "index.html" or depth):
            if preview_drives_nested_video(doc.elements, position):
                _add_issue(root, warnings, "nested_video_requires_player_validation", path)
            else:
                detail = {"id": attrs["id"]} if attrs.get("id") else {}
                _add_issue(
                    root,
                    errors,
                    "nested_video_requires_player_validation",
                    path,
                    message=UNDRIVEN_NESTED_VIDEO,
                    **detail,
                )
    for style in doc.styles:
        for match in CSS_URL.finditer(style):
            _check_reference(state, match[2], path, "css-url")
    findings = raw_css_text.check_html(source)
    if path.relative_to(root).parts[:1] == ("compositions",):
        findings += stroke_visibility.check_html(source) + full_cover_ground.check_html(source)
    for finding in findings:
        _add_issue(root, errors, finding["code"], path, **{k: v for k, v in finding.items() if k != "code"})
    return doc


def _scan_workspace_files(state):
    root, declared, errors, _warnings = state
    documents = {}
    service_files = service_file_patterns()
    for path in sorted(root.rglob("*")):
        parts = path.relative_to(root).parts
        if not path.is_file() or parts[:2] == EXPORT_SNAPSHOT or any(part.startswith(".") for part in parts):
            continue
        suffix = path.suffix.lower()
        relative = path.relative_to(root).as_posix()
        if (
            suffix not in PROMOTABLE_SUFFIXES
            and path.resolve() not in declared
            and not any(fnmatchcase(relative, pattern) for pattern in service_files)
        ):
            _add_issue(root, errors, "unpromotable_type", path)
            continue
        if suffix not in {".html", ".css"}:
            continue
        if not path.resolve().is_relative_to(root):
            _add_issue(root, errors, "symlink_outside_workspace", path)
            continue
        try:
            source = path.read_text(encoding="utf-8")
        except (UnicodeError, OSError):
            _add_issue(root, errors, "unreadable_text", path)
            continue
        if suffix == ".css":
            for match in CSS_URL.finditer(source):
                _check_reference(state, match[2], path, "css-url", base=path.parent)
            continue
        documents[path] = _check_html_document(state, path, source)
    return documents


def _check_index_styles(root, index_path, warnings):
    try:
        index_html = index_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        _add_issue(root, warnings, "root_clips_share_box_unchecked", index_path)
        return
    try:
        groups = root_boxes.shared_boxes(root, index_html)
    except (OSError, UnicodeError, ValueError, RecursionError):
        _add_issue(root, warnings, "root_clips_share_box_unchecked", index_path)
        groups = []
    for group in groups:
        _add_issue(root, warnings, root_boxes.RULE, index_path, clips=group)
    clip_id_selectors = speaker_clip_styles.speaker_clip_id_selectors(root, index_html)
    if clip_id_selectors:
        _add_issue(
            root,
            warnings,
            speaker_clip_styles.RULE_SPEAKER_CLIP_ID,
            index_path,
            selectors=clip_id_selectors,
            message=speaker_clip_styles.SPEAKER_CLIP_ID_MESSAGE,
        )
    behind_clips = speaker_clip_styles.root_videos_behind_speaker_cut(root, index_html)
    if behind_clips:
        _add_issue(
            root,
            warnings,
            speaker_clip_styles.RULE_BEHIND_SPEAKER_CUT,
            index_path,
            clips=behind_clips,
            message=speaker_clip_styles.BEHIND_SPEAKER_CUT_MESSAGE,
        )


def _check_index_document(root, index, errors, warnings):
    stages = (
        []
        if index is None
        else [attrs for _, attrs, depth in index.elements if attrs.get("id") == "stage" and depth == 0]
    )
    if len(stages) != 1 or stages[0].get("data-composition-id") != "finecut-root":
        _add_issue(root, errors, "missing_or_invalid_root")
    if index is None:
        return
    index_path = root / "index.html"
    for tag, attrs, depth in index.elements:
        if (
            not depth
            and tag in {"video", "audio"}
            and "speaker-clip" in (attrs.get("class") or "").split()
            and attrs.get("preload") != "none"
        ):
            _add_issue(root, warnings, "speaker_clip_eager_preload", index_path)
    _check_index_styles(root, index_path, warnings)
    effect_codes = speaker_effects.check(index.elements, index.motion_scripts)
    for code in effect_codes or speaker_effects.sample(index.elements, index.motion_scripts):
        if code == "speaker_effect_anchor_mismatch":
            for detail in speaker_effects.anchor_mismatches(index.elements):
                _add_issue(root, errors, code, index_path, **detail)
        else:
            _add_issue(root, errors, code, index_path)
    for item in unmanaged_speaker_audio(index.elements) + source_files.issues(
        index.elements, source_files.read_script(root)
    ):
        if item not in errors:
            errors.append(item)


def _check_compositions(state, documents):
    root, declared, errors, warnings = state
    for path, doc in documents.items():
        for _, attrs, _ in doc.elements:
            if "data-composition-src" not in attrs:
                continue
            target = _check_reference(
                state,
                attrs["data-composition-src"],
                path,
                "data-composition-src",
            )
            child = documents.get(target)
            if child is None:
                service_caption = (
                    target is not None
                    and target in declared
                    and attrs.get("data-composition-id") == "narrator-captions"
                )
                _add_issue(
                    root,
                    warnings if service_caption else errors,
                    "composition_not_locally_inspectable",
                    path,
                )
                continue
            identifier = attrs.get("data-composition-id")
            matches = [
                values
                for _, values, depth in child.elements
                if depth > 0 and identifier and values.get("data-composition-id") == identifier
            ]
            if len(matches) != 1:
                _add_issue(root, errors, "composition_id_mismatch", path)


def _attach_plan(root, index, result):
    plan = plan_check.plan_path(root)
    if index is None or not plan.is_file():
        return
    try:
        result["plan"] = plan_check.check(plan, index.elements)
    except Exception as error:  # noqa: BLE001 - brief check failures report in result["plan"], never abort preflight
        result["plan"] = [
            {
                "check": "brief",
                "ok": False,
                "detail": f"{plan_check.PLAN_FILE} could not be checked ({type(error).__name__})",
            }
        ]
    try:
        receipt = plan_receipt.receipt(plan, result["plan"])
    except Exception:  # noqa: BLE001 - receipt is analytics only and never fails preflight
        receipt = None
    if receipt is not None:
        result["plan_receipt"] = receipt


def check(root, remote_files=()):
    root = Path(root).resolve()
    errors, warnings = [], []
    declared = {(root / name).resolve() for name in SERVICE_WRITTEN}
    for raw_name in remote_files:
        name = raw_name.removeprefix("render-engine/")
        candidate = (root / name).resolve()
        if urlsplit(name).scheme or not candidate.is_relative_to(root):
            _add_issue(root, errors, "invalid_service_file")
        else:
            declared.add(candidate)
    state = (root, declared, errors, warnings)
    documents = _scan_workspace_files(state)
    index = documents.get(root / "index.html")
    _check_index_document(root, index, errors, warnings)
    _check_compositions(state, documents)
    script = root / EDITING_SCRIPT
    if script.exists() or script in declared:
        try:
            validate_workspace(root)
        except (ValueError, OSError, UnicodeError) as error:
            code = str(error) if isinstance(error, ValueError) else "editing_script_unreadable"
            _add_issue(
                root,
                errors,
                code,
                script,
                **refusal_fields(error),
                **caption_refusal_fields(error),
            )
    result = {
        "ok": not errors,
        "html_files": len(documents),
        "errors": errors,
        "warnings": warnings,
        "scope": "Static checks only; no playback, editability, or export validation.",
    }
    # publication, because the plan's own rules decide which choice gives way in a conflict.
    _attach_plan(root, index, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument(
        "--remote-file",
        action="append",
        default=[],
        help="Workspace-relative file confirmed staged by the service; repeat per file",
    )
    parser.add_argument(
        "--sync-editing-script",
        action="store_true",
        help="Name the speaker clips in index.html and synchronize the fetched editing document "
        "before checking; upload each file synchronized_files lists with index.html",
    )
    args = parser.parse_args()
    synchronized_files = None
    if args.sync_editing_script:
        try:
            synchronized_files = sync_workspace(args.workspace)["files"]
        except (ValueError, OSError, UnicodeError) as error:
            code = str(error) if isinstance(error, ValueError) else "editing_script_unreadable"
            errors = [{"code": code, **refusal_fields(error), **caption_refusal_fields(error)}]
            try:
                doc = Document()
                doc.feed((args.workspace / "index.html").read_text(encoding="utf-8"))
                errors += unmanaged_speaker_audio(doc.elements)
            except (OSError, UnicodeError):
                pass
            print(
                json.dumps({"ok": False, "errors": errors, "warnings": []}, separators=(",", ":"), ensure_ascii=False)
            )
            return 1
    result = check(args.workspace, args.remote_file)
    if synchronized_files is not None:
        result["synchronized_files"] = synchronized_files
    print(json.dumps(result, separators=(",", ":"), ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

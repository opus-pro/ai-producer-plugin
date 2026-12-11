"""Summarize brief.json and its plan check as the plan receipt a new project's commit carries.

Every value outside `words` is a closed code, a count or a boolean, so a value outside its set is
left out rather than passed on. AI Producer reads the same closed schema for analytics and never
refuses a commit over it. `words` holds the plan step's wording: each asked question as shown, its
options, the user's reply, and the plan as shown. AI Producer keeps it for staff review only, and
analytics never reads it.
"""

import json
import math
import re
import shlex
from pathlib import Path

import plan_check

VERSION = 1
FLOW = "adaptive"
MAX_CARDS = 3

KINDS = ("length", "platform", "depth", "reference", "feel")
DEPTHS = ("captions_only", "clean_up", "light_polish", "full_edit")
SOURCES = ("said", "saved", "video", "answered", "our_pick")
# brief.json's settled_by keys, as the skill names them, to the receipt's choice names.
SETTLED_KEYS = {
    "edit": "edit",
    "depth": "edit",
    "max_seconds": "length",
    "about_seconds": "length",
    "length": "length",
    "cut": "cut",
    "must_keep": "must_keep",
    "captions": "captions",
    "motion_graphics": "graphics",
    "graphics": "graphics",
    "cutting": "cutting",
    "music": "music",
    "reference": "reference",
    "platform": "platform",
    "feel": "feel",
}
FEATURES = {
    "captions": "captions",
    "music": "music",
    "background_music": "music",
    "zoom": "zooms",
    "zooms": "zooms",
    "punch_ins": "zooms",
    "motion_graphics": "graphics",
    "graphics": "graphics",
    "b_roll": "broll",
    "broll": "broll",
    "effects": "effects",
    "shake": "effects",
    "flash": "effects",
    "sound_effects": "sfx",
    "sfx": "sfx",
}
PLATFORMS = (
    ("youtube_shorts", re.compile(r"\byoutube\s*shorts?\b|\bshorts\b")),
    ("tiktok", re.compile(r"\btik\s*tok\b|\bdouyin\b")),
    ("instagram", re.compile(r"\binstagram\b|\breels?\b|\big\b")),
    ("youtube", re.compile(r"\byoutube\b|\byt\b")),
    ("linkedin", re.compile(r"\blinked\s*in\b")),
    ("x", re.compile(r"\btwitter\b|^x$|\bx\.com\b")),
    ("facebook", re.compile(r"\bfacebook\b|\bfb\b")),
)
CAPTIONS = re.compile(r"\bcaptions?\b|\bsubtitles?\b")
CHECK_KINDS = {
    "length": "length",
    "must-keep": "must_keep",
    "off": "off",
    "on": "on",
    "don't": "dont",
    "depth": "depth",
    "brief": "brief",
}

QUESTION_FIELDS = {
    "not_asked": (
        "said",
        "saved",
        "video",
        "source_le_1min",
        "reference_given",
        "host_rule",
        "go_ahead",
        "web_request",
        "talked_through",
        "not_reached",
    ),
    "answer": ("option", "own_words", "skipped", "dismissed", "unsettled", "not_reached"),
    "own_words_class": (
        "preset_id",
        "recreate_paste",
        "link",
        "file",
        "description",
        "number",
        "named_option",
        "other",
    ),
    "resolved_to": ("listed_option", "custom_value", "our_pick"),
}
QUESTION_COUNTS = {"card": MAX_CARDS, "page": len(KINDS), "options": 8, "option": 8, "own_words_chars": 10_000}
SHAPED_BY = ("none", "depth", "reference", "length", "platform")
CARD_FIELDS = {"reply": ("tool", "combined", "own_words", "partial", "mixed")}
ASKING_FIELDS = {
    "mechanism": ("question_tool", "choice_card", "text"),
    "fallback": ("tool_refused", "tool_missing", "none"),
    "stop": ("clear", "cap_3", "nothing_open"),
    "opening_kind": ("vague", "specific", "reference_given", "go_ahead"),
    "plan_shown_when": ("with_start", "after_answers", "before_answers", "handback_only"),
    "length_source": ("initial_prompt_mention", "option", "followup_prompt_mention"),
    "reference_option": ("preset", "video_or_post", "skip"),
    "reference_followup": ("none", "resolved", "unresolved"),
}
ASKING_COUNTS = {"turns": 50, "plan_shown_count": 50, "length_offered_seconds": 24 * 60 * 60}
ASKING_FLAGS = ("edit_same_turn", "changed_during_run", "out_of_scope_ask", "preset_option_offered")
ASKING_LISTS = {
    "changed_fields": (
        "depth",
        "length",
        "cut",
        "must_keep",
        "dont",
        "on_off",
        "cutting",
        "graphics",
        "captions",
        "music",
        "reference",
        "platform",
        "feel",
    ),
    "violations": (
        "asked_settled",
        "asked_shape",
        "feel_without_skipped_reference",
        "over_3_intent_cards",
        "asked_twice",
        "work_before_answers",
        "record_choices_called",
    ),
}


def _code(value):
    return re.sub(r"[\s-]+", "_", str(value).strip().lower()) if isinstance(value, str) else None


def _closed(value, allowed):
    code = _code(value)
    return code if code in allowed else None


def _count(value, most):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if math.isnan(value) or value < 0:
        return None
    return min(round(value), most)


def _flag(value):
    return value if isinstance(value, bool) else None


def _codes(values, allowed):
    found = []
    for value in plan_check._list(values):
        code = allowed.get(_code(value)) if isinstance(allowed, dict) else _closed(value, allowed)
        if code and code not in found:
            found.append(code)
    return found


def _set(target, key, value):
    if value is not None:
        target[key] = value


def _platform(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().lower()
    for name, pattern in PLATFORMS:
        if pattern.search(text):
            return name
    return "other"


def _dont_class(text):
    text = str(text).lower()
    for name, pattern in (
        ("zoom", plan_check.ZOOM),
        ("shake_flash", plan_check.SHAKE),
        ("music", plan_check.MUSIC),
        ("broll", plan_check.BROLL),
        ("graphics", plan_check.GRAPHICS),
        ("sfx", plan_check.SOUND),
        ("captions", CAPTIONS),
        ("effects", plan_check.EFFECTS),
    ):
        if pattern.search(text):
            return name
    return "other"


def _edit(plan):
    edit = plan.get("edit") if isinstance(plan.get("edit"), dict) else {}
    style = plan.get("style") if isinstance(plan.get("style"), dict) else {}
    also = plan.get("also") if isinstance(plan.get("also"), dict) else {}
    out = {}
    _set(out, "depth", _closed(edit.get("depth"), DEPTHS))
    most = _count(plan_check._number(edit.get("max_seconds")), 24 * 60 * 60)
    about = _count(plan_check._number(edit.get("about_seconds")), 24 * 60 * 60)
    if most:
        out["length_kind"], out["seconds"] = "max", most
    elif about:
        out["length_kind"], out["seconds"] = "about", about
    else:
        out["length_kind"] = "none"
    moments = plan_check._list(edit.get("must_keep"))
    out["must_keep"] = min(len(moments), 100)
    out["must_keep_timed"] = min(
        sum(
            1
            for moment in moments
            if isinstance(moment, dict)
            and plan_check._number(moment.get("start")) is not None
            and plan_check._number(moment.get("end")) is not None
        ),
        100,
    )
    donts = plan_check._list(edit.get("dont"))
    out["dont"] = min(len(donts), 100)
    out["dont_classes"] = sorted({_dont_class(dont) for dont in donts})
    on, off = _codes(edit.get("on"), FEATURES), _codes(edit.get("off"), FEATURES)
    out["on"], out["off"] = on, off
    music = style.get("music")
    if "music" in off or music is False or _code(music) in ("off", "none", "no"):
        out["music"] = "off"
    elif "music" in on or music is True or _code(music) == "on":
        out["music"] = "on"
    _set(out, "post_platform", _platform(also.get("platform")))
    return out


def _settled_by(plan):
    settled = plan.get("settled_by") if isinstance(plan.get("settled_by"), dict) else {}
    out = {}
    for key, source in settled.items():
        name = SETTLED_KEYS.get(_code(key) or "")
        code = _closed(source, SOURCES)
        if name and code and name not in out:
            out[name] = code
    return out


# Each question kind to the choice it settles, and what a question that did not go out leaves its choice to.
KIND_CHOICES = {"length": "length", "platform": "platform", "depth": "edit", "reference": "reference", "feel": "feel"}
NON_QUESTION_CHOICES = frozenset(SETTLED_KEYS.values()) - frozenset(KIND_CHOICES.values())
NOT_ASKED_SOURCES = {
    "said": "said",
    "saved": "saved",
    "video": "video",
    "source_le_1min": "video",
    "reference_given": "said",
    "web_request": "said",
    "talked_through": "said",
}
ANSWERS = ("option", "own_words")


def _reconcile(settled, questions):
    """Hold `settled_by` to the question record: `answered` only for a question that went out and was answered."""
    for choice in NON_QUESTION_CHOICES:
        if settled.get(choice) == "answered":
            settled[choice] = "said" if choice == "must_keep" else "our_pick"
    for kind, question in questions.items():
        choice = KIND_CHOICES[kind]
        source = settled.get(choice)
        if question.get("card") == 0 or "not_asked" in question:
            if source == "answered":
                settled[choice] = NOT_ASKED_SOURCES.get(question.get("not_asked"), "our_pick")
        elif question.get("answer") in ANSWERS:
            if source is not None:
                settled[choice] = "answered"
        elif source == "answered":
            settled[choice] = "our_pick"
    return settled


def _plan_shown(plan, asking):
    """True only when `sent` stamped the brief after `show` prepared the lines."""
    shown = _flag(plan.get("plan_shown"))
    if shown is None:
        if plan.get("questions") or plan.get("asking"):
            return False
        return None
    if shown and (plan.get(PLAN_STEP_KEY) != PLAN_STEP_SHOWN or asking.get("plan_shown_when") == "handback_only"):
        return False
    return shown


def _reconcile_asking(asking, shown):
    """Clear premature `plan_shown_when` / `plan_shown_count` claims when the plan never went out before the edit."""
    if shown is True:
        return asking
    if asking.get("plan_shown_when") in ("with_start", "after_answers", "before_answers"):
        asking.pop("plan_shown_when", None)
    if asking.get("plan_shown_when") != "handback_only" and "plan_shown_count" in asking:
        asking["plan_shown_count"] = 0
    return asking


# The plan step has two halves so `brief.json` cannot claim the plan was shown while the lines only printed to a
# collapsed shell command:
#   1. `plan_receipt.py show <brief.json> [--with-start]` prints the labelled lines and marks `plan_step: "prepared"`
#      with `plan_shown: false`.
#   2. The agent writes those lines as reply text, then calls `plan_receipt.py sent <brief.json> [--with-start]`,
#      which stamps `plan_step: "shown"` and `plan_shown: true`. Where the host keeps a conversation log this script
#      can read (Claude Code), `show` notes where the log stood and `sent` refuses until a reply text block written
#      after it holds the labeled lines, recording those lines as `plan_text` and `plan_seen: "reply_text"`. There a
#      reply beside a tool call reaches the user only as a one-line summary, so the plan ends the turn and `sent`
#      runs on the user's next message. Elsewhere `sent` records `plan_seen: "unverified"`.
PLAN_STEP_KEY = "plan_step"
PLAN_STEP_PREPARED = "prepared"
PLAN_STEP_SHOWN = "shown"
LABELS = {
    "said": "you said",
    "answered": "you said",
    "saved": "saved",
    "video": "from your video",
    "our_pick": "our pick",
}
PLAN_LINES = (
    (
        "Edit",
        (
            ("edit", "depth", ("depth", "edit")),
            ("edit", "max_seconds", ("max_seconds", "length")),
            ("edit", "about_seconds", ("about_seconds", "length")),
            ("also", "shape", ("shape",)),
        ),
    ),
    ("Cut", (("edit", "cut", ("cut",)), ("edit", "must_keep", ("must_keep",)), ("edit", "dont", ("dont",)))),
    ("Captions", (("style", "captions", ("captions",)),)),
    ("Motion graphics", (("style", "motion_graphics", ("motion_graphics", "graphics")),)),
    ("Cutting style", (("style", "cutting", ("feel", "cutting")),)),
    ("Music", (("style", "music", ("music",)),)),
    ("Reference", (("style", "reference", ("reference",)),)),
)


def _plain(value):
    if isinstance(value, bool):
        return "on" if value else "none"
    if isinstance(value, dict):
        for key in ("text", "label", "name", "style", "title", "description"):
            if key in value:
                text = _plain(value.get(key))
                if text:
                    return text
        if "preset_id" in value:
            return "chosen style preset"
        return ", ".join(_plain(v) for v in value.values() if _plain(v))
    if isinstance(value, list):
        return "; ".join(_plain(item) for item in value if item not in (None, ""))
    return "" if value is None else str(value).replace("_", " ")


def _reconciled_source(reconciled, raw_settled, keys):
    candidates = []
    for key in keys:
        code_key = _code(key) or ""
        canonical = SETTLED_KEYS.get(code_key)
        source = reconciled.get(canonical) if canonical is not None else _closed(raw_settled.get(key), SOURCES)
        if source:
            candidates.append(source)
    for preferred in ("answered", "said", "saved", "video"):
        if preferred in candidates:
            return preferred
    return candidates[0] if candidates else None


def _format_plan_part(plan, reconciled, raw_settled, section, field, keys):
    holder = plan.get(section) if isinstance(plan.get(section), dict) else {}
    raw_value = holder.get(field)
    if field in ("max_seconds", "about_seconds"):
        num = plan_check._number(raw_value)
        if num is None or num <= 0:
            return None
        value = ("at most " if field == "max_seconds" else "about ") + _plain(raw_value) + " s"
    else:
        value = _plain(raw_value)
        if not value:
            return None
        if field == "must_keep":
            value = "keep " + value
        elif field == "dont":
            value = "don't: " + value
    source = _reconciled_source(reconciled, raw_settled, keys)
    # The don'ts and must-keep moments hold only the user's words, said or saved.
    fallback = "you said" if field in ("must_keep", "dont") else "our pick"
    return f"{value} ({LABELS.get(source, fallback)})"


def _fallback_plan_part(title, edit, off, reconciled, raw_settled):
    if title == "Cut" and ("rough_cut" in off or _code(edit.get("depth")) == "captions_only"):
        source = _reconciled_source(reconciled, raw_settled, ("cut", "depth", "edit"))
        return f"keep all speech ({LABELS.get(source, 'our pick')})"
    if title == "Motion graphics" and "motion_graphics" in off:
        source = _reconciled_source(reconciled, raw_settled, ("motion_graphics", "graphics", "depth", "edit"))
        return f"none ({LABELS.get(source, 'our pick')})"
    if title == "Music" and "music" in off:
        source = _reconciled_source(reconciled, raw_settled, ("music", "depth", "edit"))
        return f"none ({LABELS.get(source, 'our pick')})"
    return None


def plan_lines(plan):
    """The plan's lines from the brief, each part with the label of how it was settled."""
    raw_settled = plan.get("settled_by") if isinstance(plan.get("settled_by"), dict) else {}
    reconciled = _reconcile(_settled_by(plan), _questions(plan.get("questions")))
    edit = plan.get("edit") if isinstance(plan.get("edit"), dict) else {}
    also = plan.get("also") if isinstance(plan.get("also"), dict) else {}
    off = set(_codes(edit.get("off"), FEATURES))
    lines = []
    for title, parts in PLAN_LINES:
        shown = [
            formatted
            for section, field, keys in parts
            if (formatted := _format_plan_part(plan, reconciled, raw_settled, section, field, keys))
        ]
        if not shown:
            fallback = _fallback_plan_part(title, edit, off, reconciled, raw_settled)
            if fallback:
                shown.append(fallback)
        if shown:
            lines.append(f"- {title}: " + ", ".join(shown))
    if len(lines) < plan_check.MIN_PLAN_LINES:
        platform = _plain(also.get("platform"))
        if platform:
            source = _reconciled_source(reconciled, raw_settled, ("platform",))
            lines.append(f"- Platform: {platform} ({LABELS.get(source, 'our pick')})")
    return lines


def _load_brief(path):
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SystemExit(f"Could not read brief at {path}: {exc}") from exc
    except ValueError as exc:
        raise SystemExit(f"Brief at {path} is not valid JSON: {exc}") from exc
    if not isinstance(plan, dict):
        raise SystemExit(f"Brief at {path} must be a JSON object.")
    return plan


REFUSALS_KEY = "plan_refusals"


def _write(path, plan):
    # compact-json: allow-pretty
    path.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def show(path, *, with_start=False):
    """Print the plan lines for `path` and mark it prepared (`plan_shown` stays false until `sent` runs)."""
    path = Path(path)
    plan = _load_brief(path)
    asking = plan.get("asking") if isinstance(plan.get("asking"), dict) else {}
    was_shown = plan.get(PLAN_STEP_KEY) == PLAN_STEP_SHOWN
    plan["plan_shown"] = False
    for key in ("plan_text", plan_check.PLAN_SEEN_KEY, plan_check.PLAN_ANCHOR_KEY, REFUSALS_KEY):
        plan.pop(key, None)
    plan[PLAN_STEP_KEY] = PLAN_STEP_PREPARED
    # Mark where the conversation stood, so `sent` reads only the replies written after the lines.
    log = plan_check.conversation_log()
    offset = plan_check.log_size(log) if log is not None else None
    if offset is not None:
        plan[plan_check.PLAN_ANCHOR_KEY] = {"log": "claude_code", "session": plan_check.session_id(), "offset": offset}
    if asking.get("plan_shown_when") != "handback_only":
        asking.pop("plan_shown_when", None)
    if not was_shown:
        asking.pop("plan_shown_count", None)
    plan["asking"] = asking
    _write(path, plan)
    flag = " --with-start" if with_start else ""
    sent_call = f"`python3 {_script()} sent {_quoted(path)}{flag}`"
    lines = (
        'the plan lines below as reply text, as printed: one line each, starting with its name such as "Edit:" '
        "and ending with how it was settled in round brackets, such as (our pick) or (you said), in the user's "
        "language and a creator's plain words, at most seven lines, nothing about these steps. Add a line for a "
        "choice the brief leaves out only if it matters"
    )
    if offset is not None:
        # In Claude Code a reply written beside a tool call reaches the user only as a one-line summary, never as
        # these lines; a message that ends the turn always reaches them whole.
        print(
            "PLAN PREPARED, NOT YET SHOWN. The user cannot see this command's output or your reasoning, and a reply "
            "written beside a tool call reaches them only as a one-line summary.\n"
            f"End this turn with the plan: your last message is {lines}, then one closing line that you start the "
            "edit as soon as they reply and they can change any line first. No tool call in that message"
            + (", after the calls that start preparation" if with_start else "")
            + ".\n"
            f"On the user's next message, apply any change they ask for to brief.json, then run {sent_call} alone "
            "before anything else. It reads the conversation, refuses until a reply of yours holds these lines, "
            "and then tells you to start the edit."
        )
    else:
        where = "in the message that says the run has started" if with_start else "as your next message"
        print(
            "PLAN PREPARED, NOT YET SHOWN. The user cannot see this command's output or your reasoning; they see "
            "only your reply text.\n"
            f"Next, {where}, write {lines}, with no question. In that same message run {sent_call} so the edit "
            "starts in the same turn."
        )
    for line in plan_lines(plan):
        print(line)


def _script():
    return shlex.quote(str(Path(__file__).resolve()))


def _quoted(path):
    return shlex.quote(str(path))


MAX_REFUSALS = 2


def _refusals(plan):
    refusals = plan.get(REFUSALS_KEY)
    return refusals if isinstance(refusals, int) and not isinstance(refusals, bool) else 0


def _refuse(path, plan, with_start):
    plan[REFUSALS_KEY] = _refusals(plan) + 1
    _write(path, plan)
    flag = " --with-start" if with_start else ""
    raise SystemExit(
        "NOT SENT: no reply text since the plan step holds the plan's labeled lines, so the user has not seen the "
        "plan as lines that each end with how they were settled in round brackets, such as (our pick); a line in "
        "your reasoning, or a one-line summary beside a tool call, does not reach them. Start no edit work. End this "
        "turn with the plan lines from `show` as your whole reply, with no tool call and no word about this check, "
        "and one closing line that the edit starts as soon as they reply. On their reply, run "
        f"`python3 {_script()} sent {_quoted(path)}{flag}` alone before anything else."
    )


def sent(path, *, with_start=False):
    """Stamp `brief.json` once a reply the user saw holds the plan lines; refuse while none does."""
    path = Path(path)
    plan = _load_brief(path)
    step = plan.get(PLAN_STEP_KEY)
    log = plan_check.conversation_log()
    flag = " --with-start" if with_start else ""
    if step not in (PLAN_STEP_PREPARED, PLAN_STEP_SHOWN):
        if log is not None:
            raise SystemExit(
                f"Run `python3 {_script()} show {_quoted(path)}{flag}` first, end the turn with the plan lines it "
                "prints and no tool call, then run `sent` alone on the user's reply."
            )
        raise SystemExit(
            f"Run `python3 {_script()} show {_quoted(path)}{flag}` first, then write the plan lines it prints as your "
            "reply text in the message that calls `sent`."
        )
    offset = plan_check._anchor_offset(plan)
    if log is not None and offset is None and not (step == PLAN_STEP_SHOWN and plan_check._from_other_session(plan)):
        raise SystemExit(
            "NOT SENT: brief.json is missing a valid plan_anchor for this session, so this step cannot read "
            "whether the plan reached the user. Keep plan_anchor intact when updating brief.json, or run "
            f"`python3 {_script()} show {_quoted(path)}{flag}` again and end the turn with the plan lines."
        )
    texts = plan_check.reply_texts(log, offset) if log is not None and offset is not None else None
    if texts is not None and step == PLAN_STEP_PREPARED:
        lines = plan_check.plan_in_replies(texts)
        if not lines and _refusals(plan) < MAX_REFUSALS:
            _refuse(path, plan, with_start)
        # The plan as it went out: the lines of the reply the user saw. After `MAX_REFUSALS` refusals the edit goes
        # on rather than stall, recorded as unverified, which the plan check fails.
        plan["plan_text"] = "\n".join(lines or plan_lines(plan))
        plan[plan_check.PLAN_SEEN_KEY] = plan_check.PLAN_SEEN_REPLY if lines else plan_check.PLAN_SEEN_UNVERIFIED
    elif step == PLAN_STEP_PREPARED:
        # No conversation this script can read: hold the claim to the lines `show` printed, unless a translated
        # or reworded copy was written to `plan_text` after `show`.
        if not plan_check._plan_text(plan.get("plan_text")).strip():
            plan["plan_text"] = "\n".join(plan_lines(plan))
        plan[plan_check.PLAN_SEEN_KEY] = plan_check.PLAN_SEEN_UNVERIFIED
    asking = plan.get("asking") if isinstance(plan.get("asking"), dict) else {}
    plan[PLAN_STEP_KEY] = PLAN_STEP_SHOWN
    if log is not None and plan.get(plan_check.PLAN_SEEN_KEY) == plan_check.PLAN_SEEN_UNVERIFIED:
        # Given up after refusals: the edit goes on, but the brief never claims the plan was shown.
        plan["plan_shown"] = False
        _write(path, plan)
        print("Start the edit now. The plan did not reach the user; say its lines again in the hand-back.")
        return
    plan["plan_shown"] = True
    asking["plan_shown_when"] = "with_start" if with_start else "after_answers"
    count = asking.get("plan_shown_count")
    current = count if isinstance(count, int) and not isinstance(count, bool) else 0
    asking["plan_shown_count"] = current + 1 if step == PLAN_STEP_PREPARED else max(current, 1)
    plan["asking"] = asking
    _write(path, plan)
    print(
        "The plan reached the user (plan_shown: true). Start the edit now, in this same turn, without a word about this step."
    )


def _check(items):
    # The receipt's check counts measure the edit against the plan; whether the brief
    # recorded its plan is about the record, not the edit.
    items = [item for item in items if item.get("check") != plan_check.PLAN_SHOWN_CHECK]
    out = {"items": len(items), "ok": 0, "off": 0, "left": 0, "off_kinds": []}
    for item in items:
        if item.get("ok") is True:
            out["ok"] += 1
        elif item.get("ok") is False:
            out["off"] += 1
            kind = CHECK_KINDS.get(item.get("check"))
            if kind and kind not in out["off_kinds"]:
                out["off_kinds"].append(kind)
        else:
            out["left"] += 1
    return out


def _questions(value):
    out = {}
    if not isinstance(value, dict):
        return out
    for raw_kind, entry in value.items():
        kind = _code(raw_kind)
        if kind not in KINDS or not isinstance(entry, dict):
            continue
        question = {}
        for field, allowed in QUESTION_FIELDS.items():
            _set(question, field, _closed(entry.get(field), allowed))
        for field, most in QUESTION_COUNTS.items():
            _set(question, field, _count(entry.get(field), most))
        for field in ("pick_marked", "recommended"):
            _set(question, field, _flag(entry.get(field)))
        shaped = _codes(entry.get("shaped_by"), SHAPED_BY)
        if shaped:
            question["shaped_by"] = shaped
        out[kind] = question
    return out


def _cards(value):
    cards = []
    for raw_entry in plan_check._list(value)[:MAX_CARDS]:
        entry = raw_entry if isinstance(raw_entry, dict) else {}
        card = {}
        for field, allowed in CARD_FIELDS.items():
            _set(card, field, _closed(entry.get(field), allowed))
        _set(card, "dismissed", _flag(entry.get("dismissed")))
        _set(card, "off_topic_turns", _count(entry.get("off_topic_turns"), 50))
        cards.append(card)
    return cards


def _asking(value):
    out = {}
    if not isinstance(value, dict):
        return out
    for field, allowed in ASKING_FIELDS.items():
        _set(out, field, _closed(value.get(field), allowed))
    for field, most in ASKING_COUNTS.items():
        _set(out, field, _count(value.get(field), most))
    for field in ASKING_FLAGS:
        _set(out, field, _flag(value.get(field)))
    for field, allowed in ASKING_LISTS.items():
        found = _codes(value.get(field), allowed)
        if found:
            out[field] = found
    return out


# Caps on the wording, the same ones AI Producer applies on its side.
WORD_CAPS = {"question": 500, "option": 300, "reply": 2000, "plan_line": 400}
MAX_WORD_OPTIONS = 8
MAX_PLAN_LINES = 12


def _text(value, most):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    return text if len(text) <= most else text[: most - 1] + "\u2026"


def _question_words(entry):
    said = entry.get("words") if isinstance(entry.get("words"), dict) else {}
    words = {}
    _set(words, "question", _text(said.get("question"), WORD_CAPS["question"]))
    raw_options = said.get("options") if isinstance(said.get("options"), list) else []
    options = [text for text in (_text(o, WORD_CAPS["option"]) for o in raw_options) if text][:MAX_WORD_OPTIONS]
    if options:
        words["options"] = options
    _set(words, "reply", _text(said.get("reply"), WORD_CAPS["reply"]))
    return words


def _words(plan, questions, shown):
    """The wording of each asked question and of the plan as shown, or None when the brief holds none."""
    raw = plan.get("questions") if isinstance(plan.get("questions"), dict) else {}
    asked = {}
    for raw_kind, entry in raw.items():
        kind = _code(raw_kind)
        # A record that says both "asked on a card" and "not asked" is contradictory; its words are left out.
        asked_on_card = kind in questions and questions[kind].get("card") and not questions[kind].get("not_asked")
        if asked_on_card and isinstance(entry, dict):
            words = _question_words(entry)
            if words:
                asked[kind] = words
    lines = []
    if shown:
        text = plan.get("plan_text")
        source = text.splitlines() if isinstance(text, str) else plan_check._list(text)
        lines = [line for line in (_text(item, WORD_CAPS["plan_line"]) for item in source) if line][:MAX_PLAN_LINES]
    out = {}
    if asked:
        out["questions"] = asked
    if lines:
        out["plan"] = lines
    return out or None


def receipt(path, items):
    """The receipt for the brief at `path`, given the plan check's `items`; None when there is no brief."""
    path = Path(path)
    if not path.is_file():
        return None
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"v": VERSION, "flow": FLOW, "brief": "unreadable"}
    if not isinstance(plan, dict):
        return {"v": VERSION, "flow": FLOW, "brief": "unreadable"}
    out = {"v": VERSION, "flow": FLOW, "brief": "read", "edit": _edit(plan)}
    questions = _questions(plan.get("questions"))
    asking_source = plan.get("asking") if isinstance(plan.get("asking"), dict) else {}
    asking = _asking(asking_source)
    settled = _reconcile(_settled_by(plan), questions)
    if settled:
        out["settled_by"] = settled
    shown = _plan_shown(plan, asking)
    _set(out, "plan_shown", shown)
    asking = _reconcile_asking(asking, shown)
    out["check"] = _check(items or [])
    if questions:
        out["questions"] = questions
    cards = _cards(asking_source.get("cards"))
    if cards:
        out["cards"] = cards
    if asking:
        out["asking"] = asking
    words = _words(plan, questions, shown)
    if words:
        out["words"] = words
    return out


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Prepare and record a new project's plan from brief.json.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("show", "print the labelled plan lines and mark brief.json prepared (plan_shown stays false)"),
        ("sent", "stamp brief.json as shown once the plan lines have reached the user as reply text"),
    ):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("brief")
        cmd.add_argument(
            "--with-start",
            action="store_true",
            help="no question was asked: the plan goes out with the started message",
        )
    args = parser.parse_args()
    if args.command == "show":
        show(args.brief, with_start=args.with_start)
    else:
        sent(args.brief, with_start=args.with_start)

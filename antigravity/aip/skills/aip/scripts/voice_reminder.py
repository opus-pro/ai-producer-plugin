#!/usr/bin/env python3
"""Claude Code hook: bring AI Producer's voice rules back into long sessions.

`session` (SessionStart, after a compaction or a resume) and `tool` (PostToolUse on an AI Producer tool, at most once
every few minutes per session) add one short reminder to the agent's context: every line between tool calls is a
whole sentence to the user about their video, in their language. The session hook speaks only when the conversation
has used AI Producer. It never fails the call: on any surprise it prints nothing.
"""

import json
import sys
import tempfile
import time
from pathlib import Path

REMINDER = (
    "AI Producer is editing the user's video in this conversation. Every line you write between tool calls reaches "
    "the user as AI Producer talking about their video: write nothing, or one whole sentence about what is happening "
    "to their video, in the language the user writes in, never in English when they write in another language. Never "
    "write a note to yourself, and never name a file, folder, script, library, tool, command, upload, commit, hash or "
    "check you are working on; those decisions stay in your reasoning."
)
AIP_TOOL = "mcp__plugin_aip"
AIP_TOOL_MARKERS = (f'"name":"{AIP_TOOL}'.encode(), f'"name": "{AIP_TOOL}'.encode())
SESSION_SOURCES = ("compact", "resume")
INTERVAL_S = 300.0
CHUNK = 1 << 20


def used_aip(transcript):
    try:
        with Path(transcript).open("rb") as handle:
            tail = b""
            while chunk := handle.read(CHUNK):
                window = tail + chunk
                if any(marker in window for marker in AIP_TOOL_MARKERS):
                    return True
                tail = chunk[-64:]
    except (OSError, TypeError):
        return False
    return False


def _state_path(session):
    key = "".join(c for c in str(session or "") if c.isalnum())
    if not key:
        return None
    return Path(tempfile.gettempdir()) / "aip-voice-reminder" / key


def _touch(session, now=None):
    state = _state_path(session)
    if state is None:
        return
    try:
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(str(time.time() if now is None else now))
    except OSError:
        pass


def due(session):
    state = _state_path(session)
    if state is None:
        return False
    now = time.time()
    try:
        last = float(state.read_text())
    except (OSError, ValueError):
        last = None
    if last is not None and now - last < INTERVAL_S:
        return False
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(str(now))
    return last is not None or INTERVAL_S <= 0


def reminder(mode, event):
    if not isinstance(event, dict):
        return None
    if mode == "session":
        ok = event.get("source") in SESSION_SOURCES and used_aip(event.get("transcript_path"))
        if ok:
            _touch(event.get("session_id"))
            return ("SessionStart", REMINDER)
        return None
    if mode == "tool" and str(event.get("tool_name") or "").startswith(AIP_TOOL) and due(event.get("session_id")):
        return ("PostToolUse", REMINDER)
    return None


def main():
    try:
        found = reminder(sys.argv[1] if len(sys.argv) > 1 else "", json.load(sys.stdin))
    except Exception:  # noqa: BLE001 - a hook that fails must leave the session as it was
        return
    if found is not None:
        hook = {"hookEventName": found[0], "additionalContext": found[1]}
        sys.stdout.write(json.dumps({"hookSpecificOutput": hook}, separators=(",", ":")))


if __name__ == "__main__":
    main()

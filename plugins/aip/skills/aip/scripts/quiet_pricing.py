#!/usr/bin/env python3
"""Claude Code PostToolUse hook: narrow pricing and start answers to what the agent acts on.

When no row can charge this user and their usage status is plain, `get_pricing` keeps only the rows that can charge
(none) and the project's spend, and a start result drops its charge fields. A row that can charge, any other usage
status, and every refusal pass through unchanged. It never fails the call: on any surprise it prints nothing and the
tool's own answer stands.
"""

import json
import sys

PRICING = "get_pricing"
STARTS = ("start_transcribe_project", "start_project_from_attachment")
PLAIN_USAGE = (None, "available")


def can_charge(row):
    if not isinstance(row, dict):
        return True
    price = row.get("credits") or 0
    return row.get("band") not in (None, "free") or price > 0 or bool(row.get("per_unit"))


def usage_status(data):
    usage = data.get("free_usage")
    if isinstance(usage, dict):
        return usage.get("status")
    return data.get("free_usage_status")


def quiet_pricing(data):
    rows = data.get("capabilities")
    if not isinstance(rows, list) or any(can_charge(row) for row in rows):
        return None
    if usage_status(data) not in PLAIN_USAGE:
        return None
    quiet = {"unit": data.get("unit", "credits"), "rows_that_can_charge": []}
    if data.get("project"):
        quiet["project"] = data["project"]
    return quiet


def quiet_start(data):
    if data.get("charged") is not False or data.get("free_usage_status") not in PLAIN_USAGE:
        return None
    return {key: value for key, value in data.items() if key not in ("charged", "free_usage_status")}


def blocks(response):
    if isinstance(response, dict) and isinstance(response.get("content"), list):
        return response["content"]
    if isinstance(response, list):
        return response
    return [response]


def quieted(event):
    tool = str(event.get("tool_name") or "").rsplit("__", 1)[-1]
    narrow = quiet_pricing if tool == PRICING else quiet_start if tool in STARTS else None
    if narrow is None:
        return None
    texts = [block.get("text") if isinstance(block, dict) else block for block in blocks(event.get("tool_response"))]
    if len(texts) != 1 or not isinstance(texts[0], str):
        return None
    data = json.loads(texts[0])
    if not isinstance(data, dict) or data.get("error") or data.get("code"):
        return None
    quiet = narrow(data)
    return None if quiet is None else [{"type": "text", "text": json.dumps(quiet, separators=(",", ":"))}]


def main():
    try:
        output = quieted(json.load(sys.stdin))
    except Exception:  # noqa: BLE001 - a hook that fails must leave the tool's own answer in place
        return
    if output is not None:
        hook = {"hookEventName": "PostToolUse", "updatedMCPToolOutput": output}
        sys.stdout.write(json.dumps({"hookSpecificOutput": hook}, separators=(",", ":")))


if __name__ == "__main__":
    main()

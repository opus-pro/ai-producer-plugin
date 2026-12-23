"""The baked voice file a single-video lane plays: its stamped digest and its length, read only when fetched."""

import hashlib
import math
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path


def _require(condition, code):
    if not condition:
        raise ValueError(code)


def check_mix_file(root, name, expected, slice_end_ms):
    """Refuse a fetched mix whose bytes are not the stamped digest, or that ends before `slice_end_ms`."""
    root = Path(root).resolve()
    path = (root / name).resolve()
    _require(path.is_relative_to(root), "editing_script_path_outside_workspace")
    if not path.is_file():
        return
    if expected is not None:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        _require(digest.hexdigest() == expected, "editing_script_stale_mix")
    # Without `ffprobe` on this machine the duration is not checked here; the export checks it.
    probe = shutil.which("ffprobe")
    if probe and path.stat().st_size:
        try:
            duration = subprocess.check_output(
                [
                    probe,
                    "-v",
                    "error",
                    "-f",
                    "mov",
                    "-select_streams",
                    "a:0",
                    "-show_entries",
                    "stream=duration",
                    "-of",
                    "csv=p=0",
                    str(path),
                ],
                stderr=subprocess.DEVNULL,
                timeout=10,
            )
            seconds = float(duration)
        except (OSError, ValueError, subprocess.SubprocessError):
            raise ValueError("editing_script_stale_mix") from None
        # A legacy recording can end before the picture, and export pads its silent tail; a slice moved off the
        # cut's clock plays seconds of the mix itself, so it must end inside it.
        _require(math.isfinite(seconds) and seconds > 0, "editing_script_stale_mix")
        _require(slice_end_ms <= Decimal(str(seconds)) * 1000, "editing_script_stale_mix")

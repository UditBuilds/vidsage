"""VidSage smoke test.

A lightweight, dependency-free sanity check that the core building blocks
work before deploying or publishing. Run it with:

    python demo_test.py
"""

import sys

# Ensure emoji/unicode output works even on legacy Windows consoles (cp1252).
try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

from models.extraction import init_db
from services.extractor import format_seconds
from services.transcript import get_video_id


# Track overall pass/fail across every check.
_all_passed = True


def _check(name, condition, detail=""):
    """Print a PASS/FAIL line and record the result."""
    global _all_passed
    status = "PASS" if condition else "FAIL"
    line = f"[{status}] {name}"
    if detail:
        line += f"  ->  {detail}"
    print(line)
    if not condition:
        _all_passed = False


def test_db_connection():
    """init_db() should create the schema without raising."""
    try:
        init_db()
        _check("DB connection (init_db)", True, "schema initialized")
    except Exception as exc:  # noqa: BLE001
        _check("DB connection (init_db)", False, f"{type(exc).__name__}: {exc}")


def test_format_seconds():
    """format_seconds should match expected human-readable timestamps."""
    cases = [
        (0, "0:00"),
        (59, "0:59"),
        (93.5, "1:33"),
        (3661, "1:01:01"),
        (7200, "2:00:00"),
    ]
    for seconds, expected in cases:
        got = format_seconds(seconds)
        _check(
            f"format_seconds({seconds})",
            got == expected,
            f"got '{got}', expected '{expected}'",
        )


def test_get_video_id():
    """get_video_id should parse the common YouTube URL formats."""
    expected_id = "dQw4w9WgXcQ"
    cases = [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ",
        "https://www.youtube.com/shorts/dQw4w9WgXcQ",
        "https://www.youtube.com/embed/dQw4w9WgXcQ",
    ]
    for url in cases:
        got = get_video_id(url)
        _check(
            f"get_video_id({url})",
            got == expected_id,
            f"got '{got}'",
        )


def main():
    print("=" * 52)
    print(" VidSage smoke test")
    print("=" * 52)

    test_db_connection()
    print("-" * 52)
    test_format_seconds()
    print("-" * 52)
    test_get_video_id()
    print("=" * 52)

    if _all_passed:
        print("VidSage is ready 🚀")
        return 0
    print("Some checks FAILED — see above.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

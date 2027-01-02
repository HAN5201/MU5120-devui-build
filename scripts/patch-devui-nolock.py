#!/usr/bin/env python3
"""U50 Pro: power-key screen-off must NOT lock the screen any more.

Pressing the power key calls screen_off() and then enter_lock(0).  The lock
preview ignores taps and only unlocks on a ≥600 ms still hold; on this panel
users could not unlock it (and unlocking jumps into the power menu).  With
lock_idle=0 and DEVUI_NO_BOOT_LOCK=1 the only remaining lock entry was the
power key, so drop it: short press = screen off / on only.

Usage: patch-devui-nolock.py <devui-source-root>
"""

import argparse
import pathlib
import re

# The power key and auto screen-off used to call enter_lock(0) right after
# screen_off().  That leaves the device in the "hold to unlock" preview, where
# taps and swipes are ignored until the user holds the screen for >=600 ms.
# Remove both calls (the explicit lock_idle auto-lock remains untouched).
POWER_LOCK_RE = re.compile(
    r"(?mi)^([ \t]*)enter_lock\(0\);[ \t]*/\*[^\n]*power[ -]?key[^\n]*\*/[ \t]*$"
)
AUTOOFF_LOCK_RE = re.compile(
    r"(?mi)^([ \t]*)enter_lock\(0\);[ \t]*/\*[^\n]*(?:auto[ -]?screen[ -]?off|auto[ -]?off)[^\n]*\*/[ \t]*$"
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()

    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if "power-key screen-off no longer locks" in text:
        print("htmlmain.c: power-key lock already removed")
        return
    text, power_n = POWER_LOCK_RE.subn(
        r"\1/* U50: power-key screen-off no longer locks the screen. */", text, count=1
    )
    text, auto_n = AUTOOFF_LOCK_RE.subn(
        r"\1/* U50: auto screen-off no longer locks the screen. */", text, count=1
    )
    if not power_n:
        raise SystemExit("htmlmain.c: power-key enter_lock(0) anchor missing")
    path.write_text(text, encoding="utf-8")
    print(
        "htmlmain.c: removed power-key lock"
        + (" and auto-off lock" if auto_n else "")
    )


if __name__ == "__main__":
    main()

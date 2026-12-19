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

ANCHOR = "                    enter_lock(0);   /* power key locks the screen */\n"
REPLACEMENT = "                    /* U50: power-key screen-off no longer locks the screen. */\n"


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
    if ANCHOR not in text:
        raise SystemExit("htmlmain.c: power-key lock anchor missing")
    text = text.replace(ANCHOR, REPLACEMENT, 1)
    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: power-key screen-off no longer locks the screen")


if __name__ == "__main__":
    main()

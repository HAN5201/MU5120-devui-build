#!/usr/bin/env python3
"""U50 Pro / MU5120: keep the long-press-unlock lock screen, fixed.

Requested UX (2026-12-23):
  * idle auto screen-off (自動息屏) / short power key -> screen off AND lock
  * wake (tap dark screen or power key) -> locked preview "长按解锁"
  * hold the screen (or long-press power) -> unlock to the MAIN PAGE

The previous wake patch removed enter_lock from auto screen-off, and the
nolock patch removed it from the power key; restore both.  The power-key
long-press unlock used to jump straight into the power menu (menu = 1) —
keep it on the main page instead (menu = 0).  Also reset menu = 0 before
locking so a stale power menu can never appear after unlock.

Usage: patch-devui-lock.py <devui-source-root>
"""

import argparse
import pathlib

A_POWER_OLD = "                    /* U50: power-key screen-off no longer locks the screen. */\n"
A_POWER_NEW = ("                    menu = 0;\n"
               "                    enter_lock(0);   /* U50: power key locks; hold screen/power to unlock */\n")

A_AUTO_OLD = "            /* U50: auto screen-off no longer locks the screen. */\n"
A_AUTO_NEW = ("            menu = 0;\n"
              "            enter_lock(0);   /* U50: auto screen-off locks; hold screen/power to unlock */\n")

A_UNLOCK_OLD = "                menu = 1; g_pwr_confirm = 0;\n"
A_UNLOCK_NEW = "                menu = 0; g_pwr_confirm = 0;\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()

    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if "U50: power key locks; hold screen/power to unlock" in text:
        print("htmlmain.c: lock patch already applied")
        return
    for old, new in ((A_POWER_OLD, A_POWER_NEW), (A_AUTO_OLD, A_AUTO_NEW), (A_UNLOCK_OLD, A_UNLOCK_NEW)):
        if old not in text:
            raise SystemExit("htmlmain.c: lock patch anchor missing: " + old.strip()[:60])
        text = text.replace(old, new, 1)
    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: lock on autooff/power-key restored; power-key unlock -> main page (menu=0)")


if __name__ == "__main__":
    main()

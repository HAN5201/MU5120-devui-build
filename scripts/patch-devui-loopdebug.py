#!/usr/bin/env python3
"""Log DevUI's UI state-machine flags so a stuck tap gate can be found.

Taps reach the touch queue (`queue-tap`) but are never consumed, so the gate
    if (!pressed && !prev_press && !dragging && !menu) { ... consume tap ... }
must be stuck. While DEVUI_TAP_DEBUG is set, print those flags every ~60 loop
iterations.

Usage: patch-devui-loopdebug.py <devui-source-root>
"""

import argparse
import pathlib

ANCHOR = """            if (!pressed && !prev_press && !dragging && !menu) {
                int sx, sy, ex, ey, queued_motion = 0;"""

REPLACEMENT = """            if (getenv("DEVUI_TAP_DEBUG")) {
                static int s_dbg_n = 0;
                if ((++s_dbg_n % 60) == 0)
                    fprintf(stderr, "loop-state pressed=%d prev=%d dragging=%d menu=%d lock=%d modal=%d sms=%d tapq=%d\\n",
                            pressed, prev_press, dragging, menu, g_lock_state, g_modal, g_sms_open,
                            touch.tapq_head != touch.tapq_tail);
            }
            if (!pressed && !prev_press && !dragging && !menu) {
                int sx, sy, ex, ey, queued_motion = 0;"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()

    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if "loop-state" in text:
        print("htmlmain.c: loop state debug already patched")
        return
    if ANCHOR not in text:
        raise SystemExit("htmlmain.c: tap gate anchor missing")
    text = text.replace(ANCHOR, REPLACEMENT, 1)
    if "#include <stdlib.h>" not in text:
        text = text.replace("#include <stdio.h>", "#include <stdio.h>\n#include <stdlib.h>", 1)
    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: loop-state debug added")


if __name__ == "__main__":
    main()

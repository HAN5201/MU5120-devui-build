#!/usr/bin/env python3
"""Log the state of the release branch so the dead tap path can be found.

Touches arrive and taps get queued, but neither the inline click on release nor
the queue consumer runs, so the release handling must be short-circuited by an
earlier branch (edge pull / back pull / sliding / segging / drag_dir / scroll_dir).
Print all of them once per release while DEVUI_TAP_DEBUG is set.

Usage: patch-devui-releasedbg.py <devui-source-root>
"""

import argparse
import pathlib

ANCHOR = """                int release_was_tap = dragging && !sliding && !segging && !edge_pull && !back_pull &&
                                      drag_dir == 0 && scroll_dir == 0 &&
                                      rel_dx * rel_dx + rel_dy * rel_dy <= 14 * 14;"""

REPLACEMENT = """                int release_was_tap = dragging && !sliding && !segging && !edge_pull && !back_pull &&
                                      drag_dir == 0 && scroll_dir == 0 &&
                                      rel_dx * rel_dx + rel_dy * rel_dy <= 14 * 14;
                if (getenv("DEVUI_TAP_DEBUG"))
                    fprintf(stderr, "release dragging=%d dir=%d scroll=%d edge=%d back=%d slide=%d seg=%d tap=%d rel=%d,%d menu=%d\\n",
                            dragging, drag_dir, scroll_dir, edge_pull, back_pull, sliding, segging,
                            release_was_tap, rel_dx, rel_dy, menu);"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()

    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if "release dragging=%d" in text:
        print("htmlmain.c: release debug already patched")
        return
    if ANCHOR not in text:
        raise SystemExit("htmlmain.c: release_was_tap anchor missing")
    text = text.replace(ANCHOR, REPLACEMENT, 1)
    if "#include <stdlib.h>" not in text:
        text = text.replace("#include <stdio.h>", "#include <stdio.h>\n#include <stdlib.h>", 1)
    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: release-branch debug added")


if __name__ == "__main__":
    main()

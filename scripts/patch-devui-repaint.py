#!/usr/bin/env python3
"""Force a periodic full repaint on the U50 Pro.

The vendor power stack periodically blanks the panel (backlight 0) and the
framebuffer comes back all zeros, but DevUI only blits rows whose canvas content
changed — so after an external blank the panel stays black even though DevUI is
alive. Repainting the whole canvas every few seconds makes the panel recover on
its own.

Usage: patch-devui-repaint.py <devui-source-root>
"""

import argparse
import pathlib

ANCHOR = """        int need_render = 0, animating = 0;
        int live_changed = data_backend_poll(now);"""

REPLACEMENT = """        int need_render = 0, animating = 0;
        /* U50 Pro: the vendor stack can blank the panel externally and leave the
         * framebuffer zeroed; DevUI's incremental blit then never repaints.
         * Pushing the whole canvas every few seconds self-heals that. */
        {
            static uint32_t s_repaint_ms;
            if (getenv("DEVUI_FORCE_SCREEN_ON") && (uint32_t)(now - s_repaint_ms) > 3000u) {
                s_repaint_ms = now;
                drm_disp_dirty(&disp, 0, 0, disp.width - 1, disp.height - 1);
            }
        }
        int live_changed = data_backend_poll(now);"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()

    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if "Pushing the whole canvas every few seconds" in text:
        print("htmlmain.c: periodic repaint already patched")
        return
    if ANCHOR not in text:
        raise SystemExit("htmlmain.c: loop body anchor missing")
    text = text.replace(ANCHOR, REPLACEMENT, 1)
    if "#include <stdlib.h>" not in text:
        text = text.replace("#include <stdio.h>", "#include <stdio.h>\n#include <stdlib.h>", 1)
    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: periodic full repaint added")


if __name__ == "__main__":
    main()

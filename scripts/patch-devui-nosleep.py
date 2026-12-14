#!/usr/bin/env python3
"""Never let DevUI blank the panel (U50 Pro).

The vendor display driver owns panel power on the U50 Pro. DevUI's screen_off()
blanks the framebuffer and the backlight node, which leaves the device looking
dead (and a blank panel plus a vendor power event previously ended in a full
/cache wipe). With DEVUI_FORCE_SCREEN_ON the UI simply never sleeps.

Usage: patch-devui-nosleep.py <devui-source-root>
"""

import argparse
import pathlib

OLD = """static void screen_off(drm_disp_t *d)
{
    als_close();"""

NEW = """static void screen_off(drm_disp_t *d)
{
    /* U50 Pro: the vendor driver owns panel power; blanking here leaves the
     * device dark and unstable, so the forced-on build never sleeps. */
    if (getenv("DEVUI_FORCE_SCREEN_ON") && *getenv("DEVUI_FORCE_SCREEN_ON") != '0')
        return;
    als_close();"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()

    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if "vendor driver owns panel power" in text:
        print("htmlmain.c: screen_off already skipped")
        return
    if OLD not in text:
        raise SystemExit("htmlmain.c: screen_off anchor missing")
    text = text.replace(OLD, NEW, 1)
    if "#include <stdlib.h>" not in text:
        text = text.replace("#include <stdio.h>", "#include <stdio.h>\n#include <stdlib.h>", 1)
    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: screen_off skipped under DEVUI_FORCE_SCREEN_ON")


if __name__ == "__main__":
    main()

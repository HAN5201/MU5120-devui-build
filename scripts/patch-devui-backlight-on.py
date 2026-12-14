#!/usr/bin/env python3
"""Keep DevUI from starting in the "screen off" state on the ZTE U50 Pro.

`backlight_init()` decides the screen state from the sysfs brightness value.
On this device the vendor power manager very often has the backlight at 0 (or
resets it) when DevUI starts, so `s_is_on` becomes 0 — and the main loop then
executes:

    if (!on_now) { touch_input_clear_taps(&touch); pressed = 0; ... }

i.e. every tap is discarded and the panel appears not to react at all. With
DEVUI_FORCE_SCREEN_ON set (the launcher exports it) the state is forced on.

Usage: patch-devui-backlight-on.py <devui-source-root>
"""

import argparse
import pathlib

ANCHOR = """void backlight_init(void)
{
    int cur = read_int(BL_BRIGHTNESS, 0);
    int max = read_int(BL_MAX, 255);
    if (cur > 0) { s_on_level = cur; s_is_on = 1; }
    else         { s_on_level = max; s_is_on = 0; }
}"""

REPLACEMENT = """void backlight_init(void)
{
    int cur = read_int(BL_BRIGHTNESS, 0);
    int max = read_int(BL_MAX, 255);
    /* U50 Pro: the vendor power manager may hold the backlight at 0 while DevUI
     * starts. Treating that as "screen off" makes the main loop discard every
     * touch (touch_input_clear_taps), so the UI looks dead. */
    if (getenv("DEVUI_FORCE_SCREEN_ON") && *getenv("DEVUI_FORCE_SCREEN_ON") != '0') {
        s_on_level = cur > 0 ? cur : 200;
        s_is_on = 1;
        return;
    }
    if (cur > 0) { s_on_level = cur; s_is_on = 1; }
    else         { s_on_level = max; s_is_on = 0; }
}"""


def patch_skip_boot_lock(root: pathlib.Path) -> None:
    """Do not boot into the locked preview when DEVUI_FORCE_SCREEN_ON is set.

    DevUI's boot path calls enter_lock(0) which sets g_lock_state = 1. That state
    is described in the loop as "locked preview: page 1 with live data, no
    actions" — the UI looks perfectly normal but ignores every tap. On the U50
    Pro there is no PIN and no touch-driven unlock, so the panel appeared dead.
    """
    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if "DEVUI_FORCE_SCREEN_ON" in text and "boot into the locked preview" not in text.split("DEVUI_FORCE_SCREEN_ON")[0]:
        pass
    old = """        enter_lock(0);                        /* boot into the locked preview */
        render(&disp, CUR_PATH);"""
    new = """        /* U50 Pro: boot into the locked preview with long-press-to-unlock (like
         * the vendor UI). DEVUI_NO_BOOT_LOCK=1 skips it. */
        if (!(getenv("DEVUI_NO_BOOT_LOCK") && *getenv("DEVUI_NO_BOOT_LOCK") != '0'))
            enter_lock(0);                    /* boot into the locked preview */
        render(&disp, CUR_PATH);"""
    if old not in text:
        if "boot into the locked preview with long-press" in text:
            print("htmlmain.c: boot lock already handled")
            return
        raise SystemExit("htmlmain.c: boot lock anchor missing")
    text = text.replace(old, new, 1)
    if "#include <stdlib.h>" not in text:
        text = text.replace("#include <stdio.h>", "#include <stdio.h>\n#include <stdlib.h>", 1)
    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: boot lock kept (long-press unlock); DEVUI_NO_BOOT_LOCK skips")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()

    path = root / "src" / "backlight.c"
    text = path.read_text(encoding="utf-8")
    if "DEVUI_FORCE_SCREEN_ON" in text:
        print("backlight.c: forced screen-on already patched")
        return
    if ANCHOR not in text:
        raise SystemExit("backlight.c: backlight_init anchor missing")
    text = text.replace(ANCHOR, REPLACEMENT, 1)
    if "#include <stdlib.h>" not in text:
        text = text.replace("#include <stdio.h>", "#include <stdio.h>\n#include <stdlib.h>", 1)
    path.write_text(text, encoding="utf-8")
    print("backlight.c: DEVUI_FORCE_SCREEN_ON support added")
    patch_skip_boot_lock(root)


if __name__ == "__main__":
    main()

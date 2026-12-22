#!/usr/bin/env python3
"""U50 Pro / MU5120: make auto screen-off usable (no lock, tap to wake).

With 自動息屏 (autooff) enabled in the control centre, the DevUI does

    screen_off(&disp); ... enter_lock(0);

so after the idle timeout the panel goes dark AND the lock preview ("长按解锁")
is shown.  Tapping does nothing (locked preview ignores taps), the unlock hold
is easy to miss, and unlocking jumps to the power menu -> "屏幕不动".

This patch:
  * removes enter_lock(0) from the auto screen-off block (screen just turns off)
  * makes a tap on the dark screen wake it (like the power key)

Usage: patch-devui-wake.py <devui-source-root>
"""

import argparse
import pathlib

AUTO_OLD = """        if (g_autooff_ms > 0 && backlight_is_on() && now - last_act >= (uint32_t)g_autooff_ms) {
            screen_off(&disp);
            if (ext_ok) devui_ext_deactivate(&ext);
            enter_lock(0);
        }
"""

AUTO_NEW = """        if (g_autooff_ms > 0 && backlight_is_on() && now - last_act >= (uint32_t)g_autooff_ms) {
            screen_off(&disp);
            if (ext_ok) devui_ext_deactivate(&ext);
            /* U50: auto screen-off no longer locks the screen. */
        }
"""

DARK_OLD = """        if (!on_now) {
            /* screen off: ignore touch entirely and discard any taps the panel
             * reported while dark, so they can't replay on wake. Power key is the
             * only way to wake (double-tap-to-wake removed). */
            touch_input_clear_taps(&touch);
            pressed = 0;
            scroll_inertia = 0; scroll_track_valid = 0; scroll_v = 0.0f;
        } else if (g_lock_state == 1) {
"""

DARK_NEW = """        if (!on_now) {
            /* U50: a tap on the dark screen wakes it (power key still works too). */
            if (pressed) {
                screen_on(&disp, g_charge_boot ? NULL : CUR_PATH);
                touch_input_clear_taps(&touch);
                pressed = 0;
                last_act = now;
            }
            scroll_inertia = 0; scroll_track_valid = 0; scroll_v = 0.0f;
        } else if (g_lock_state == 1) {
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()

    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if "auto screen-off no longer locks" in text:
        print("htmlmain.c: wake patch already applied")
        return
    if AUTO_OLD not in text:
        raise SystemExit("htmlmain.c: autooff anchor missing")
    text = text.replace(AUTO_OLD, AUTO_NEW, 1)
    if DARK_OLD not in text:
        raise SystemExit("htmlmain.c: dark-screen anchor missing")
    text = text.replace(DARK_OLD, DARK_NEW, 1)
    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: autooff no longer locks; tap-to-wake added")


if __name__ == "__main__":
    main()

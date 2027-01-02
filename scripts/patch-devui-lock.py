#!/usr/bin/env python3
"""U50 Pro / MU5120: restore the lock screen with an easy swipe-up unlock.

Requested UX:
  * power key / auto screen-off -> screen off AND lock
  * wake -> locked preview with an "上滑解锁" badge
  * swipe up (or keep the 600 ms hold as a fallback) -> unlock to the page;
    with a PIN, swipe up opens the PIN pad

The earlier nolock/wake patches removed enter_lock(0); this final patch
restores it and replaces the old long-press-only unlock with a swipe-up
gesture, so the locked preview no longer looks like dead touch input.

Usage: patch-devui-lock.py <devui-source-root>
"""

import argparse
import pathlib

A_POWER_OLD = "                    /* U50: power-key screen-off no longer locks the screen. */\n"
A_POWER_NEW = "                    enter_lock(0);   /* U50: power-key screen-off locks the screen */\n"

A_AUTO_OLD = "            /* U50: auto screen-off no longer locks the screen. */\n"
A_AUTO_NEW = "            enter_lock(0);   /* U50: auto screen-off locks the screen */\n"

HINT_OLD = '    const char *hint = lock_enabled() ? "滑动输入密码" : "长按解锁";\n'
HINT_NEW = '    const char *hint = lock_enabled() ? "上滑输入密码" : "上滑解锁";\n'

MOVE_OLD = """                if (dx * dx + dy * dy > 22 * 22) {
                    lock_holding = 0;                /* a swipe: opens the pad, never unlocks */
                    g_lock_hold = 0;
                    if (lock_enabled()) { g_lock_state = 3; g_pin_entry[0] = 0; g_lock_err = 0; g_scroll = 0; }
                    need_render = 1;
                } else if (held >= need) {
"""
MOVE_NEW = """                if (dx * dx + dy * dy > 22 * 22) {
                    lock_holding = 0;                /* a swipe: decide on release */
                    g_lock_hold = 0;
                    need_render = 1;
                } else if (held >= need) {
"""

RELEASE_OLD = """            } else if (!pressed && prev_press) {
                lock_holding = 0;
                if (g_lock_hold) { g_lock_hold = 0; need_render = 1; }
                touch_input_clear_taps(&touch);
            }
"""
RELEASE_NEW = """            } else if (!pressed && prev_press) {
                int dx = x - down_x, dy = y - down_y;
                /* U50: an upward swipe is the primary unlock gesture.  With a PIN
                 * it opens the PIN pad; without one it returns to the active page.
                 * A still hold is kept as a fallback for accessibility. */
                int swipe_up = dy < -30 && -dy > (dx < 0 ? -dx : dx);
                lock_holding = 0;
                if (g_lock_hold) { g_lock_hold = 0; need_render = 1; }
                if (swipe_up && g_lock_state == 1) {
                    g_lock_hold = 0;
                    if (lock_enabled()) {
                        g_lock_state = 3; g_pin_entry[0] = 0; g_lock_err = 0; g_scroll = 0;
                    } else {
                        g_lock_state = 0; g_scroll = 0;
                    }
                    need_render = 1;
                }
                touch_input_clear_taps(&touch);
            }
"""

A_UNLOCK_OLD = "                menu = 1; g_pwr_confirm = 0;\n"
A_UNLOCK_NEW = "                menu = 0; g_pwr_confirm = 0;\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()

    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if ("U50: power-key screen-off locks the screen" in text
            and "int swipe_up = dy < -30" in text
            and HINT_NEW in text):
        print("htmlmain.c: swipe-up lock patch already applied")
        return

    for old, new in ((A_POWER_OLD, A_POWER_NEW), (A_AUTO_OLD, A_AUTO_NEW)):
        if old in text:
            text = text.replace(old, new, 1)
        elif new not in text:
            raise SystemExit("htmlmain.c: lock enter_lock anchor missing: " + old.strip()[:60])

    if HINT_OLD in text:
        text = text.replace(HINT_OLD, HINT_NEW, 1)
    elif HINT_NEW not in text:
        raise SystemExit("htmlmain.c: lock hint anchor missing")

    if MOVE_OLD in text:
        text = text.replace(MOVE_OLD, MOVE_NEW, 1)
    elif MOVE_NEW not in text:
        raise SystemExit("htmlmain.c: lock swipe block anchor missing")

    if RELEASE_OLD in text:
        text = text.replace(RELEASE_OLD, RELEASE_NEW, 1)
    elif RELEASE_NEW not in text:
        raise SystemExit("htmlmain.c: lock release block anchor missing")

    if A_UNLOCK_OLD in text:
        text = text.replace(A_UNLOCK_OLD, A_UNLOCK_NEW, 1)

    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: lock restored; swipe-up unlock added; hint updated")


if __name__ == "__main__":
    main()

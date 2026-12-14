#!/usr/bin/env python3
"""Keep DevUI on the real panel touch device (ZTE U50 Pro, MU5120).

Other evdev clients on this device publish their own virtual multitouch device
(fbcast creates one for remote taps). DevUI scanned /dev/input in readdir order
and picked that virtual device, which has two consequences:

  * the panel stopped reacting to real touches (DevUI was reading the wrong
    device), and
  * when the virtual device disappeared (fbcast restart) the read failed and
    DevUI exited silently, which looked like a crash.

This patch ignores devices whose name contains fbcast/uinput/virtual and lets
DEVUI_TOUCH_DEV force one exact node (e.g. /dev/input/event2).

Usage: patch-devui-touch.py <devui-source-root>
"""

import argparse
import pathlib

HELPER = """
/* Virtual multitouch devices published by other evdev clients (fbcast's
 * remote-tap surface) must never be mistaken for the panel. */
static int device_is_ignored(const char *name)
{
    static const char *const bad[] = { "fbcast", "uinput", "virtual" };
    for (size_t i = 0; i < sizeof bad / sizeof bad[0]; i++)
        if (strstr(name, bad[i]))
            return 1;
    return 0;
}

static void device_name_of(const char *event, char *out, size_t cap)
{
    char path[288];
    snprintf(path, sizeof path, "/sys/class/input/%s/device/name", event);
    FILE *fp = fopen(path, "r");
    if (!fp) { out[0] = 0; return; }
    if (!fgets(out, (int)cap, fp)) out[0] = 0;
    fclose(fp);
    size_t n = strlen(out);
    while (n && (out[n - 1] == '\\n' || out[n - 1] == '\\r')) out[--n] = 0;
}
"""

OLD_LOOP = """        int use_mt = 0;
        if (probe_is_touch(fd, &use_mt)) {"""

NEW_LOOP = """        int use_mt = 0;
        char devname[64];
        device_name_of(de->d_name, devname, sizeof devname);
        /* An explicit DEVUI_TOUCH_DEV always wins (tests, unusual hardware). */
        {
            const char *want = getenv("DEVUI_TOUCH_DEV");
            if (want && *want) {
                const char *base = strrchr(want, '/');
                base = base ? base + 1 : want;
                if (strcmp(base, de->d_name) != 0) {
                    close(fd);
                    continue;
                }
            } else if (device_is_ignored(devname)) {
                close(fd);
                continue;
            }
        }
        fprintf(stderr, "touch: probe %s (%s)\\n", path, devname[0] ? devname : "?");
        if (probe_is_touch(fd, &use_mt)) {"""


def patch_tap_debug(root: pathlib.Path) -> None:
    """Log received tap coordinates / raw axis values when DEVUI_TAP_DEBUG is set.

    Needed because the U50 Pro panel reports touches but DevUI's hit testing can
    fail silently; the log tells us whether events arrive and where they land.
    """
    path = root / "src" / "touch_input.c"
    text = path.read_text(encoding="utf-8")
    if "DEVUI_TAP_DEBUG" in text:
        print("touch_input.c: tap debug already patched")
        return

    old_tap = """int touch_input_take_latest_tap(touch_input_t *t, int *x, int *y)
{
    int got = 0, tx = 0, ty = 0;
    while (touch_input_take_tap(t, &tx, &ty)) {
        got = 1;
        *x = tx;
        *y = ty;
    }
    return got;
}"""
    new_tap = """int touch_input_take_latest_tap(touch_input_t *t, int *x, int *y)
{
    int got = 0, tx = 0, ty = 0;
    while (touch_input_take_tap(t, &tx, &ty)) {
        got = 1;
        *x = tx;
        *y = ty;
        if (getenv("DEVUI_TAP_DEBUG"))
            fprintf(stderr, "tap %d,%d\\n", tx, ty);
    }
    return got;
}"""
    if old_tap not in text:
        raise SystemExit("touch_input.c: take_latest_tap anchor missing")
    text = text.replace(old_tap, new_tap, 1)

    old_syn = """            int was = t->pressed;
            t->cur_x = sx;
            t->cur_y = sy;"""
    new_syn = """            if (getenv("DEVUI_TAP_DEBUG"))
                fprintf(stderr, "raw %d,%d -> %d,%d press=%d\\n",
                        t->raw_cur_x, t->raw_cur_y, sx, sy, new_press);
            int was = t->pressed;
            t->cur_x = sx;
            t->cur_y = sy;"""
    if old_syn not in text:
        raise SystemExit("touch_input.c: SYN report anchor missing")
    text = text.replace(old_syn, new_syn, 1)


    # 入队点记录（覆盖所有消费路径，包括直接 take_tap 的分支）
    old_queue = "        t->tapq_x[t->tapq_tail] = t->press_x;"
    new_queue = """        if (getenv("DEVUI_TAP_DEBUG"))
            fprintf(stderr, "queue-tap %d,%d (move_max=%d)\\n",
                    t->press_x, t->press_y, t->move_max);
        t->tapq_x[t->tapq_tail] = t->press_x;"""
    if old_queue in text:
        text = text.replace(old_queue, new_queue, 1)
    else:
        print("touch_input.c: warn tap queue anchor missing")

    # 原始消费点记录
    old_take = """    if (t->tapq_head == t->tapq_tail) return 0;   /* empty */
    *x = t->tapq_x[t->tapq_head];"""
    new_take = """    if (t->tapq_head == t->tapq_tail) return 0;   /* empty */
    if (getenv("DEVUI_TAP_DEBUG"))
        fprintf(stderr, "consume-tap %d,%d\\n", t->tapq_x[t->tapq_head], t->tapq_y[t->tapq_head]);
    *x = t->tapq_x[t->tapq_head];"""
    if old_take in text:
        text = text.replace(old_take, new_take, 1)
    else:
        print("touch_input.c: warn take_tap anchor missing")
    if "#include <stdlib.h>" not in text:
        text = text.replace("#include <stdio.h>", "#include <stdio.h>\n#include <stdlib.h>", 1)
    path.write_text(text, encoding="utf-8")
    print("touch_input.c: DEVUI_TAP_DEBUG logging added")


def patch_tap_jitter(root: pathlib.Path) -> None:
    """Judge taps by the maximum movement during the press, not the release frame.

    The tlsc6x panel reports a jumped/reset position together with the release
    (ABS_MT_TRACKING_ID = -1), so DevUI's press->release distance looked larger
    than its 14 px tap threshold: every tap was classified as a swipe and the UI
    never reacted. Track the worst deviation while the finger is down instead.
    """
    hdr = root / "include" / "touch_input.h"
    text = hdr.read_text(encoding="utf-8")
    if "move_max" in text:
        print("touch_input.h: tap jitter fix already patched")
        return
    anchor = "    int press_x, press_y, in_tap;"
    if anchor not in text:
        raise SystemExit("touch_input.h: press_x anchor missing")
    text = text.replace(anchor, anchor + "\n    int move_max;   /* squared max deviation while pressed */", 1)
    hdr.write_text(text, encoding="utf-8")

    path = root / "src" / "touch_input.c"
    text = path.read_text(encoding="utf-8")
    old_press = """            if (!was && new_press) {              /* press down: remember origin */
                t->press_x = sx; t->press_y = sy; t->in_tap = 1;"""
    new_press = """            if (!was && new_press) {              /* press down: remember origin */
                t->press_x = sx; t->press_y = sy; t->in_tap = 1;
                t->move_max = 0;"""
    if old_press not in text:
        raise SystemExit("touch_input.c: press anchor missing")
    text = text.replace(old_press, new_press, 1)

    old_rel = """            } else if (was && !new_press && t->in_tap) {   /* release: latch a tap if it barely moved */
                int dx = sx - t->press_x, dy = sy - t->press_y;"""
    new_rel = """            } else if (was && !new_press && t->in_tap) {   /* release: latch a tap if it barely moved */
                int dx = 0, dy = 0;   /* the release frame jumps: use move_max instead */
                if (t->move_max > 14 * 14) {
                    dx = 15;
                    dy = 15;
                }"""
    if old_rel not in text:
        raise SystemExit("touch_input.c: release anchor missing")
    text = text.replace(old_rel, new_rel, 1)

    old_track = """            s_report_count++;"""
    new_track = """            if (t->pressed) {
                int mdx = sx - t->press_x, mdy = sy - t->press_y;
                int d2 = mdx * mdx + mdy * mdy;
                if (d2 > t->move_max) t->move_max = d2;
            }
            s_report_count++;"""
    if old_track not in text:
        raise SystemExit("touch_input.c: syn counter anchor missing")
    text = text.replace(old_track, new_track, 1)
    path.write_text(text, encoding="utf-8")
    print("touch_input.c: taps judged by press-phase movement (jitter fix)")


def patch_click_position(root: pathlib.Path) -> None:
    """Click where the finger went down, not where the release frame reports.

    The tlsc6x panel reports a jumped position together with the release, so
    html_view_click(x, y) at release time lands tens of pixels away from the
    element the user pressed: taps silently hit nothing. When the gesture was a
    tap (release_was_tap), use down_x/down_y instead.
    """
    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    old = """                } else if (dragging) {                      /* tap -> action */
                    const char *act = html_view_click((float)x, (float)y);"""
    new = """                } else if (dragging) {                      /* tap -> action */
                    /* U50 Pro: the release frame's coordinates jump, so click at
                     * the press position when the gesture was a tap. */
                    int click_x = release_was_tap ? down_x : x;
                    int click_y = release_was_tap ? down_y : y;
                    if (getenv("DEVUI_TAP_DEBUG"))
                        fprintf(stderr, "click at %d,%d (was_tap=%d)\\n",
                                click_x, click_y, release_was_tap);
                    const char *act = html_view_click((float)click_x, (float)click_y);"""
    if old not in text:
        if "click at %d,%d (was_tap=%d)" in text:
            print("htmlmain.c: click position already patched")
            return
        raise SystemExit("htmlmain.c: click anchor missing")
    text = text.replace(old, new, 1)
    if "#include <stdlib.h>" not in text:
        text = text.replace("#include <stdio.h>", "#include <stdio.h>\n#include <stdlib.h>", 1)
    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: tap click uses press position")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()

    path = root / "src" / "touch_input.c"
    text = path.read_text(encoding="utf-8")
    if "device_is_ignored" in text:
        print("touch_input.c: already patched")
        return

    anchor = "int touch_input_init(touch_input_t *t, int screen_w, int screen_h)"
    if anchor not in text:
        raise SystemExit("touch_input.c: init anchor missing")
    text = text.replace(anchor, HELPER + "\n" + anchor, 1)

    if OLD_LOOP not in text:
        raise SystemExit("touch_input.c: probe loop anchor missing")
    text = text.replace(OLD_LOOP, NEW_LOOP, 1)

    if "#include <stdlib.h>" not in text:
        text = text.replace("#include <stdio.h>", "#include <stdio.h>\n#include <stdlib.h>", 1)
    path.write_text(text, encoding="utf-8")
    print("touch_input.c: virtual devices ignored, DEVUI_TOUCH_DEV honoured")
    patch_tap_debug(root)
    patch_tap_jitter(root)
    patch_click_position(root)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""U50 Pro DevUI feature patches: wallpaper compat, power-key feedback.

1. wallpaper paths — the zwrt-datad console writes `wallpaper.png` + `wallpaper.cfg`
   while the open-source DevUI only looked for `wallpaper.jpg` + `wallpaper.conf`,
   so uploaded wallpapers were silently ignored (or crashed when resized wrongly).
   DevUI's loader already cover-scales any size and any format stb_image reads, so
   accepting the console's file names is enough for "size/format unlimited".

2. power button feedback — home page now has a direct 关机 button; the stock
   confirmation is silent (first tap arms, second tap runs). Show a toast so the
   user knows a second tap is required.

Usage: patch-devui-features.py <devui-source-root>
"""

import argparse
import pathlib


def patch_wallpaper_paths(root: pathlib.Path) -> None:
    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if "wallpaper.png" in text:
        print("htmlmain.c: wallpaper paths already patched")
        return
    old = """    snprintf(g_wp_file, sizeof g_wp_file, "%s/wallpaper.jpg", g_app_dir);
    snprintf(g_wp_conf_file, sizeof g_wp_conf_file, "%s/wallpaper.conf", g_app_dir);"""
    new = """    /* U50 Pro: the zwrt-datad console writes wallpaper.png + wallpaper.cfg; the
     * loader accepts any size/format (cover-scaled by html_view_load_wallpaper). */
    snprintf(g_wp_file, sizeof g_wp_file, "%s/wallpaper.png", g_app_dir);
    if (access(g_wp_file, R_OK) != 0)
        snprintf(g_wp_file, sizeof g_wp_file, "%s/wallpaper.jpg", g_app_dir);
    snprintf(g_wp_conf_file, sizeof g_wp_conf_file, "%s/wallpaper.cfg", g_app_dir);
    if (access(g_wp_conf_file, R_OK) != 0)
        snprintf(g_wp_conf_file, sizeof g_wp_conf_file, "%s/wallpaper.conf", g_app_dir);"""
    if old not in text:
        raise SystemExit("htmlmain.c: wallpaper path anchor missing")
    text = text.replace(old, new, 1)
    if "#include <unistd.h>" not in text:
        text = text.replace("#include <stdio.h>", "#include <stdio.h>\n#include <unistd.h>", 1)
    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: wallpaper accepts wallpaper.png+.cfg (and .jpg/.conf fallback)")


def patch_power_toast(root: pathlib.Path) -> None:
    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if "再点一次确认关机" in text:
        print("htmlmain.c: power toast already patched")
        return
    old = """                        if (!strcmp(a, "poweroff")) {
                            if (g_pwr_confirm == 1) {        /* confirmed: blank first (instant feedback), then power off */
                                screen_off(&disp); datad_control_async("device.poweroff", NULL, "poweroff");
                            } else { g_pwr_confirm = 1; g_pwr_until = now + 4000; need_render = 1; }
                        }
                        else if (!strcmp(a, "reboot")) {
                            if (g_pwr_confirm == 2) { screen_off(&disp); datad_control_async("device.reboot", NULL, "reboot"); }
                            else { g_pwr_confirm = 2; g_pwr_until = now + 4000; need_render = 1; }
                        }"""
    new = """                        if (!strcmp(a, "poweroff")) {
                            if (g_pwr_confirm == 1) {        /* confirmed: blank first (instant feedback), then power off */
                                screen_off(&disp); datad_control_async("device.poweroff", NULL, "poweroff");
                            } else {
                                g_pwr_confirm = 1; g_pwr_until = now + 4000;
                                snprintf(g_toast, sizeof g_toast, "再点一次确认关机");
                                g_toast_until = now + 4000;
                                need_render = 1;
                            }
                        }
                        else if (!strcmp(a, "reboot")) {
                            if (g_pwr_confirm == 2) { screen_off(&disp); datad_control_async("device.reboot", NULL, "reboot"); }
                            else {
                                g_pwr_confirm = 2; g_pwr_until = now + 4000;
                                snprintf(g_toast, sizeof g_toast, "再点一次确认重启");
                                g_toast_until = now + 4000;
                                need_render = 1;
                            }
                        }"""
    if old not in text:
        raise SystemExit("htmlmain.c: power confirm anchor missing")
    text = text.replace(old, new, 1)
    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: power confirm now shows a toast")


def patch_lock_badge_scale(root: pathlib.Path) -> None:
    """Scale the lock-screen "长按解锁" badge to the actual canvas.

    Upstream lays the badge out for a 320x480 canvas (x=(320-w)/2, y=430); on the
    U50 Pro canvas (240x360) it was drawn at y=430, i.e. off-screen, so the locked
    preview gave no hint that a long press unlocks it.
    """
    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    old_sig = "static void draw_lock_icon(void)\n{\n    const int w = 132, h = 32, x = (320 - w) / 2, y = 430;"
    new_body = """static void draw_lock_icon(int vw, int vh)
{
    /* Upstream is laid out for 320x480; scale to the real canvas (240x360 here)
     * or the badge lands at y=430, i.e. off-screen. */
    const float sc = (float)vw / 320.0f;
    const int w = (int)(132 * sc), h = (int)(32 * sc);
    const int x = (vw - w) / 2, y = vh - (int)(50 * sc);
    const int fs = (int)(14 * sc);"""
    if old_sig not in text:
        if "draw_lock_icon(int vw, int vh)" in text:
            print("htmlmain.c: lock badge already scaled")
            return
        raise SystemExit("htmlmain.c: draw_lock_icon anchor missing")
    text = text.replace(old_sig, new_body, 1)

    old_cx = """    const float cx = (float)x + 24.f, cy = (float)y + h / 2.f + 1.f;
    int tw = html_view_text_width_px(hint, 14);"""
    new_cx = """    const float cx = (float)x + 24.f * sc, cy = (float)y + h / 2.f + 1.f;
    int tw = html_view_text_width_px(hint, fs);"""
    if old_cx not in text:
        raise SystemExit("htmlmain.c: lock badge centre anchor missing")
    text = text.replace(old_cx, new_cx, 1)

    old_art = """    html_view_arc(cx, cy - 3.f, 4.5f, 2.f, -90.f, 90.f, RGB3(fg), 255);
    html_view_line(cx - 4.5f, cy - 3.f, cx - 4.5f, cy, 2.f, RGB3(fg), 255);
    html_view_line(cx + 4.5f, cy - 3.f, cx + 4.5f, cy, 2.f, RGB3(fg), 255);
    html_view_fill_round_rect((int)cx - 7, (int)cy, 14, 10, 2, RGB3(fg), 255);
    html_view_draw_text_px((int)cx + 14 + (w - 38 - tw) / 2, y + 7, hint, 14, 0, RGB3(fg), 255);"""
    new_art = """    html_view_arc(cx, cy - 3.f * sc, 4.5f * sc, 2.f * sc, -90.f, 90.f, RGB3(fg), 255);
    html_view_line(cx - 4.5f * sc, cy - 3.f * sc, cx - 4.5f * sc, cy, 2.f * sc, RGB3(fg), 255);
    html_view_line(cx + 4.5f * sc, cy - 3.f * sc, cx + 4.5f * sc, cy, 2.f * sc, RGB3(fg), 255);
    html_view_fill_round_rect((int)(cx - 7 * sc), (int)cy, (int)(14 * sc), (int)(10 * sc), 2, RGB3(fg), 255);
    html_view_draw_text_px((int)(cx + 14 * sc) + (w - (int)(38 * sc) - tw) / 2,
                           y + (h - fs) / 2, hint, fs, 0, RGB3(fg), 255);"""
    if old_art not in text:
        raise SystemExit("htmlmain.c: lock badge art anchor missing")
    text = text.replace(old_art, new_art, 1)

    old_call1 = "    if (g_lock_state == 1) draw_lock_icon();   /* locked preview: lock glyph */"
    new_call1 = "    if (g_lock_state == 1) draw_lock_icon(disp->width, disp->height);   /* locked preview: lock glyph */"
    if old_call1 not in text:
        raise SystemExit("htmlmain.c: lock call 1 anchor missing")
    text = text.replace(old_call1, new_call1, 1)

    old_call2 = "    if (g_lock_state == 1) draw_lock_icon();\n    html_view_target_end();"
    new_call2 = "    if (g_lock_state == 1) draw_lock_icon(g_live_d->width, g_live_d->height);\n    html_view_target_end();"
    if old_call2 not in text:
        raise SystemExit("htmlmain.c: lock call 2 anchor missing")
    text = text.replace(old_call2, new_call2, 1)

    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: lock badge scaled to canvas (visible 长按解锁 hint)")


def patch_u50_wifi_netdevs(root: pathlib.Path) -> None:
    """U50 Pro WiFi netdev layout: wlan0 = 2.4G, wlan1 = 5G (U60 uses wlan2).

    zwrt-devui only knows the U60 Pro (wlan0 2.4G / wlan2 5G) and TopFlow
    (wlan0 5G).  On MU5120 the 5G AP is wlan1, so the 5G switch read wlan2
    (missing) as off and the master toggle brought wlan0 down while leaving
    wlan1 up -> WiFi appeared to turn itself off.
    """
    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if "wlan5_dev" in text:
        print("htmlmain.c: U50 wifi netdevs already patched")
        return

    old = "static int dev_is_tf(void) { return g_dev == DEV_TOPFLOW; }"
    new = """static int g_u50;   /* U50 Pro (MU5120): wlan0 = 2.4G, wlan1 = 5G (U60: wlan2 = 5G) */
static int dev_is_tf(void) { return g_dev == DEV_TOPFLOW; }
static const char *wlan5_dev(void) { return g_u50 ? "wlan1" : "wlan2"; }"""
    if old not in text:
        raise SystemExit("htmlmain.c: dev_is_tf anchor missing")
    text = text.replace(old, new, 1)

    old = """static int dev_from_name(const char *s)
{
    return s && (!strcasecmp(s, "mu5252") || !strcasecmp(s, "topflow")) ? DEV_TOPFLOW : DEV_U60;
}"""
    new = """static int dev_from_name(const char *s)
{
    g_u50 = s && (strstr(s, "5120") || !strcasecmp(s, "u50") || !strcasecmp(s, "u50pro"));
    return s && (!strcasecmp(s, "mu5252") || !strcasecmp(s, "topflow")) ? DEV_TOPFLOW : DEV_U60;
}"""
    if old not in text:
        raise SystemExit("htmlmain.c: dev_from_name anchor missing")
    text = text.replace(old, new, 1)

    old = """    if (read_line_file("/sys/class/net/wlan0/operstate", v, sizeof v)) a->w0_up = !strcmp(v, "up");
    if (read_line_file("/sys/class/net/wlan2/operstate", v, sizeof v)) a->w2_up = !strcmp(v, "up");"""
    new = """    if (read_line_file("/sys/class/net/wlan0/operstate", v, sizeof v)) a->w0_up = !strcmp(v, "up");
    {   char dev5[48];   /* U50 Pro: 5G radio is wlan1, not wlan2 */
        snprintf(dev5, sizeof dev5, "/sys/class/net/%s/operstate", wlan5_dev());
        if (read_line_file(dev5, v, sizeof v)) a->w2_up = !strcmp(v, "up");
    }"""
    if old not in text:
        raise SystemExit("htmlmain.c: operstate anchor missing")
    text = text.replace(old, new, 1)

    old = """                  "echo @PS; iw dev wlan0 get power_save 2>/dev/null || iw dev wlan2 get power_save 2>/dev/null;"
                  "echo @ST;");"""
    new = """                  "echo @PS; iw dev wlan0 get power_save 2>/dev/null || iw dev %s get power_save 2>/dev/null;"
                  "echo @ST;", wlan5_dev());"""
    if old not in text:
        raise SystemExit("htmlmain.c: power_save cmd anchor missing")
    text = text.replace(old, new, 1)

    old = """                                snprintf(cmd, sizeof cmd,
                                    "(ifconfig wlan0 %s; ifconfig wlan2 %s) >/dev/null 2>&1", ic, ic);"""
    new = """                                snprintf(cmd, sizeof cmd,
                                    "(ifconfig wlan0 %s; ifconfig %s %s) >/dev/null 2>&1", ic, wlan5_dev(), ic);"""
    if old not in text:
        raise SystemExit("htmlmain.c: wifi master toggle anchor missing")
    text = text.replace(old, new, 1)

    old = """                            snprintf(cmd, sizeof cmd, "ifconfig %s %s >/dev/null 2>&1",
                                     dev_is_tf() ? "wlan0" : is24 ? "wlan0" : "wlan2", on ? "down" : "up");"""
    new = """                            snprintf(cmd, sizeof cmd, "ifconfig %s %s >/dev/null 2>&1",
                                     dev_is_tf() ? "wlan0" : is24 ? "wlan0" : wlan5_dev(), on ? "down" : "up");"""
    if old not in text:
        raise SystemExit("htmlmain.c: wifi band toggle anchor missing")
    text = text.replace(old, new, 1)

    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: U50 wifi netdev mapping patched (5G = wlan1)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()
    patch_wallpaper_paths(root)
    patch_power_toast(root)
    patch_lock_badge_scale(root)
    patch_u50_wifi_netdevs(root)


if __name__ == "__main__":
    main()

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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()
    patch_wallpaper_paths(root)
    patch_power_toast(root)


if __name__ == "__main__":
    main()

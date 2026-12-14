#!/usr/bin/env python3
"""Adapt zwrt-devui for the ZTE U50 Pro (MU5120, armv7).

Ports of upstream behaviour needed on this device:

1. App directory. Upstream hardcodes /data/plugins/zwrt-devui, but /data on the
   U50 Pro is a 2 MB partition; the DevUI bundle lives in /cache instead. Guard
   the default with #ifndef so the build can pass -DDEVUI_DEFAULT_DIR=...

2. Panel rotation. Upstream rotates the framebuffer 180 degrees for the U60 Pro
   (dev_is_tf() decides). The U50 Pro panel is mounted upright, so the default
   becomes env-overridable: DEVUI_PANEL_ROTATE_180=0 means no rotation.

3. Boot mode. Upstream reads the ubus/uci file /etc/config/zwrt_zte_mc_tmp and
   falls back to `silent_boot.mode=nonsilent` on the kernel command line. The
   U50 Pro has neither, so upstream always decided it was a charge-only boot and
   showed the charging screen. This device marks normal boots with
   `androidboot.force_normal_boot=1`, so treat that as normal.

4. (tools/devui/fb_disp.c) The panel is fbdev-only: no DRM/KMS modes. The
   backend also renders into a 4/3 virtual canvas so the upstream 320px pages
   fit the 240x320 panel.

Usage: patch-devui-u50pro.py <devui-source-root>
"""

import argparse
import pathlib

APP_DIR_OLD = '#define DEVUI_DEFAULT_DIR "/data/plugins/zwrt-devui"'

APP_DIR_NEW = """#ifndef DEVUI_DEFAULT_DIR
#define DEVUI_DEFAULT_DIR "/data/plugins/zwrt-devui"
#endif"""

ROT_OLD = "    g_panel_rot = !dev_is_tf();"

ROT_NEW = """    g_panel_rot = !dev_is_tf();
    /* U50 Pro (MU5120) mounts the panel upright, unlike the U60 Pro, so the
     * framebuffer must not be rotated. Overridable at runtime for testing. */
    {
        const char *env_rot = getenv("DEVUI_PANEL_ROTATE_180");
        if (env_rot)
            g_panel_rot = atoi(env_rot) != 0;
    }"""

BOOT_OLD = '    return strstr(cmdline, "silent_boot.mode=nonsilent") != NULL;'

BOOT_NEW = """    /* U50 Pro (MU5120): no ubus/uci mode_main_state config exists, and the
     * kernel command line uses androidboot.force_normal_boot=1 to mark a
     * normal boot. Without this upstream always treats the boot as charge-only. */
    if (strstr(cmdline, "androidboot.force_normal_boot=1") != NULL)
        return 1;
    return strstr(cmdline, "silent_boot.mode=nonsilent") != NULL;"""


def patch_app_dir(root: pathlib.Path) -> None:
    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if APP_DIR_NEW in text:
        print("htmlmain.c: app dir define already guarded")
        return
    if APP_DIR_OLD not in text:
        raise SystemExit("htmlmain.c: DEVUI_DEFAULT_DIR anchor missing")
    path.write_text(text.replace(APP_DIR_OLD, APP_DIR_NEW, 1), encoding="utf-8")
    print("htmlmain.c: DEVUI_DEFAULT_DIR made overridable")


def patch_panel_rotation(root: pathlib.Path) -> None:
    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if "DEVUI_PANEL_ROTATE_180" in text:
        print("htmlmain.c: panel rotation already overridable")
        return
    if ROT_OLD not in text:
        raise SystemExit("htmlmain.c: g_panel_rot anchor missing")
    path.write_text(text.replace(ROT_OLD, ROT_NEW, 1), encoding="utf-8")
    print("htmlmain.c: panel rotation made env-overridable")


def patch_boot_mode(root: pathlib.Path) -> None:
    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if "androidboot.force_normal_boot=1" in text:
        print("htmlmain.c: boot mode already patched")
        return
    if BOOT_OLD not in text:
        raise SystemExit("htmlmain.c: boot_is_nonsilent anchor missing")
    path.write_text(text.replace(BOOT_OLD, BOOT_NEW, 1), encoding="utf-8")
    print("htmlmain.c: U50 Pro normal-boot detection added")


def patch_statusbar_width(root: pathlib.Path) -> None:
    """The native status bar hard-codes the 320px U60 Pro width: it fills and
    positions the battery from x=320, so on a 240px panel the battery and the
    charge bolt are drawn off-screen. Track the real canvas width instead."""
    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if "g_canvas_w" in text:
        print("htmlmain.c: status bar width already dynamic")
        return

    # 1) a global for the canvas size, declared before its first use (the
    #    native status bar is defined earlier in the file than apply_panel_rotation)
    anchor = "static int  g_show_batpct = 1;"
    if anchor not in text:
        raise SystemExit("htmlmain.c: g_show_batpct anchor missing")
    text = text.replace(
        anchor,
        anchor + "\n"
        "/* Canvas width: the native status bar is laid out from the right edge,\n"
        " * so it must use the real width instead of the U60 Pro's 320. */\n"
        "static int  g_canvas_w = 320;",
        1,
    )

    # 2) set it once the display is initialised
    rot_new_marker = "    g_panel_rot = !dev_is_tf();"
    if rot_new_marker not in text:
        raise SystemExit("htmlmain.c: rotation anchor missing")
    text = text.replace(
        rot_new_marker,
        "    g_canvas_w = d->width;\n" + rot_new_marker,
        1,
    )

    # 3) status bar geometry follows the canvas width
    old_bar = """    if (html_view_wallpaper_rect(0, 0, 320, 26)) {                     /* over the wallpaper a glass capsule, or */
        html_view_glass_rect(2, 2, 316, 22, 11);
        g_sbar_fg = html_view_glass_ink(C_TXT);                         /* dark on a light pane */
    } else {
        html_view_fill_rect(0, 0, 320, 26, RGB3(C_BAR), 255);
        html_view_fill_rect(0, 25, 320, 1, RGB3(C_TXT), 14);          /* bar + hairline */
        g_sbar_fg = html_view_adapt_color(0, 0, 320, 26, C_TXT);
    }"""
    new_bar = """    if (html_view_wallpaper_rect(0, 0, g_canvas_w, 26)) {             /* over the wallpaper a glass capsule, or */
        html_view_glass_rect(2, 2, g_canvas_w - 4, 22, 11);
        g_sbar_fg = html_view_glass_ink(C_TXT);                         /* dark on a light pane */
    } else {
        html_view_fill_rect(0, 0, g_canvas_w, 26, RGB3(C_BAR), 255);
        html_view_fill_rect(0, 25, g_canvas_w, 1, RGB3(C_TXT), 14);     /* bar + hairline */
        g_sbar_fg = html_view_adapt_color(0, 0, g_canvas_w, 26, C_TXT);
    }"""
    if old_bar not in text:
        raise SystemExit("htmlmain.c: status bar anchor missing")
    text = text.replace(old_bar, new_bar, 1)

    old_batt = "    const float bw = 23.f, bh = 12.f, bx = 320.f - 9.f - bw, by = 7.f;"
    new_batt = "    const float bw = 23.f, bh = 12.f, bx = (float)g_canvas_w - 9.f - bw, by = 7.f;"
    if old_batt not in text:
        raise SystemExit("htmlmain.c: battery anchor missing")
    text = text.replace(old_batt, new_batt, 1)

    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: status bar width made dynamic")


def patch_auto_lock(root: pathlib.Path) -> None:
    """Make the idle auto-lock opt-in.

    Upstream locks the screen after LOCK_IDLE_MS (60 s) when auto-off is off.
    The U50 Pro panel has no reliable wake button, so that lock looks like the
    screen dying; a new `lock_idle=` config key (0 = disabled, the new default)
    turns the behaviour into an opt-in setting.
    """
    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if "g_lock_idle_ms" in text:
        print("htmlmain.c: auto-lock already configurable")
        return

    anchor = "static int  g_autooff_ms; /* auto screen-off timeout, 0 = never */"
    if anchor not in text:
        raise SystemExit("htmlmain.c: g_autooff_ms anchor missing")
    text = text.replace(
        anchor,
        anchor + "\nstatic int  g_lock_idle_ms; /* idle auto-lock timeout, 0 = never */",
        1,
    )

    conf_anchor = 'else if (sscanf(line, "autooff=%d", &v) == 1)    g_autooff_ms = v;'
    if conf_anchor not in text:
        raise SystemExit("htmlmain.c: load_conf anchor missing")
    text = text.replace(
        conf_anchor,
        conf_anchor
        + '\n        else if (sscanf(line, "lock_idle=%d", &v) == 1)  g_lock_idle_ms = v > 0 ? v : 0;',
        1,
    )

    save_old = "\\nautooff=%d\\nrefresh_ms=%d"
    save_new = "\\nautooff=%d\\nlock_idle=%d\\nrefresh_ms=%d"
    if save_old not in text:
        raise SystemExit("htmlmain.c: save_conf format anchor missing")
    text = text.replace(save_old, save_new, 1)
    text = text.replace(
        "g_text_adapt, g_autooff_ms, g_refresh_ms,",
        "g_text_adapt, g_autooff_ms, g_lock_idle_ms, g_refresh_ms,",
        1,
    )

    lock_anchor = """        /* never sleeping: still lock after a minute untouched */
        if (g_autooff_ms == 0 && !g_lock_state && backlight_is_on() &&
            now - last_act >= LOCK_IDLE_MS) {"""
    lock_new = """        /* never sleeping: still lock after the configured idle timeout.
         * lock_idle=0 (the default) disables the auto lock entirely. */
        if (g_autooff_ms == 0 && !g_lock_state && g_lock_idle_ms > 0 && backlight_is_on() &&
            now - last_act >= (uint32_t)g_lock_idle_ms) {"""
    if lock_anchor not in text:
        raise SystemExit("htmlmain.c: auto-lock block anchor missing")
    text = text.replace(lock_anchor, lock_new, 1)

    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: idle auto-lock made opt-in (lock_idle=0 default)")


def patch_readonly_backlight(root: pathlib.Path) -> None:
    """Never write the panel backlight from DevUI.

    On the U50 Pro the backlight is a vendor LED device owned by the qpic
    display stack; a second writer makes the TDDI panel reset and the device
    eventually reboots (the touch controller shares the panel chip). The
    launcher sets the brightness once instead, so DevUI only reads it.
    """
    path = root / "src" / "backlight.c"
    text = path.read_text(encoding="utf-8")
    if "DEVUI_ALLOW_BACKLIGHT_WRITES" in text:
        print("backlight.c: read-only backlight already patched")
        return
    old = """static void write_int(const char *path, int v)
{
    FILE *fp = fopen(path, "w");
    if (!fp) return;
    fprintf(fp, "%d", v);
    fclose(fp);
}"""
    new = """static void write_int(const char *path, int v)
{
    /* U50 Pro: the panel backlight belongs to the vendor display driver; a
     * second writer makes the TDDI panel reset and the device reboot. Only read
     * it unless DEVUI_ALLOW_BACKLIGHT_WRITES is a non-zero value. */
    {
        const char *allow = getenv("DEVUI_ALLOW_BACKLIGHT_WRITES");
        if (!allow || allow[0] == '0' || allow[0] == '\\0')
            return;
    }
    FILE *fp = fopen(path, "w");
    if (!fp) return;
    fprintf(fp, "%d", v);
    fclose(fp);
}"""
    if old not in text:
        raise SystemExit("backlight.c: write_int anchor missing")
    text = text.replace(old, new, 1)
    if "#include <stdlib.h>" not in text:
        text = text.replace("#include <stdio.h>", "#include <stdio.h>\n#include <stdlib.h>", 1)
    path.write_text(text, encoding="utf-8")
    print("backlight.c: backlight writes disabled by default (read-only)")


def patch_ignore_sigterm(root: pathlib.Path) -> None:
    """Let the launcher opt out of SIGTERM so the vendor watchdog cannot end DevUI.

    On the U50 Pro a ZTE supervisor ends the UI process with SIGTERM a few
    minutes after it takes over the panel (the open-source build has no rt_guard
    to negotiate with it). devui.stop() from datad still works because it
    escalates to SIGKILL after ~4 s, so ignoring SIGTERM is safe. Enabled with
    DEVUI_IGNORE_TERM=1 (set by the launcher).
    """
    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if "DEVUI_IGNORE_TERM" in text:
        print("htmlmain.c: SIGTERM guard already patched")
        return
    old = """    signal(SIGINT, on_sig);
    signal(SIGTERM, on_sig);"""
    new = """    /* A vendor watchdog SIGTERMs the UI process a few minutes after it takes
     * over the panel. With DEVUI_IGNORE_TERM set, only an explicit stop (which
     * escalates to SIGKILL) can bring the UI down. */
    if (getenv("DEVUI_IGNORE_TERM") && *getenv("DEVUI_IGNORE_TERM") != '0') {
        signal(SIGINT, SIG_IGN);
        signal(SIGTERM, SIG_IGN);
    } else {
        signal(SIGINT, on_sig);
        signal(SIGTERM, on_sig);
    }"""
    if old not in text:
        raise SystemExit("htmlmain.c: signal() anchor missing")
    text = text.replace(old, new, 1)
    if "#include <stdlib.h>" not in text:
        text = text.replace("#include <stdio.h>", "#include <stdio.h>\n#include <stdlib.h>", 1)
    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: DEVUI_IGNORE_TERM support added")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()
    patch_app_dir(root)
    patch_panel_rotation(root)
    patch_boot_mode(root)
    patch_statusbar_width(root)
    patch_auto_lock(root)
    patch_readonly_backlight(root)
    patch_ignore_sigterm(root)


if __name__ == "__main__":
    main()
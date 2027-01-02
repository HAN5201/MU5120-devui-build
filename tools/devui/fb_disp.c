/*
 * fb_disp.c - fbdev display backend for the ZTE U50 Pro (MU5120), with a
 * virtual canvas so the upstream 320px-wide UI fits the 240x320 panel.
 *
 * The U50 Pro panel is driven through /dev/fb0 (qpic): the DRM device exposes
 * no connector state and no modes, so drm_disp.c cannot program it. This
 * backend implements the same drm_disp_* interface on top of framebuffer
 * ioctls and adds one trick the 240x320 screen needs:
 *
 *   - the UI renders into a heap staging canvas that is 4/3 larger than the
 *     panel (240x320 panel -> 320x427 canvas), so the pages keep their native
 *     320px width layout and nothing overflows
 *   - drm_disp_dirty / drm_disp_present scale the affected rows down to the
 *     panel resolution with bilinear sampling and copy them into the mmap'd
 *     framebuffer (32bpp RGBA8888, 960-byte stride on this device)
 *   - `d->width/height` are the CANVAS size, so html_view lays pages out at
 *     320px and touch_input maps the 240x320 panel axes onto canvas
 *     coordinates automatically
 *
 * Safe offline validation: with DEVUI_FB_DRYRUN=1 (or when /dev/fb0 cannot be
 * opened) the panel is never touched; htmlmain's built-in hook
 * (`touch /tmp/u60-dumpfb` -> /tmp/fb.dump) then captures the canvas.
 *
 * SPDX-License-Identifier: MIT
 */

#include "drm_disp.h"

#include <errno.h>
#include <fcntl.h>
#include <linux/fb.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#ifndef DEVUI_FB_DEVICE
#define DEVUI_FB_DEVICE "/dev/fb0"
#endif

/* Fallbacks when /dev/fb0 is unavailable (dry run): the U50 Pro panel. */
#ifndef DEVUI_FB_DEFAULT_WIDTH
#define DEVUI_FB_DEFAULT_WIDTH 240
#endif
#ifndef DEVUI_FB_DEFAULT_HEIGHT
#define DEVUI_FB_DEFAULT_HEIGHT 320
#endif

/* Canvas enlargement over the panel (the UI is designed for 320px width). */
#ifndef DEVUI_CANVAS_NUM
#define DEVUI_CANVAS_NUM 4
#endif
#ifndef DEVUI_CANVAS_DEN
#define DEVUI_CANVAS_DEN 3
#endif

struct fb_state {
    int fd;
    uint8_t *map;
    size_t map_size;
    int panel_w;    /* visible panel width  */
    int panel_h;    /* visible panel height */
    int stride;     /* bytes per panel row */
    int bpp;        /* panel bits per pixel */
    int r_off, g_off, b_off;
    int a_off;   /* alpha bit offset (0 = none) */
    int dryrun;
};

static struct fb_state g_fb = { .fd = -1 };
static int g_force_full = 1;   /* the first frame must overwrite any stale vendor pixels */

static int xioctl(int fd, unsigned long req, void *arg)
{
    int r;
    do {
        r = ioctl(fd, (int)req, arg);
    } while (r < 0 && errno == EINTR);
    return r;
}

static int env_int(const char *name, int fallback)
{
    const char *value = getenv(name);
    if (!value || !*value)
        return fallback;
    int parsed = atoi(value);
    return parsed > 0 ? parsed : fallback;
}

static inline uint32_t expand(uint16_t p)
{
    unsigned r = (unsigned)((p >> 11) & 0x1Fu);
    unsigned g = (unsigned)((p >> 5) & 0x3Fu);
    unsigned b = (unsigned)(p & 0x1Fu);
    r = (r << 3) | (r >> 2);
    g = (g << 2) | (g >> 4);
    b = (b << 3) | (b >> 2);
    uint32_t out = (r << g_fb.r_off) | (g << g_fb.g_off) | (b << g_fb.b_off);
    /* The qpic display engine blends with the alpha channel: a zero alpha byte
     * makes the whole frame transparent (which reads back as our bytes but
     * shows as garbage on the panel). Keep every pixel fully opaque. */
    if (g_fb.a_off > 0)
        out |= (uint32_t)0xFFu << g_fb.a_off;
    return out;
}

/* Bilinear downscale of one canvas row pair into one panel row. */
static void scale_row(const uint16_t *src0, const uint16_t *src1, int src_w,
                      uint8_t *dst, int dst_w)
{
    const double step = (double)src_w / (double)dst_w;
    if (g_fb.bpp == 16) {
        uint16_t *out = (uint16_t *)dst;
        for (int x = 0; x < dst_w; x++) {
            double sx = (x + 0.5) * step - 0.5;
            int x0 = (int)sx;
            if (x0 < 0) x0 = 0;
            double fx = sx - (double)x0;
            int x1 = x0 + 1 < src_w ? x0 + 1 : src_w - 1;
            /* average vertically first, then blend horizontally in RGB565 */
            for (int c = 0; c < 1; c++) {
                (void)c;
            }
            uint16_t a = src0[x0], b = src0[x1];
            uint16_t cc = src1[x0], d = src1[x1];
            unsigned r = (unsigned)(((a >> 11) & 0x1F) + ((b >> 11) & 0x1F) +
                                    ((cc >> 11) & 0x1F) + ((d >> 11) & 0x1F));
            unsigned g = (unsigned)(((a >> 5) & 0x3F) + ((b >> 5) & 0x3F) +
                                    ((cc >> 5) & 0x3F) + ((d >> 5) & 0x3F));
            unsigned bl = (unsigned)((a & 0x1F) + (b & 0x1F) +
                                     (cc & 0x1F) + (d & 0x1F));
            out[x] = (uint16_t)(((r >> 2) << 11) | ((g >> 2) << 5) | (bl >> 2));
            (void)fx;
        }
        return;
    }
    uint32_t *out = (uint32_t *)dst;
    for (int x = 0; x < dst_w; x++) {
        double sx = (x + 0.5) * step - 0.5;
        int x0 = (int)sx;
        if (x0 < 0) x0 = 0;
        if (x0 >= src_w) x0 = src_w - 1;
        int x1 = x0 + 1 < src_w ? x0 + 1 : src_w - 1;
        double fx = sx - (double)x0;
        if (fx < 0) fx = 0;
        if (fx > 1) fx = 1;

        /* All taps are widened to double BEFORE subtracting: doing the
         * arithmetic on the 5/6-bit unsigned channel values wraps around and
         * paints saturated noise wherever the two taps differ. */
        const uint16_t a = src0[x0], b = src0[x1];
        const uint16_t c = src1[x0], d = src1[x1];
        const double ra = (double)((a >> 11) & 0x1F), rb = (double)((b >> 11) & 0x1F);
        const double rc = (double)((c >> 11) & 0x1F), rd = (double)((d >> 11) & 0x1F);
        const double ga = (double)((a >> 5) & 0x3F), gb = (double)((b >> 5) & 0x3F);
        const double gc = (double)((c >> 5) & 0x3F), gd = (double)((d >> 5) & 0x3F);
        const double ba = (double)(a & 0x1F), bb = (double)(b & 0x1F);
        const double bc = (double)(c & 0x1F), bd = (double)(d & 0x1F);

        const double top_r = ra + (rb - ra) * fx, bot_r = rc + (rd - rc) * fx;
        const double top_g = ga + (gb - ga) * fx, bot_g = gc + (gd - gc) * fx;
        const double top_b = ba + (bb - ba) * fx, bot_b = bc + (bd - bc) * fx;

        unsigned r5 = (unsigned)((top_r + bot_r) * 0.5 + 0.5);
        unsigned g6 = (unsigned)((top_g + bot_g) * 0.5 + 0.5);
        unsigned b5 = (unsigned)((top_b + bot_b) * 0.5 + 0.5);
        if (r5 > 0x1F) r5 = 0x1F;
        if (g6 > 0x3F) g6 = 0x3F;
        if (b5 > 0x1F) b5 = 0x1F;
        const uint16_t px = (uint16_t)((r5 << 11) | (g6 << 5) | b5);
        out[x] = expand(px);
    }}

static int panel_init(drm_disp_t *d)
{
    int fd = open(DEVUI_FB_DEVICE, O_RDWR | O_CLOEXEC);
    if (fd < 0) {
        fprintf(stderr, "fb: open %s failed: %s\n", DEVUI_FB_DEVICE, strerror(errno));
        return -1;
    }

    struct fb_var_screeninfo var;
    struct fb_fix_screeninfo fix;
    memset(&var, 0, sizeof var);
    memset(&fix, 0, sizeof fix);
    if (xioctl(fd, FBIOGET_VSCREENINFO, &var) < 0 ||
        xioctl(fd, FBIOGET_FSCREENINFO, &fix) < 0) {
        fprintf(stderr, "fb: ioctl failed: %s\n", strerror(errno));
        close(fd);
        return -1;
    }
    if (var.bits_per_pixel != 16 && var.bits_per_pixel != 32) {
        fprintf(stderr, "fb: unsupported bpp %u\n", var.bits_per_pixel);
        close(fd);
        return -1;
    }

    size_t map_size = (size_t)fix.line_length * var.yres_virtual;
    if (fix.smem_len && fix.smem_len < map_size)
        map_size = fix.smem_len;
    void *map = mmap(NULL, map_size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (map == MAP_FAILED) {
        fprintf(stderr, "fb: mmap failed: %s\n", strerror(errno));
        close(fd);
        return -1;
    }

    g_fb.fd = fd;
    g_fb.map = (uint8_t *)map;
    g_fb.map_size = map_size;
    /* The vendor Qt UI may have left pixels in the framebuffer (its #1a1d20
     * background etc.). Our page is mostly pure black, and the shadow compare
     * would skip identical black rows, so those stale pixels would stay on
     * screen forever. Wipe the mapped buffer now and force a full first push. */
    memset(g_fb.map, 0, g_fb.map_size);
    msync(g_fb.map, g_fb.map_size, MS_SYNC);
    g_fb.panel_w = (int)var.xres;
    g_fb.panel_h = (int)var.yres;
    g_fb.stride = (int)fix.line_length;
    g_fb.bpp = (int)var.bits_per_pixel;
    g_fb.r_off = (int)var.red.offset;
    g_fb.g_off = (int)var.green.offset;
    g_fb.b_off = (int)var.blue.offset;
    g_fb.a_off = var.transp.length == 8 ? (int)var.transp.offset : 0;
    g_fb.dryrun = 0;
    d->fd = fd;
    d->map_size = (uint64_t)map_size;

    fprintf(stderr, "fb: panel %dx%d bpp=%d stride=%d rgba=%d/%d/%d/%d\n",
            g_fb.panel_w, g_fb.panel_h, g_fb.bpp, g_fb.stride,
            g_fb.r_off, g_fb.g_off, g_fb.b_off, g_fb.a_off);
    return 0;
}

int drm_disp_init(drm_disp_t *d)
{
    memset(d, 0, sizeof *d);
    d->fd = -1;

    int dry = env_int("DEVUI_FB_DRYRUN", 0);
    if (!dry && panel_init(d) != 0)
        dry = 1;
    if (dry) {
        g_fb.dryrun = 1;
        g_fb.panel_w = env_int("DEVUI_FB_WIDTH", DEVUI_FB_DEFAULT_WIDTH);
        g_fb.panel_h = env_int("DEVUI_FB_HEIGHT", DEVUI_FB_DEFAULT_HEIGHT);
        g_fb.stride = g_fb.panel_w * 4;
        g_fb.bpp = 32;
        g_fb.r_off = 0;
        g_fb.g_off = 8;
        g_fb.b_off = 16;
        g_fb.a_off = 24;
        fprintf(stderr, "fb: dry run, simulated panel %dx%d\n",
                g_fb.panel_w, g_fb.panel_h);
    }

    /* Canvas: the upstream UI is written for 320px width. */
    int canvas_w = env_int("DEVUI_CANVAS_W",
                           g_fb.panel_w * DEVUI_CANVAS_NUM / DEVUI_CANVAS_DEN);
    int canvas_h = env_int("DEVUI_CANVAS_H",
                           g_fb.panel_h * DEVUI_CANVAS_NUM / DEVUI_CANVAS_DEN);
    if (canvas_w < g_fb.panel_w) canvas_w = g_fb.panel_w;
    if (canvas_h < g_fb.panel_h) canvas_h = g_fb.panel_h;

    d->width = canvas_w;
    d->height = canvas_h;
    d->pitch = canvas_w * (int)sizeof(uint16_t);
    d->pitch_px = canvas_w;

    size_t canvas = (size_t)d->pitch_px * (size_t)d->height;
    d->fb = calloc(canvas, sizeof(uint16_t));
    d->shadow = calloc(canvas, sizeof(uint16_t));
    if (!d->fb || !d->shadow) {
        fprintf(stderr, "fb: out of memory\n");
        drm_disp_close(d);
        return -1;
    }

    fprintf(stderr, "fb: canvas %dx%d -> panel %dx%d\n", d->width, d->height,
            g_fb.panel_w, g_fb.panel_h);
    return 0;
}

/* Map canvas rows [y1,y2] to panel rows and blit with the downscale. */
/* The qpic display engine only rescans the framebuffer after an explicit pan
 * request, and it ignores a pan when yoffset does not actually change.  The
 * qpic framebuffer has two identical 240x320 pages (240x640 total), so flip
 * yoffset between page 0 and page 1 on every commit.  Also poke the fb0/pan
 * sysfs node: on this driver that is the interface that reliably makes the
 * panel rescan, and both pages carry the same pixels so the flip is invisible. */
static void commit_panel(void)
{
    if (g_fb.dryrun || g_fb.fd < 0 || !g_fb.map)
        return;
    static int s_flip;
    int yoff = s_flip ? g_fb.panel_h : 0;
    s_flip = !s_flip;
    struct fb_var_screeninfo var;
    memset(&var, 0, sizeof var);
    if (xioctl(g_fb.fd, FBIOGET_VSCREENINFO, &var) < 0)
        return;
    var.xoffset = 0;
    var.yoffset = (uint32_t)yoff;
    var.activate = FB_ACTIVATE_NOW;
    (void)xioctl(g_fb.fd, FBIOPAN_DISPLAY, &var);
    int pfd = open("/sys/class/graphics/fb0/pan", O_WRONLY);
    if (pfd >= 0) {
        char b[24];
        int n = snprintf(b, sizeof b, "0,%d\n", yoff);
        if (n > 0) {
            ssize_t wr = write(pfd, b, (size_t)n);
            (void)wr;
        }
        close(pfd);
    }
}

static void blit_rows(drm_disp_t *d, int y1, int y2)
{
    if (g_fb.dryrun || !g_fb.map)
        return;

    int p1 = (int)((long)y1 * g_fb.panel_h / d->height);
    int p2 = (int)(((long)y2 + 1) * g_fb.panel_h / d->height);
    if (p1 < 0) p1 = 0;
    if (p2 > g_fb.panel_h) p2 = g_fb.panel_h;
    if (p2 <= p1)
        return;

    /* qpic runs a double-buffered 240x640 framebuffer (two 240x320 pages).
     * Keep BOTH pages identical: the panel can end up scanning the second
     * page (pan/offset state differs from what fb0/pan reports), and if only
     * page 0 is updated the screen stays frozen on a stale frame. */
    int pages = g_fb.map_size >= (size_t)g_fb.stride * g_fb.panel_h * 2 ? 2 : 1;

    for (int py = p1; py < p2; py++) {
        /* canvas rows feeding this panel row (2 rows averaged) */
        int sy = (int)((long)py * d->height / g_fb.panel_h);
        int sy2 = sy + 1 < d->height ? sy + 1 : sy;
        const uint16_t *src0 = d->fb + (size_t)sy * d->pitch_px;
        const uint16_t *src1 = d->fb + (size_t)sy2 * d->pitch_px;
        uint8_t *row = g_fb.map + (size_t)py * g_fb.stride;
        scale_row(src0, src1, d->width, row, g_fb.panel_w);
        if (pages == 2)
            memcpy(g_fb.map + (size_t)(g_fb.panel_h + py) * g_fb.stride,
                   row, (size_t)g_fb.stride);
    }
    msync(g_fb.map, g_fb.map_size, MS_ASYNC);

    /* The qpic driver only refreshes the panel for writes that go through its
     * write() path: mmap updates show up in /dev/fb0 but the display keeps the
     * old frame (measured: `cat > /dev/fb0` works, mmap + FBIOPAN_DISPLAY does
     * not). Push the same rows with pwrite() so the driver actually scans them
     * out, then keep the pan commit as a belt-and-braces refresh. */
    if (g_fb.fd >= 0) {
        size_t page_bytes = (size_t)g_fb.stride * g_fb.panel_h;
        for (int page = 0; page < pages; page++) {
            ssize_t n = pwrite(g_fb.fd, g_fb.map + (size_t)page * page_bytes,
                               page_bytes, (off_t)((size_t)page * page_bytes));
            if (n < 0)
                break;   /* driver without pwrite support: pan commit below */
        }
    }
    commit_panel();
}

void drm_disp_dirty(drm_disp_t *d, int x1, int y1, int x2, int y2)
{
    (void)x1;
    (void)x2;
    if (y1 < 0) y1 = 0;
    if (y2 >= d->height) y2 = d->height - 1;
    if (y2 < y1)
        return;
    blit_rows(d, y1, y2);
    if (d->shadow)
        memcpy(d->shadow + (size_t)y1 * d->pitch_px,
               d->fb + (size_t)y1 * d->pitch_px,
               (size_t)(y2 - y1 + 1) * d->pitch_px * sizeof(uint16_t));
}

  void drm_disp_present(drm_disp_t *d, int y1, int y2)
  {
      if (y1 < 0) y1 = 0;
      if (y2 >= d->height) y2 = d->height - 1;
      if (y2 < y1)
          return;
      if (g_force_full) {
          g_force_full = 0;
          drm_disp_dirty(d, 0, 0, d->width - 1, d->height - 1);
          return;
      }
      if (d->shadow) {
        const size_t row = (size_t)d->pitch_px * sizeof(uint16_t);
        while (y1 <= y2 &&
               !memcmp(d->fb + (size_t)y1 * d->pitch_px,
                       d->shadow + (size_t)y1 * d->pitch_px, row))
            y1++;
        while (y2 >= y1 &&
               !memcmp(d->fb + (size_t)y2 * d->pitch_px,
                       d->shadow + (size_t)y2 * d->pitch_px, row))
            y2--;
        if (y1 > y2)
            return;
    }
    drm_disp_dirty(d, 0, y1, d->width - 1, y2);
}

void drm_disp_close(drm_disp_t *d)
{
    if (g_fb.map && g_fb.map != MAP_FAILED)
        munmap(g_fb.map, g_fb.map_size);
    g_fb.map = NULL;
    g_fb.map_size = 0;
    if (g_fb.fd >= 0)
        close(g_fb.fd);
    g_fb.fd = -1;
    free(d->shadow);
    free(d->fb);
    d->shadow = NULL;
    d->fb = NULL;
    d->fd = -1;
}

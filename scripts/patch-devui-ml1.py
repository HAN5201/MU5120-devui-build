#!/usr/bin/env python3
"""LTE ML1 signaling fallback for DevUI on a public datad build (U50 Pro).

DevUI's signaling cards normally come from the private datad `/modem/*` API.
On the public (kano) datad that API does not exist, but the public datad ships
`diag-streamer` (154 DIAG codes on 127.0.0.1:9483). This patch adds a small
reader thread to DevUI that decodes the LTE ML1 packets straight from that
stream, filling the same signal_bundle fields the /modem API would:

  0xB173  LTE PDSCH TB statistics -> MCS / 调制 / RB / grants / BLER
  0xB16E  LTE PUSCH power control  -> PUSCH 发射功率
  0xB16F  LTE PUCCH power control  -> PUCCH 发射功率

Packet layouts are ported from the public zwrt-datad web decoder
(web/lte.js + web/signal.js) and were validated against an on-device capture.

Usage: patch-devui-ml1.py <devui-source-root>
"""

import argparse
import pathlib

CODE = r'''
/* ---- LTE ML1 fallback for public datad (ported from kano web/lte.js) ----
 * DevUI's signaling cards normally come from the private datad /modem/* API.
 * On a public datad build we decode the LTE ML1 DIAG packets ourselves from
 * the diag-streamer feed on 127.0.0.1:9483. */
struct ml1_lte {
    int valid;
    uint32_t at_ms;
    char mcs[24], mod[16], rb[24], grants[24], bler[24];
    char pusch[40], pucch[40];
};
static struct ml1_lte g_ml1;
static pthread_mutex_t g_ml1_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_t g_ml1_thr;
static int g_ml1_started;

static unsigned ml1_u16(const unsigned char *p)
{
    return (unsigned)p[0] | ((unsigned)p[1] << 8);
}
static unsigned long ml1_u32(const unsigned char *p)
{
    return (unsigned long)p[0] | ((unsigned long)p[1] << 8) |
           ((unsigned long)p[2] << 16) | ((unsigned long)p[3] << 24);
}

static void ml1_lte_pdsch(const unsigned char *b, size_t len)
{
    if (len < 44 || b[0] != 48) return;
    int count = b[1];
    if (count < 1 || count > 50 || len != (size_t)(4 + count * 40)) return;
    int n = 0, fail = 0, mcs_sum = 0, rb_sum = 0, modv = 0;
    for (int i = 0; i < count; i++) {
        const unsigned char *o = b + 4 + i * 40;
        unsigned t = ml1_u16(o);
        int layers = o[4];
        if ((t & 15) > 9 || (t >> 4) > 1023 || layers < 1 || layers > 2 ||
            o[2] < 1 || o[2] > 110)
            return;
        for (int j = 0; j < layers; j++) {
            const unsigned char *k = o + 12 + j * 12;
            int mcs = k[6], rb = k[7], m = k[8];
            if (mcs > 31 || rb < 1 || rb > 110) return;
            if (m != 2 && m != 4 && m != 6 && m != 8) return;
            if (m > modv) modv = m;
            mcs_sum += mcs; rb_sum += rb; n++;
            if (!(k[0] & 128)) fail++;
        }
    }
    if (n <= 0) return;
    pthread_mutex_lock(&g_ml1_mu);
    snprintf(g_ml1.mcs, sizeof g_ml1.mcs, "%d", mcs_sum / n);
    snprintf(g_ml1.rb, sizeof g_ml1.rb, "%d", rb_sum / n);
    snprintf(g_ml1.grants, sizeof g_ml1.grants, "%d TB", n);
    snprintf(g_ml1.bler, sizeof g_ml1.bler, "%.2f%%", 100.0 * fail / n);
    snprintf(g_ml1.mod, sizeof g_ml1.mod, "%s",
             modv == 2 ? "QPSK" : modv == 4 ? "16QAM" : modv == 6 ? "64QAM" : "256QAM");
    g_ml1.valid = 1;
    g_ml1.at_ms = millis();
    pthread_mutex_unlock(&g_ml1_mu);
    if (getenv("DEVUI_TAP_DEBUG"))
        fprintf(stderr, "ml1 pdsch mcs=%d rb=%d bler=%.1f%%\n",
                mcs_sum / n, rb_sum / n, 100.0 * fail / n);
}

static void ml1_lte_power(int code, const unsigned char *b, size_t len)
{
    int pusch = code == 0xB16E;
    if (!pusch && code != 0xB16F) return;
    if (len < 16 || b[0] != (pusch ? 48 : 49)) return;
    int count = b[3];
    if (count < 1 || count > 50 || len != (size_t)(4 + count * 12)) return;
    int last_dbm = 0;
    for (int i = 0; i < count; i++) {
        const unsigned char *o = b + 4 + i * 12;
        unsigned long w = ml1_u32(o);
        unsigned long last = ml1_u32(o + 8);
        int sfn = (int)((pusch ? w >> 3 : w) & 1023);
        int subframe = (int)((w >> (pusch ? 13 : 10)) & 15);
        int raw = pusch ? (int)((last >> 15) & 255) : (int)o[11];
        int dbm = raw >= 128 ? raw - 256 : raw;
        if (subframe > 9 || dbm < -50 || dbm > 33) return;
        last_dbm = dbm;
    }
    pthread_mutex_lock(&g_ml1_mu);
    if (pusch) snprintf(g_ml1.pusch, sizeof g_ml1.pusch, "%d dBm", last_dbm);
    else snprintf(g_ml1.pucch, sizeof g_ml1.pucch, "%d dBm", last_dbm);
    pthread_mutex_unlock(&g_ml1_mu);
}

/* ---- NR ML1 (5G) decoders, ported from kano web/ml1.js ---- */
struct ml1_nr {
    int valid;
    char mcs[24], mod[16], layers[16], dl_rb[24], dl_grants[24];
    char ul_rb[24], ul_grants[24], bler[24], mimo[32];
    char pusch[40], pucch[40];
};
static struct ml1_nr g_ml1nr;

static int ml1_nr_time(const unsigned char *b, size_t len, size_t o, int *sfn, int *slot)
{
    if (o + 4 > len) return 0;
    int numerology = b[o + 1] & 15;
    int sl = b[o];
    if (numerology > 1 || sl >= (10 << numerology)) return 0;
    *slot = sl;
    *sfn = (int)(ml1_u16(b + o + 2) & 1023);
    return 1;
}

static int ml1_mac(const unsigned char *b, size_t len, unsigned long version)
{
    if (len < 8 || ml1_u32(b) != version) return 0;
    return (b[4] == 0 && ml1_u16(b + 5) == 0) ||
           (b[4] == 0xcc && ml1_u16(b + 5) == 0xcccc);
}

/* 0xB887 NR PDSCH status -> MCS / modulation / DL RB / layers / RX chains */
static void ml1_nr_pdsch_status(const unsigned char *b, size_t len)
{
    static const unsigned short sizes[] = {36, 56, 64, 84, 92, 112, 120, 132, 140, 148, 176, 204};
    int oklen = 0;
    for (size_t i = 0; i < sizeof sizes / sizeof sizes[0]; i++)
        if (len == sizes[i]) oklen = 1;
    if (!oklen || !ml1_mac(b, len, 0x30003)) return;
    int count = b[7];
    if (count < 1 || count > 7) return;
    size_t o = 8;
    int seen = 0, mcs = 0, rb = 0, layers = 0, modc = 0, rx = 0;
    for (int i = 0; i < count; i++) {
        int sfn, slot;
        if (o + 8 > len || !ml1_nr_time(b, len, o, &sfn, &slot)) return;
        int n = b[o + 4];
        if (n < 1 || n > 2 || o + 8 + (size_t)n * 20 > len) return;
        for (int j = 0; j < n; j++) {
            size_t p = o + 8 + (size_t)j * 20;
            unsigned long cell = ml1_u32(b + p + 4);
            int pci = (int)(cell & 1023);
            unsigned long arfcn = cell >> 10;
            int rbv = (int)(ml1_u16(b + p + 12) & 511);
            if (pci > 1007 || arfcn > 3279165 || rbv < 1 || rbv > 275) return;
            mcs = (b[p + 11] >> 2) & 31;
            modc = b[p + 18] & 15;
            rb = rbv;
            layers = (int)(((ml1_u16(b + p + 14) >> 13) & 3) + 1);
            int rc = b[p + 18] >> 6;
            rx = rc == 1 ? 2 : rc == 3 ? 4 : 0;
            seen = 1;
        }
        o += 8 + (size_t)n * 20;
    }
    if (!seen) return;
    pthread_mutex_lock(&g_ml1_mu);
    snprintf(g_ml1nr.mcs, sizeof g_ml1nr.mcs, "%d", mcs);
    snprintf(g_ml1nr.mod, sizeof g_ml1nr.mod, "%s",
             modc == 1 ? "QPSK" : modc == 5 ? "16QAM" : modc == 9 ? "64QAM" : "-");
    snprintf(g_ml1nr.dl_rb, sizeof g_ml1nr.dl_rb, "%d", rb);
    snprintf(g_ml1nr.layers, sizeof g_ml1nr.layers, "%d", layers);
    if (rx) snprintf(g_ml1nr.mimo, sizeof g_ml1nr.mimo, "%dR", rx);
    g_ml1nr.valid = 1;
    pthread_mutex_unlock(&g_ml1_mu);
}

/* 0xB888 NR PDSCH cumulative statistics -> BLER + decoded TB count */
static void ml1_nr_pdsch_stats(const unsigned char *b, size_t len)
{
    int count;
    if (len == 92 && ml1_u32(b + 4) == 0x1000000 && b[11] == 0x10 &&
        ml1_u32(b + 12) == 1 && ml1_u32(b + 16) == 0)
        count = 1;
    else if (len == 380 && ml1_u32(b + 4) == 0x1cccccc && b[11] == 0x50 &&
             ml1_u32(b + 12) == 0xcccccccd && ml1_u32(b + 16) == 0xcccccccc)
        count = 5;
    else
        return;
    if (ml1_u32(b) != 0x30000 || (b[8] & 15) != 0 || len != (size_t)(20 + count * 72)) return;
    unsigned long long decoded = 0, fail = 0;
    for (int i = 0; i < count; i++) {
        size_t o = 20 + (size_t)i * 72;
        unsigned long d = ml1_u32(b + o + 8);
        unsigned long cp = ml1_u32(b + o + 12);
        unsigned long cf = ml1_u32(b + o + 16);
        if (cp + cf != d) return;
        decoded += d;
        fail += cf;
    }
    if (!decoded) return;
    pthread_mutex_lock(&g_ml1_mu);
    snprintf(g_ml1nr.bler, sizeof g_ml1nr.bler, "%.2f%%", 100.0 * (double)fail / (double)decoded);
    snprintf(g_ml1nr.dl_grants, sizeof g_ml1nr.dl_grants, "%llu TB", decoded);
    g_ml1nr.valid = 1;
    pthread_mutex_unlock(&g_ml1_mu);
}

/* 0xB883 NR UL schedule -> PUSCH RB / grant count */
static void ml1_nr_ul_sched(const unsigned char *b, size_t len)
{
    static const unsigned short sizes[] = {40, 52, 68, 96, 112, 128, 140, 156, 172,
                                           184, 188, 200, 216, 228, 232, 244, 260};
    int oklen = 0;
    for (size_t i = 0; i < sizeof sizes / sizeof sizes[0]; i++)
        if (len == sizes[i]) oklen = 1;
    if (!oklen || !ml1_mac(b, len, 0x3000f)) return;
    int n = b[7];
    if (n < 1 || n > 5) return;
    size_t o = 8;
    int rows = 0, rb = 0;
    for (int i = 0; i < n; i++) {
        if (o + 24 > len || (ml1_u32(b + o) >> 26) != 1) return;
        int sfn, slot;
        if (!ml1_nr_time(b, len, o, &sfn, &slot)) return;
        int kind = b[o + 5] & 15;
        int size = kind == 1 ? 36 : kind == 2 ? 20 : kind == 4 ? 20 : kind == 8 ? 8 : 0;
        if (!size || o + 24 + (size_t)size > len) return;
        if ((b[o + 4] & 15) != 0 || ml1_u32(b + o + 20) != 0x7c000) return;
        if (kind == 1) {
            unsigned long word = ml1_u32(b + o + 24);
            int rbStart = (int)(word >> 23);
            int rbv = b[o + 28];
            if (rbv < 1 || rbv > 255 || rbStart + rbv > 275) return;
            rb = rbv;
        }
        rows++;
        o += 24 + (size_t)size;
    }
    if (!rows) return;
    pthread_mutex_lock(&g_ml1_mu);
    if (rb) snprintf(g_ml1nr.ul_rb, sizeof g_ml1nr.ul_rb, "%d", rb);
    snprintf(g_ml1nr.ul_grants, sizeof g_ml1nr.ul_grants, "%d", rows);
    g_ml1nr.valid = 1;
    pthread_mutex_unlock(&g_ml1_mu);
}

/* 0xB884 NR power control -> requested PUSCH / PUCCH power */
static void ml1_nr_power(const unsigned char *b, size_t len)
{
    static const unsigned short sizes[] = {40, 72, 104, 136};
    int oklen = 0;
    for (size_t i = 0; i < sizeof sizes / sizeof sizes[0]; i++)
        if (len == sizes[i]) oklen = 1;
    if (!oklen || !ml1_mac(b, len, 0x30003)) return;
    int n = b[7];
    if (n < 1 || n > 4 || len != (size_t)(8 + n * 32)) return;
    int have_pusch = 0, have_pucch = 0;
    double pusch = 0, pucch = 0;
    for (int i = 0; i < n; i++) {
        size_t o = 8 + (size_t)i * 32;
        int sfn, slot;
        if (!ml1_nr_time(b, len, o, &sfn, &slot)) return;
        unsigned long w = ml1_u32(b + o);
        int ch = (int)((w >> 4) & 15);
        int req = (int)((w >> 8) & 4095);
        req = (req << 20) >> 20;
        int lim = (int)((ml1_u32(b + o + 4) >> 12) & 4095);
        lim = (lim << 20) >> 20;
        double reqdbm = req / 10.0, limdbm = lim / 10.0;
        if (w & 15) return;
        if (reqdbm < -100 || reqdbm > 100 || limdbm < -50 || limdbm > 35) return;
        if (ch == 4) { pusch = reqdbm; have_pusch = 1; }
        else if (ch == 5) { pucch = reqdbm; have_pucch = 1; }
    }
    pthread_mutex_lock(&g_ml1_mu);
    if (have_pusch) snprintf(g_ml1nr.pusch, sizeof g_ml1nr.pusch, "%.1f dBm", pusch);
    if (have_pucch) snprintf(g_ml1nr.pucch, sizeof g_ml1nr.pucch, "%.1f dBm", pucch);
    g_ml1nr.valid = 1;
    pthread_mutex_unlock(&g_ml1_mu);
}

static void *ml1_reader(void *arg)
{
    (void)arg;
    for (;;) {
        int fd = socket(AF_INET, SOCK_STREAM, 0);
        struct sockaddr_in sa;
        memset(&sa, 0, sizeof sa);
        sa.sin_family = AF_INET;
        sa.sin_port = htons(9483);
        sa.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        if (fd >= 0 && connect(fd, (struct sockaddr *)&sa, sizeof sa) == 0) {
            unsigned char hdr[8];
            unsigned char *pkt = NULL;
            size_t cap = 0;
            for (;;) {
                size_t got = 0;
                while (got < 8) {
                    ssize_t r = recv(fd, hdr + got, 8 - got, 0);
                    if (r <= 0) goto closed;
                    got += (size_t)r;
                }
                unsigned long len = ml1_u32(hdr);
                unsigned long code = ml1_u32(hdr + 4);
                if (len < 12 || len > 65535) break;
                if (len > cap) {
                    unsigned char *np = realloc(pkt, len);
                    if (!np) break;
                    pkt = np;
                    cap = len;
                }
                got = 0;
                while (got < len) {
                    ssize_t r = recv(fd, pkt + got, len - got, 0);
                    if (r <= 0) goto closed;
                    got += (size_t)r;
                }
                if (ml1_u16(pkt) != len || ml1_u16(pkt + 2) != code) continue;
                if (code == 0xB173) ml1_lte_pdsch(pkt + 12, (size_t)len - 12);
                else if (code == 0xB16E || code == 0xB16F)
                    ml1_lte_power((int)code, pkt + 12, (size_t)len - 12);
                else if (code == 0xB887) ml1_nr_pdsch_status(pkt + 12, (size_t)len - 12);
                else if (code == 0xB888) ml1_nr_pdsch_stats(pkt + 12, (size_t)len - 12);
                else if (code == 0xB883) ml1_nr_ul_sched(pkt + 12, (size_t)len - 12);
                else if (code == 0xB884) ml1_nr_power(pkt + 12, (size_t)len - 12);
            }
        closed:
            if (fd >= 0) close(fd);
            free(pkt);
        } else if (fd >= 0) {
            close(fd);
        }
        datad_control_async("signal.stream.start", NULL, NULL);
        sleep(2);
    }
    return NULL;
}

static int ml1_fallback_fill(struct signal_bundle *b)
{
    if (!g_ml1_started) {
        g_ml1_started = 1;
        if (pthread_create(&g_ml1_thr, NULL, ml1_reader, NULL) == 0) {
            pthread_detach(g_ml1_thr);
            datad_control_async("signal.stream.start", NULL, NULL);
        }
    }
    pthread_mutex_lock(&g_ml1_mu);
    int valid = g_ml1.valid || g_ml1nr.valid;
    if (g_ml1.valid) {
        snprintf(b->lte_mcs, sizeof b->lte_mcs, "%s", g_ml1.mcs);
        snprintf(b->lte_modulation, sizeof b->lte_modulation, "%s", g_ml1.mod);
        snprintf(b->lte_rb, sizeof b->lte_rb, "%s", g_ml1.rb);
        snprintf(b->lte_grants, sizeof b->lte_grants, "%s", g_ml1.grants);
        snprintf(b->lte_bler, sizeof b->lte_bler, "%s", g_ml1.bler);
        if (g_ml1.pusch[0]) snprintf(b->lte_pusch, sizeof b->lte_pusch, "%s", g_ml1.pusch);
        if (g_ml1.pucch[0]) snprintf(b->lte_pucch, sizeof b->lte_pucch, "%s", g_ml1.pucch);
        snprintf(b->cell_key, sizeof b->cell_key, "lte-ml1");
    }
    if (g_ml1nr.valid) {
        if (g_ml1nr.mcs[0]) snprintf(b->nr_mcs, sizeof b->nr_mcs, "%s", g_ml1nr.mcs);
        if (g_ml1nr.mod[0]) snprintf(b->nr_modulation, sizeof b->nr_modulation, "%s", g_ml1nr.mod);
        if (g_ml1nr.layers[0]) snprintf(b->nr_layers, sizeof b->nr_layers, "%s", g_ml1nr.layers);
        if (g_ml1nr.dl_rb[0]) snprintf(b->nr_dl_rb, sizeof b->nr_dl_rb, "%s", g_ml1nr.dl_rb);
        if (g_ml1nr.dl_grants[0]) snprintf(b->nr_dl_grants, sizeof b->nr_dl_grants, "%s", g_ml1nr.dl_grants);
        if (g_ml1nr.ul_rb[0]) snprintf(b->nr_ul_rb, sizeof b->nr_ul_rb, "%s", g_ml1nr.ul_rb);
        if (g_ml1nr.ul_grants[0]) snprintf(b->nr_ul_grants, sizeof b->nr_ul_grants, "%s", g_ml1nr.ul_grants);
        if (g_ml1nr.bler[0]) snprintf(b->nr_bler, sizeof b->nr_bler, "%s", g_ml1nr.bler);
        if (g_ml1nr.mimo[0]) snprintf(b->nr_mimo, sizeof b->nr_mimo, "%s", g_ml1nr.mimo);
        if (g_ml1nr.pusch[0]) snprintf(b->nr_pusch, sizeof b->nr_pusch, "%s", g_ml1nr.pusch);
        if (g_ml1nr.pucch[0]) snprintf(b->nr_pucch, sizeof b->nr_pucch, "%s", g_ml1nr.pucch);
        if (!g_ml1.valid) snprintf(b->cell_key, sizeof b->cell_key, "nr-ml1");
    }
    pthread_mutex_unlock(&g_ml1_mu);
    return valid;
}

'''

OLD = """    if (!modem_api_available()) {
        if (out) *out = cached;
        return 0;
    }"""

NEW = """    if (!modem_api_available()) {
        /* U50 Pro public datad: no /modem API, decode LTE ML1 from the
         * diag-streamer feed instead (ported from kano web/lte.js). */
        cached_valid = ml1_fallback_fill(&cached) ? 1 : 0;
        if (out) *out = cached;
        return cached_valid;
    }"""

ANCHOR = "static int fetch_signal_bundle(struct signal_bundle *out)"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()
    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if "ml1_fallback_fill" in text:
        print("htmlmain.c: LTE ML1 fallback already patched")
        return
    if ANCHOR not in text:
        raise SystemExit("htmlmain.c: fetch_signal_bundle anchor missing")
    text = text.replace(ANCHOR, CODE + ANCHOR, 1)
    if OLD not in text:
        raise SystemExit("htmlmain.c: modem_api fallback anchor missing")
    text = text.replace(OLD, NEW, 1)
    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: LTE ML1 fallback added (PDSCH/PUSCH/PUCCH via diag-streamer)")


if __name__ == "__main__":
    main()

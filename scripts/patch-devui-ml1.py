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
    int valid = g_ml1.valid;
    if (valid) {
        snprintf(b->lte_mcs, sizeof b->lte_mcs, "%s", g_ml1.mcs);
        snprintf(b->lte_modulation, sizeof b->lte_modulation, "%s", g_ml1.mod);
        snprintf(b->lte_rb, sizeof b->lte_rb, "%s", g_ml1.rb);
        snprintf(b->lte_grants, sizeof b->lte_grants, "%s", g_ml1.grants);
        snprintf(b->lte_bler, sizeof b->lte_bler, "%s", g_ml1.bler);
        if (g_ml1.pusch[0]) snprintf(b->lte_pusch, sizeof b->lte_pusch, "%s", g_ml1.pusch);
        if (g_ml1.pucch[0]) snprintf(b->lte_pucch, sizeof b->lte_pucch, "%s", g_ml1.pucch);
        snprintf(b->cell_key, sizeof b->cell_key, "lte-ml1");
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

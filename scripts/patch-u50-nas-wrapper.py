#!/usr/bin/env python3
"""U50 Pro LTE NAS OTA wrapper fix for the signaling QoS parser.

`rust/u50_nas_qos.h` only accepts LTE NAS OTA payloads that start with four
zero bytes ("01 00 00 00"). On a real U50 Pro (MU5120) the LTE NAS OTA wrapper
is `01 09 05 00`, and some packets carry an extra 6-byte record header before
the NAS PDU, e.g.:

    01 09 05 00 07 49 ...                     (EMM PDU at offset 4)
    01 09 05 00 27 ad 85 e0 35 07 07 49 ...   (EMM PDU at offset 10)

Because of that check every LTE NAS message was discarded, so
`u50_signaling.qos_domain` stayed "unknown" and `state.qos` could never use
the DIAG NAS path. This patch locates the NAS PDU by its protocol
discriminator (EMM = 7, ESM = 2) at offset 4 or 10 instead of assuming zero
padding, and also accepts the additional observed codes 0xB0EA/0xB0EB.

Usage: patch-u50-nas-wrapper.py <kano-source-root>
"""

import argparse
import pathlib

OLD = """static void nq_packet(unsigned code, const unsigned char *p, size_t n) {
    static const unsigned char nr_header[]={1,0,0,0,15,4,0};
    if (code==0xb800||code==0xb801||code==0xb80a||code==0xb80b) {
        if (n>sizeof(nr_header) && !memcmp(p,nr_header,sizeof(nr_header))) nq_nas(p+7,n-7);
    } else if (code==0xb0e2||code==0xb0e3||code==0xb0ec||code==0xb0ed) {
        if (n>=6 && p[0]==1 && !p[1] && !p[2] && !p[3]) nq_eps(p+4,n-4,0);
    }
}"""

NEW = """/* U50 Pro LTE NAS OTA wrapper is "01 09 05 00"; some records add a 6-byte
 * header before the NAS PDU. Find the PDU by its protocol discriminator
 * instead of assuming four zero bytes. */
static int nq_lte_off(const unsigned char *p, size_t n) {
    static const unsigned char offs[2] = {4, 10};
    for (int k = 0; k < 2; k++) {
        size_t o = offs[k];
        if (o + 3 > n) continue;
        unsigned b = p[o] & 15;
        if (b == 7 && p[o + 1] >= 0x40 && p[o + 1] <= 0x68) return (int)o; /* EMM */
        if (b == 2 && (p[o] >> 4) >= 5 && p[o + 2] >= 0xc0 && p[o + 2] <= 0xd5)
            return (int)o; /* ESM default/dedicated bearer */
    }
    return -1;
}
static void nq_packet(unsigned code, const unsigned char *p, size_t n) {
    static const unsigned char nr_header[]={1,0,0,0,15,4,0};
    if (code==0xb800||code==0xb801||code==0xb80a||code==0xb80b) {
        if (n>sizeof(nr_header) && !memcmp(p,nr_header,sizeof(nr_header))) nq_nas(p+7,n-7);
    } else if (code==0xb0e2||code==0xb0e3||code==0xb0ec||code==0xb0ed||
               code==0xb0ea||code==0xb0eb) {
        if (n>=6 && p[0]==1 && !p[1] && !p[2] && !p[3]) { nq_eps(p+4,n-4,0); return; }
        int off = nq_lte_off(p, n);
        if (off >= 0) nq_eps(p + off, n - (size_t)off, 0);
    }
}"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()
    path = root / "rust" / "u50_nas_qos.h"
    text = path.read_text(encoding="utf-8")
    if "nq_lte_off" in text:
        print("u50_nas_qos.h: LTE NAS wrapper already patched")
        return
    if OLD not in text:
        raise SystemExit("u50_nas_qos.h: nq_packet anchor missing")
    text = text.replace(OLD, NEW, 1)
    path.write_text(text, encoding="utf-8")
    print("u50_nas_qos.h: LTE NAS wrapper (01 09 05 00[, +6B]) accepted")


if __name__ == "__main__":
    main()

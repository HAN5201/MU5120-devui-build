#!/usr/bin/env python3
"""U50 Pro / MU5120: show the serving LTE cell when CA is deconfigured.

MU5120's zwrt-datad reports net.lteca="ca_deconfigured" whenever carrier
aggregation is off (single LTE carrier, e.g. B5 10 MHz). DevUI's LTE carrier
loop only parses lteca groups, so it finds zero carriers and the signal page
prints "无载波 · 0 MHz" even though the modem is registered and serving data.

Fix:
  * data.h / data.c: parse lte_bw, lte_pci and lte_channel from net.*
  * htmlmain.c: when the lteca loop yields no rows, synthesize the LTE PCell
    from the main net fields (band / lte_bw / lte_channel / lte_pci /
    lte_rsrp / lte_snr), mirroring the NR PCell path.

Usage: patch-devui-carriers.py <devui-source-root>
"""

import argparse
import pathlib

DATA_H_ANCHOR = """    char nr_bw[12];
    char nrca[256], lteca[256], ltecasig[256];
"""
DATA_H_REPLACEMENT = """    char nr_bw[12];
    char lte_bw[12];
    int  lte_pci;
    long lte_channel;
    char nrca[256], lteca[256], ltecasig[256];
"""

DATA_C_ANCHOR_STR = """        getstr(sec, "lte_snr", d->lte_snr, sizeof d->lte_snr);
        getstr(sec, "nr_bw", d->nr_bw, sizeof d->nr_bw);
"""
DATA_C_REPLACEMENT_STR = """        getstr(sec, "lte_snr", d->lte_snr, sizeof d->lte_snr);
        getstr(sec, "lte_bw", d->lte_bw, sizeof d->lte_bw);
        getstr(sec, "nr_bw", d->nr_bw, sizeof d->nr_bw);
"""

DATA_C_ANCHOR_INT = """        d->lte_rsrp = (int)json_get_int(sec, "lte_rsrp", 0);
        d->lte_rsrq = (int)json_get_int(sec, "lte_rsrq", 0);
        d->lte_rssi = (int)json_get_int(sec, "lte_rssi", 0);
"""
DATA_C_REPLACEMENT_INT = """        d->lte_rsrp = (int)json_get_int(sec, "lte_rsrp", 0);
        d->lte_rsrq = (int)json_get_int(sec, "lte_rsrq", 0);
        d->lte_rssi = (int)json_get_int(sec, "lte_rssi", 0);
        d->lte_pci  = (int)json_get_int(sec, "lte_pci", 0);
        d->lte_channel = json_get_int(sec, "lte_channel", 0);
"""

HTML_ANCHOR = """                lte_show_cc++;
                lte_show_bw += atoi(f_bw);
                if (!carrier_is_inactive(lr)) { lte_cc++; lte_bw += atoi(f_bw); }
            }
        }
    }
    (void)no; (void)lo; (void)pc; (void)ac;
"""
HTML_REPLACEMENT = """                lte_show_cc++;
                lte_show_bw += atoi(f_bw);
                if (!carrier_is_inactive(lr)) { lte_cc++; lte_bw += atoi(f_bw); }
            }
        }
        /* U50 / MU5120: net.lteca is "ca_deconfigured" when CA is off, so the
         * loop above produces no rows. Fall back to the serving LTE cell from
         * the main net fields (same idea as the NR PCell path). */
        if (lte_show_cc == 0 && d.band[0] && d.lte_bw[0]) {
            char fb_bw[12]; int fb_n = 0;
            for (const char *p = d.lte_bw; *p && fb_n < (int)sizeof fb_bw - 1 && *p >= '0' && *p <= '9'; p++)
                fb_bw[fb_n++] = *p;
            fb_bw[fb_n] = 0;
            if (atoi(fb_bw) > 0) {
                char fb_arfcn[16] = "-", fb_pci[12] = "-", fb_rsrp[12] = "-", fb_sinr[12] = "-";
                if (d.lte_channel > 0) snprintf(fb_arfcn, sizeof fb_arfcn, "%ld", d.lte_channel);
                if (d.lte_pci > 0) snprintf(fb_pci, sizeof fb_pci, "%d", d.lte_pci);
                if (d.lte_rsrp) snprintf(fb_rsrp, sizeof fb_rsrp, "%d", d.lte_rsrp);
                if (d.lte_snr[0]) snprintf(fb_sinr, sizeof fb_sinr, "%s", d.lte_snr);
                struct signal_carrier_metric *fb_metric =
                    signal_pick_carrier_metric(sig.lte_carriers, sig.lte_carrier_n,
                                               fb_pci, fb_arfcn, 1);
                lo = car_row(s_lterows, lo, sizeof s_lterows, d.band, fb_bw,
                             fb_arfcn, fb_pci, fb_rsrp, fb_sinr,
                             hsr_freq_hint(d.mcc, fb_arfcn), fb_metric);
                lte_show_cc = 1;
                lte_show_bw = atoi(fb_bw);
                if (!carrier_is_inactive(fb_rsrp)) { lte_cc = 1; lte_bw = atoi(fb_bw); }
            }
        }
    }
    (void)no; (void)lo; (void)pc; (void)ac;
"""

MARKER = "ca_deconfigured"


def patch_data_h(root: pathlib.Path) -> None:
    path = root / "include" / "data.h"
    text = path.read_text(encoding="utf-8")
    if "char lte_bw[12];" in text:
        print("data.h: lte_bw/lte_pci/lte_channel already present")
        return
    if DATA_H_ANCHOR not in text:
        raise SystemExit("data.h: nr_bw anchor missing")
    text = text.replace(DATA_H_ANCHOR, DATA_H_REPLACEMENT, 1)
    path.write_text(text, encoding="utf-8")
    print("data.h: added lte_bw, lte_pci, lte_channel")


def patch_data_c(root: pathlib.Path) -> None:
    path = root / "src" / "data.c"
    text = path.read_text(encoding="utf-8")
    if "lte_bw" in text and "lte_channel" in text:
        print("data.c: lte_bw/lte_pci/lte_channel already parsed")
        return
    if DATA_C_ANCHOR_STR not in text:
        raise SystemExit("data.c: lte_snr/nr_bw anchor missing")
    if DATA_C_ANCHOR_INT not in text:
        raise SystemExit("data.c: lte_rsrp anchor missing")
    text = text.replace(DATA_C_ANCHOR_STR, DATA_C_REPLACEMENT_STR, 1)
    text = text.replace(DATA_C_ANCHOR_INT, DATA_C_REPLACEMENT_INT, 1)
    path.write_text(text, encoding="utf-8")
    print("data.c: parse net.lte_bw / net.lte_pci / net.lte_channel")


def patch_htmlmain(root: pathlib.Path) -> None:
    path = root / "src" / "htmlmain.c"
    text = path.read_text(encoding="utf-8")
    if MARKER in text:
        print("htmlmain.c: LTE serving-cell fallback already present")
        return
    if HTML_ANCHOR not in text:
        raise SystemExit("htmlmain.c: LTE carrier loop anchor missing")
    text = text.replace(HTML_ANCHOR, HTML_REPLACEMENT, 1)
    path.write_text(text, encoding="utf-8")
    print("htmlmain.c: LTE serving-cell fallback when lteca is empty/deconfigured")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()

    patch_data_h(root)
    patch_data_c(root)
    patch_htmlmain(root)


if __name__ == "__main__":
    main()

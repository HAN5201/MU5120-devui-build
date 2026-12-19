#!/usr/bin/env python3
"""Persist the last NAS-derived QoS block on the U50 Pro.

The DIAG worker only learns AMBR when the modem logs a NAS ESM
`Activate default EPS bearer context request` (attach / PDN re-establishment).
After a reboot or worker restart no new ESM message is captured until the next
attach, so `state.qos` fell back to "unavailable" and the DevUI showed "-" for
the subscribed rate (QCI/AMBR).

This patch keeps the last available QoS block in
/cache/zwrt-datad/qos-cache.json and reuses it (same radio domain only) while
the live NAS path has no session yet.

Usage: patch-u50-qos-cache.py <kano-source-root>
"""

import argparse
import pathlib

U50_RS = "rust/src/u50.rs"
QOS_RS = "rust/src/u50_qos.rs"

OLD_U50 = '''    let qos = crate::u50_qos::state(&signaling, rat, || crate::qos::read_u50_for_plmn(mcc, mnc));
    fields.insert("qos".into(), qos);'''

NEW_U50 = '''    let mut qos =
        crate::u50_qos::state(&signaling, rat, || crate::qos::read_u50_for_plmn(mcc, mnc));
    if qos.get("available").and_then(Value::as_bool) == Some(true) {
        crate::u50_qos::cache_save(&qos);
    } else if let Some(cached) = crate::u50_qos::cache_load() {
        /* NAS ESM (which carries APN-AMBR) only appears at attach / bearer
         * re-establishment. Keep the last session of the same radio domain so
         * the subscribed rate stays visible after a reboot or worker restart. */
        let domain = cached.get("domain").and_then(Value::as_str);
        let same_domain = match rat.to_ascii_uppercase().as_str() {
            "SA" | "NR" | "NR5G" | "5G" => domain == Some("5gs"),
            "LTE" | "LTE_CA" | "LTE_A" => domain == Some("eps"),
            _ => true,
        };
        if same_domain {
            qos = cached;
        }
    }
    fields.insert("qos".into(), qos);'''

HELPERS = '''/// Last NAS-derived QoS block, kept so the subscribed AMBR survives a worker
/// restart or reboot in which no new ESM message has been captured yet.
const CACHE_FILE: &str = "/cache/zwrt-datad/qos-cache.json";

pub fn cache_save(value: &Value) {
    if let Ok(text) = serde_json::to_string(value) {
        let _ = std::fs::write(CACHE_FILE, text);
    }
}

pub fn cache_load() -> Option<Value> {
    let text = std::fs::read_to_string(CACHE_FILE).ok()?;
    let value: Value = serde_json::from_str(&text).ok()?;
    (value.get("available").and_then(Value::as_bool) == Some(true)).then_some(value)
}

'''


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()

    u50 = root / U50_RS
    text = u50.read_text(encoding="utf-8")
    if "u50_qos::cache_load" in text:
        print("u50.rs: qos cache already patched")
    else:
        if OLD_U50 not in text:
            raise SystemExit("u50.rs: qos assembly anchor missing")
        text = text.replace(OLD_U50, NEW_U50, 1)
        u50.write_text(text, encoding="utf-8")
        print("u50.rs: qos cache fallback wired in")

    qos = root / QOS_RS
    text = qos.read_text(encoding="utf-8")
    if "pub fn cache_load" in text:
        print("u50_qos.rs: qos cache already patched")
        return
    anchor = "#[cfg(test)]\nmod tests {"
    if anchor not in text:
        raise SystemExit("u50_qos.rs: tests anchor missing")
    text = text.replace(anchor, HELPERS + anchor, 1)
    qos.write_text(text, encoding="utf-8")
    print("u50_qos.rs: cache_save/cache_load added")


if __name__ == "__main__":
    main()

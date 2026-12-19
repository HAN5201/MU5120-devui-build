#!/usr/bin/env python3
"""U50 Pro WiFi compatibility for zwrt-devui on the U50 datad build.

zwrt-devui (originally written for the U60 datad) reads band state with
`wifi.state` and switches bands with `wifi.radio.set`. The U50 adapter has
neither: it exposes `wifi.status` (main_2g/main_5g disabled flags) and
`wifi.configure` (accepts section=main_2g|main_5g + enabled). Without these
compat actions the DevUI WiFi page shows every band as off (404) and its
switches fall back to raw `ifconfig` (not persisted).

This patch adds, inside `rust/src/u50_ctl.rs`:
  - read action  `wifi.state`      -> {radios:[{band:"2g",enabled:..},
                                             {band:"5g",enabled:..}],
                                      busy:false, module:{enabled:..}}
  - control action `wifi.radio.set` -> wifi.configure(section, enabled)

Usage: patch-u50-wifi-compat.py <kano-source-root>
"""

import argparse
import pathlib

CTL = "rust/src/u50_ctl.rs"

METHODS = '''    /// Compatibility for zwrt-devui: report the 2.4G / 5G radios in the
    /// shape the U60 datad's `wifi.state` returns (radios[].band / enabled,
    /// plus the module switch).
    async fn wifi_state_compat(&self) -> Result<Value, String> {
        let cfg = self.wifi_status().await?;
        let enabled = |section: &str| -> Option<bool> {
            cfg.get(section)
                .and_then(|value| value.get("disabled"))
                .and_then(Value::as_str)
                .map(|disabled| disabled != "1")
        };
        let module = self.field("wifi_onoff_state").await.as_deref() != Some("0");
        Ok(json!({
            "radios": [
                {"band": "2g", "enabled": enabled("main_2g")},
                {"band": "5g", "enabled": enabled("main_5g")}
            ],
            "busy": false,
            "module": {"enabled": module}
        }))
    }

    /// Compatibility for zwrt-devui band switches: the U50 OEM enables a band
    /// per access point (AccessPointSwitchStatus), which `wifi.configure`
    /// already wraps.
    async fn wifi_radio_set(&self, params: &Value) -> Outcome {
        let section = match text(params, "band") {
            Some("2g") => "main_2g",
            Some("5g") => "main_5g",
            _ => return Outcome::Invalid("band must be 2g or 5g".into()),
        };
        let enabled = match params.get("enabled") {
            Some(Value::Bool(v)) => *v,
            Some(Value::Number(v)) if v.as_i64() == Some(0) => false,
            Some(Value::Number(v)) if v.as_i64() == Some(1) => true,
            _ => return Outcome::Invalid("enabled must be boolean or 0/1".into()),
        };
        let request = json!({"section": section, "enabled": enabled});
        self.wifi_configure(&request).await
    }

'''


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()
    path = root / CTL
    text = path.read_text(encoding="utf-8")
    if "wifi_state_compat" in text:
        print("u50_ctl.rs: wifi compat already patched")
        return

    # 1) control list
    old = '    "wifi.status",\n    "wifi.dual_band_status",\n    "apn.list",'
    new = '    "wifi.status",\n    "wifi.dual_band_status",\n    "wifi.state",\n    "apn.list",'
    if old not in text:
        raise SystemExit("u50_ctl.rs: CONTROLS anchor missing")
    text = text.replace(old, new, 1)

    # 1b) read-only action list (server.rs routes READ_ACTIONS through read_model)
    old = '    "wifi.status",\n    "wifi.dual_band_status",\n    "device.options.status",'
    new = '    "wifi.status",\n    "wifi.dual_band_status",\n    "wifi.state",\n    "device.options.status",'
    if old not in text:
        raise SystemExit("u50_ctl.rs: READ_ACTIONS anchor missing")
    text = text.replace(old, new, 1)

    old = '    "wifi.set_module",\n    "wifi.set_dual_band",\n    "wifi.configure",\n'
    new = ('    "wifi.set_module",\n    "wifi.set_dual_band",\n    "wifi.configure",\n'
           '    "wifi.radio.set",\n')
    if old not in text:
        raise SystemExit("u50_ctl.rs: wifi.radio.set CONTROLS anchor missing")
    text = text.replace(old, new, 1)

    # 2) read action dispatch
    old = '            "wifi.status" => self.wifi_status().await,\n            "neighbor.status" => self.neighbor_status().await,'
    new = ('            "wifi.status" => self.wifi_status().await,\n'
           '            "wifi.state" => self.wifi_state_compat().await,\n'
           '            "neighbor.status" => self.neighbor_status().await,')
    if old not in text:
        raise SystemExit("u50_ctl.rs: wifi.status read anchor missing")
    text = text.replace(old, new, 1)

    # 3) control dispatch
    old = '            "wifi.configure" => self.wifi_configure(params).await,\n            "sleep.set" => self.sleep_set(params).await,'
    new = ('            "wifi.configure" => self.wifi_configure(params).await,\n'
           '            "wifi.radio.set" => self.wifi_radio_set(params).await,\n'
           '            "sleep.set" => self.sleep_set(params).await,')
    if old not in text:
        raise SystemExit("u50_ctl.rs: wifi.configure control anchor missing")
    text = text.replace(old, new, 1)

    # 4) methods (before the existing wifi.configure doc comment)
    old = "    /// Mainline `wifi.configure` on the OEM `setAccessPointInfo` goform."
    if old not in text:
        raise SystemExit("u50_ctl.rs: wifi_configure doc anchor missing")
    text = text.replace(old, METHODS + old, 1)

    path.write_text(text, encoding="utf-8")
    print("u50_ctl.rs: wifi.state + wifi.radio.set compat added")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Add 关机 / 重启 buttons to the zwrt-datad web console (DevUI page).

The console exposes `device.poweroff` and `device.reboot` over /control but the
UI never wired them up. This patch adds a small "电源" panel to the DevUI page;
both buttons confirm first and then send the action.

Usage: patch-kano-web-power.py <kano-source-root>
"""

import argparse
import pathlib

COMPONENT = """function PowerPanel({ api }) {
  const [busy, setBusy] = useState("");
  const run = async (action, label) => {
    if (!window.confirm(`确定要${label}吗？`)) return;
    setBusy(action);
    try {
      await api.control(action, {});
      notify(`${label}命令已发送`);
    } catch (err) {
      notify(`${label}失败: ${err && err.message ? err.message : err}`, true);
    } finally {
      setBusy("");
    }
  };
  return (
    <Panel title="电源" description="重启或关闭设备（与面板菜单等效）">
      <Group>
        <Button
          variant="light"
          color="orange"
          loading={busy === "device.reboot"}
          disabled={!!busy}
          onClick={() => run("device.reboot", "重启设备")}
        >
          重启设备
        </Button>
        <Button
          variant="light"
          color="red"
          loading={busy === "device.poweroff"}
          disabled={!!busy}
          onClick={() => run("device.poweroff", "关机")}
        >
          关机
        </Button>
      </Group>
    </Panel>
  );
}

"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("root")
    args = parser.parse_args()
    root = pathlib.Path(args.root).resolve()
    path = root / "web" / "src" / "devui-page.jsx"
    text = path.read_text(encoding="utf-8")
    if "PowerPanel" in text:
        print("devui-page.jsx: power panel already patched")
        return
    anchor = "export function DevuiPage() {"
    if anchor not in text:
        raise SystemExit("devui-page.jsx: DevuiPage anchor missing")
    text = text.replace(anchor, COMPONENT + anchor, 1)

    use_anchor = "        <NesRomManager api={api} installed={installed} />"
    if use_anchor not in text:
        raise SystemExit("devui-page.jsx: NesRomManager anchor missing")
    text = text.replace(use_anchor, "        <PowerPanel api={api} />\n" + use_anchor, 1)
    path.write_text(text, encoding="utf-8")
    print("devui-page.jsx: 电源 panel added (关机 / 重启)")


if __name__ == "__main__":
    main()

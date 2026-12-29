# mifi-sip-gateway (U50 Pro / MU5120 armv7 build)

CI build of the mifi-sip (e5-sip-gateway) OpenWrt package for ZTE U50 Pro (MU5120,
armv7, SDXLEMUR/QTI Linux) — with the **U50 SMS-only PoC patch** rebased onto the
latest upstream (kanoqwq/mifi-sip-openwrt `main` = `281ec369`, 2026-12-28).

- `u50-sms.patch` — U50 (ZWRT backend) patch vs upstream `281ec369`
  - `platform.Detect()`: DT `qcom,sdxlemur` → `Runtime{ZWRT:true, Model:"mu5120"}`
    → backend `zwrt`, default listen `192.168.0.1:5060`, realm `u50.local`
  - new `internal/zwrt`: reads `127.0.0.1:9460/state` (`sms.list`, tag 0/1 only)
    and sends via `/control` `sms.send_raw` (UTF-16BE hex, requires status==3)
  - `GOARCH=arm` added to linux/ALSA build tags so the static Go binary links for armv7
  - (`cmd/e5-sip-gateway/main.go` import + `internal/platform/platform.go` ZWRT field
    were re-applied by hand — upstream `281ec369` changed their context)
- `.github/workflows/mifi-sip-gateway.yml` — clones upstream `main`, applies the
  patch, builds with Go 1.27.5 `GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0`,
  uploads artifact **mifi-sip-gateway-armv7** (`e5-sip-gateway`, `SHA256SUMS`,
  `src-commit.txt`).

## Build

GitHub → Actions → **mifi-sip-gateway** → Run workflow (or push to `main` with
changes in `mifi-sip/` or the workflow).

Local (for reference):

```powershell
$env:GOOS='linux'; $env:GOARCH='arm'; $env:GOARM='7'; $env:CGO_ENABLED='0'
$env:GOFLAGS='-mod=vendor'
go build -trimpath -o out/e5-sip-gateway ./cmd/e5-sip-gateway
```

## Deploy (U50 Pro, OpenWrt chroot)

The gateway runs inside `/cache/openwrt/rootfs` (chroot), started by
`mu5120-init.sh` → `/etc/init.d/e5-sip-gateway start`; ubus service `e5-sip`
(socket `/var/run/ubus/ubus.sock`), status: `ubus call e5-sip status`.

```text
adb push e5-sip-gateway /cache/openwrt/rootfs/usr/sbin/e5-sip-gateway.new
adb shell 'chroot /cache/openwrt/rootfs sh -c "chmod 755 /usr/sbin/e5-sip-gateway.new && cp -p /usr/sbin/e5-sip-gateway /usr/sbin/e5-sip-gateway.old && mv /usr/sbin/e5-sip-gateway.new /usr/sbin/e5-sip-gateway && /etc/init.d/e5-sip-gateway restart"'
```

The LuCI views (`openwrt/root/www/luci-static/resources/view/e5-sip/`,
`acl.d/e5-sip.json`, `po/`) were also updated upstream for the Yak push
settings — copy the new files into the chroot to get the new UI.

## What is new in upstream 281ec369 (2026-12-28)

- YakPhone call push: LuCI "Yak 推送" settings, shared binding entry
  (客户端 → 扫码绑定 → YakPhone), native YakPhone account QR codes,
  self-hosted Yak push (`yakphone-server`) + hosted fallback (`push.yakteam.com`).
- E5: redial, incoming re-registration, optional earpiece mute.
- Yak/Linphone binding dialog layout fixes.

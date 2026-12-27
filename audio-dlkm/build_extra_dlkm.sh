#!/usr/bin/env bash
# MU5120 (SDXLEMUR / 5.4.226) 额外音频相关内核模块构建：
#   snd-rawmidi.ko / snd-usbmidi-lib.ko / snd-usb-audio.ko
#
# 背景：设备内核 CONFIG_SND=y、CONFIG_SND_USB=y，但 CONFIG_SND_USB_AUDIO 未开，
# 所以插 USB 声卡不会出声。本脚本用同一份开源包内核源码 + 设备 /proc/config.gz，
# 打开 CONFIG_SND_USB_AUDIO=m 后编出这三个模块（同样带 struct module ABI 修复）。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT_DIR="$SCRIPT_DIR/out-extra"
SRC_ROOT=""
CROSS="arm-linux-gnueabihf-"
USE_CLANG=0
JOBS="$(nproc 2>/dev/null || echo 4)"

usage() {
  cat <<USAGE
用法: $0 [选项]
  --src <内核树目录>    已解压的 msm-5.4 内核树（含 sound/usb、techpack/audio）
  --out <目录>          输出目录（默认 ./out-extra）
  --cross <前缀>        交叉工具链前缀（默认 arm-linux-gnueabihf-）
  --clang               用 clang 交叉编译
  --jobs <N>            并行编译数（默认 nproc）
  -h, --help
USAGE
}

while [ $# -gt 0 ]; do
  case "$1" in
    --src) SRC_ROOT="${2:-}"; shift 2 ;;
    --out) OUT_DIR="${2:-}"; shift 2 ;;
    --cross) CROSS="${2:-}"; shift 2 ;;
    --clang) USE_CLANG=1; shift ;;
    --jobs) JOBS="${2:-}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数: $1" >&2; usage; exit 2 ;;
  esac
done

die() { echo "错误: $*" >&2; exit 1; }

KDIR=""
if [ -n "$SRC_ROOT" ]; then
  if [ -f "$SRC_ROOT/Makefile" ] && [ -d "$SRC_ROOT/sound/usb" ]; then
    KDIR="$(cd "$SRC_ROOT" && pwd)"
  elif [ -d "$SRC_ROOT/src/kernel/msm-5.4" ]; then
    KDIR="$(cd "$SRC_ROOT/src/kernel/msm-5.4" && pwd)"
  else
    die "--src 目录里找不到内核树（需要 sound/usb 或 src/kernel/msm-5.4）"
  fi
elif [ -d "$SCRIPT_DIR/work/SDX65_OpenSource/src/kernel/msm-5.4" ]; then
  KDIR="$(cd "$SCRIPT_DIR/work/SDX65_OpenSource/src/kernel/msm-5.4" && pwd)"
else
  die "请用 --src 指定已解压内核树（例如 audio-dlkm/work/SDX65_OpenSource/src/kernel/msm-5.4）"
fi
[ -f "$KDIR/Makefile" ] || die "内核 Makefile 不存在: $KDIR/Makefile"
[ -d "$KDIR/sound/usb" ] || die "找不到 sound/usb: $KDIR/sound/usb"
echo "[1/6] 内核树: $KDIR"

# ---------- 2. 对齐版本号 5.4.226 与设备配置 ----------
echo "[2/6] 设置内核版本 5.4.226 并写入设备配置（打开 SND_USB_AUDIO=m）..."
[ -f "$KDIR/Makefile.orig" ] || cp "$KDIR/Makefile" "$KDIR/Makefile.orig"
sed -i -E 's/^SUBLEVEL[[:space:]]*=.*/SUBLEVEL = 226/' "$KDIR/Makefile"
grep -q '^SUBLEVEL = 226' "$KDIR/Makefile" || die "改 SUBLEVEL 失败"
cp "$SCRIPT_DIR/device_config.txt" "$KDIR/.config"
CFG="$KDIR/scripts/config"
if [ -x "$CFG" ]; then
  "$CFG" --file "$KDIR/.config" --disable LOCALVERSION_AUTO --set-str LOCALVERSION ""
  "$CFG" --file "$KDIR/.config" --disable MODULE_SIG_ALL --disable MODULE_SIG --disable MODULE_SIG_FORCE
  "$CFG" --file "$KDIR/.config" --disable SYSTEM_TRUSTED_KEYS --disable SYSTEM_REVOCATION_KEYS
  "$CFG" --file "$KDIR/.config" --set-val SND_USB y --module SND_USB_AUDIO --module SND_RAWMIDI
fi
: > "$KDIR/.scmversion"

MAKEVARS=(ARCH=arm CROSS_COMPILE="$CROSS")
if [ "$USE_CLANG" = "1" ]; then
  MAKEVARS+=(CC=clang CLANG_TRIPLE="$CROSS" LD="${CROSS}ld")
else
  MAKEVARS+=(CC="${CROSS}gcc")
fi
MAKEVARS+=(KCFLAGS="${KCFLAGS:--march=armv7-a -Wno-error}")

echo "[3/6] olddefconfig + modules_prepare..."
make -C "$KDIR" "${MAKEVARS[@]}" olddefconfig
grep -q '^CONFIG_SND_USB_AUDIO=m' "$KDIR/.config" || die "CONFIG_SND_USB_AUDIO 未生效"
grep -q '^CONFIG_SND_RAWMIDI=m' "$KDIR/.config" || die "CONFIG_SND_RAWMIDI 未生效"
make -C "$KDIR" "${MAKEVARS[@]}" -j"$JOBS" modules_prepare

RELEASE="$(cat "$KDIR/include/config/kernel.release" 2>/dev/null || true)"
echo "    kernel.release = $RELEASE"
case "$RELEASE" in
  5.4.226) ;;
  *) die "kernel.release 是 '$RELEASE'，不是 5.4.226" ;;
esac

# ---------- 4. struct module ABI pad（与 build_audio_dlkm.sh 相同） ----------
echo "[4/6] 检查 struct module ABI pad..."
MODH="$KDIR/include/linux/module.h"
if ! grep -q '__mu5120_abi_pad' "$MODH"; then
  python3 - "$MODH" <<'PY'
import sys
p = sys.argv[1]
s = open(p).read()
old = "\tstruct module_layout init_layout;\n"
new = old + "\n\t/* MU5120: pad to match vendor 5.4.226 struct module ABI (exit@0x200) */\n\tu32 __mu5120_abi_pad[2];\n"
assert s.count(old) == 1, "module.h pattern count=%d" % s.count(old)
open(p, 'w').write(s.replace(old, new))
PY
  grep -q '__mu5120_abi_pad' "$MODH" || die "修改 module.h 失败"
fi

# ---------- 5. 编译 snd-rawmidi / snd-usbmidi-lib / snd-usb-audio ----------
echo "[5/6] 编译 sound/core (snd-rawmidi) 与 sound/usb (snd-usb-audio)..."
make -C "$KDIR" "${MAKEVARS[@]}" -j"$JOBS" M="$KDIR/sound/core" modules
make -C "$KDIR" "${MAKEVARS[@]}" -j"$JOBS" M="$KDIR/sound/usb" modules

# ---------- 6. 收集产物 ----------
echo "[6/6] 收集 .ko ..."
KO_OUT="$OUT_DIR/ko"
rm -rf "$KO_OUT"; mkdir -p "$KO_OUT"
for f in "$KDIR/sound/core/snd-rawmidi.ko" "$KDIR/sound/usb/snd-usbmidi-lib.ko" "$KDIR/sound/usb/snd-usb-audio.ko"; do
  [ -f "$f" ] || die "缺少模块: $f"
  cp -f "$f" "$KO_OUT/"
done
cat > "$KO_OUT/modules.list" <<'EOF'
snd-rawmidi
snd-usbmidi-lib
snd-usb-audio
EOF
cat > "$KO_OUT/load_usb_audio_dlkm.sh" <<'EOF'
#!/system/bin/sh
# 在 MU5120 设备上加载 USB 音频模块（顺序：rawmidi -> usbmidi-lib -> usb-audio）
MODDIR="${1:-/cache/usb-audio-dlkm}"
if [ "$(id -u)" != "0" ]; then echo "需要 root"; exit 1; fi
for m in snd-rawmidi snd-usbmidi-lib snd-usb-audio; do
  if insmod "$MODDIR/$m.ko" 2>/dev/null; then echo "  ok   $m"; else echo "  FAIL $m"; dmesg | tail -10; exit 1; fi
done
echo "已加载；插入 USB 声卡后查看 /proc/asound/cards"
EOF
cp -f "$KO_OUT/load_usb_audio_dlkm.sh" "$OUT_DIR/load_usb_audio_dlkm.sh"
tar -czf "$OUT_DIR/mu5120-usb-audio-dlkm.tar.gz" -C "$KO_OUT" .

echo "完成。产物: $OUT_DIR/mu5120-usb-audio-dlkm.tar.gz"
if command -v modinfo >/dev/null 2>&1; then
  modinfo -F vermagic "$KO_OUT/snd-usb-audio.ko" || true
fi

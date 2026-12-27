#!/usr/bin/env bash
# MU5120 (SDXLEMUR / 5.4.226) audio dlkm builder.
# 在 Linux x86_64 上运行；用开源包内核源码 + 设备实际 /proc/config.gz 配置，
# 编译 techpack/audio 的 21 个 .ko，输出到 out/mu5120-audio-dlkm.tar.gz。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT_DIR="$SCRIPT_DIR/out"
TGZ=""
SRC_ROOT=""
CROSS="arm-linux-gnueabihf-"
USE_CLANG=0
DIAG=0
JOBS="$(nproc 2>/dev/null || echo 4)"
KVER="226"

usage() {
  cat <<USAGE
用法: $0 [选项]
  --tgz <ZTE_MU5120_OpenSource_code.tgz>  从开源包解压内核树（约 2GB 磁盘）
  --src <SDX65_OpenSource 目录>           使用已解压的源码（含 src/kernel/msm-5.4）
  --out <目录>                            输出目录（默认 ./out）
  --cross <前缀>                          交叉工具链前缀（默认 arm-linux-gnueabihf-）
  --clang                                 用 clang 交叉编译（默认用 \${CROSS}gcc）
  --diag                                  诊断构建：wcd_core 探测时（供电+复位到位）扫描 i2c 总线
  --jobs <N>                              并行编译数（默认 nproc）
  -h, --help
USAGE
}

while [ $# -gt 0 ]; do
  case "$1" in
    --tgz) TGZ="${2:-}"; shift 2 ;;
    --src) SRC_ROOT="${2:-}"; shift 2 ;;
    --out) OUT_DIR="${2:-}"; shift 2 ;;
    --cross) CROSS="${2:-}"; shift 2 ;;
    --clang) USE_CLANG=1; shift ;;
    --diag) DIAG=1; shift ;;
    --jobs) JOBS="${2:-}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数: $1" >&2; usage; exit 2 ;;
  esac
done

die() { echo "错误: $*" >&2; exit 1; }

# ---------- 1. 定位内核源码树 ----------
KDIR=""
if [ -n "$SRC_ROOT" ]; then
  if [ -f "$SRC_ROOT/Makefile" ] && [ -d "$SRC_ROOT/techpack/audio" ]; then
    KDIR="$(cd "$SRC_ROOT" && pwd)"
  elif [ -d "$SRC_ROOT/src/kernel/msm-5.4" ]; then
    KDIR="$(cd "$SRC_ROOT/src/kernel/msm-5.4" && pwd)"
  elif [ -d "$SRC_ROOT/SDX65_OpenSource/src/kernel/msm-5.4" ]; then
    KDIR="$(cd "$SRC_ROOT/SDX65_OpenSource/src/kernel/msm-5.4" && pwd)"
  else
    die "--src 目录里找不到内核树（需要 src/kernel/msm-5.4 或直接是内核树根）"
  fi
else
  if [ -z "$TGZ" ]; then
    for c in "$SCRIPT_DIR/ZTE_MU5120_OpenSource_code.tgz" "$SCRIPT_DIR/../.tools/zte/ZTE_MU5120_OpenSource_code.tgz"; do
      [ -f "$c" ] && TGZ="$c" && break
    done
  fi
  [ -n "$TGZ" ] || die "请用 --tgz 指定源码包，或用 --src 指定已解压目录"
  [ -f "$TGZ" ] || die "源码包不存在: $TGZ"
  echo "[1/7] 解压内核树（只解压 src/kernel/msm-5.4，约 2GB，需要几分钟）..."
  mkdir -p "$SCRIPT_DIR/work"
  tar -xzf "$TGZ" -C "$SCRIPT_DIR/work" --wildcards \
    --exclude='*/.git' --exclude='*/.git/*' \
    'SDX65_OpenSource/src/kernel/msm-5.4/*' || die "解压失败（检查磁盘空间是否 >5GB）"
  KDIR="$SCRIPT_DIR/work/SDX65_OpenSource/src/kernel/msm-5.4"
fi
[ -f "$KDIR/Makefile" ] || die "内核 Makefile 不存在: $KDIR/Makefile"
[ -f "$KDIR/techpack/audio/Makefile.am" ] || die "techpack/audio/Makefile.am 不存在"
echo "[1/7] 内核树: $KDIR"

# ---------- 2. 对齐版本号 5.4.226 与设备配置 ----------
echo "[2/7] 设置内核版本 5.4.226 并写入设备配置..."
[ -f "$KDIR/Makefile.orig" ] || cp "$KDIR/Makefile" "$KDIR/Makefile.orig"
sed -i -E 's/^SUBLEVEL[[:space:]]*=.*/SUBLEVEL = 226/' "$KDIR/Makefile"
grep -q '^SUBLEVEL = 226' "$KDIR/Makefile" || die "改 SUBLEVEL 失败"
cp "$SCRIPT_DIR/device_config.txt" "$KDIR/.config"
CFG="$KDIR/scripts/config"
if [ -x "$CFG" ]; then
  "$CFG" --file "$KDIR/.config" --disable LOCALVERSION_AUTO --set-str LOCALVERSION ""
  "$CFG" --file "$KDIR/.config" --disable MODULE_SIG_ALL --disable MODULE_SIG --disable MODULE_SIG_FORCE
  "$CFG" --file "$KDIR/.config" --disable SYSTEM_TRUSTED_KEYS --disable SYSTEM_REVOCATION_KEYS
fi
: > "$KDIR/.scmversion"   # 防止 setlocalversion 拼 git 后缀
# 保留与设备一致的 non-SMP / PREEMPT 等；仅做一次 olddefconfig 补齐新符号
MAKEVARS=(ARCH=arm CROSS_COMPILE="$CROSS")
if [ "$USE_CLANG" = "1" ]; then
  MAKEVARS+=(CC=clang CLANG_TRIPLE="$CROSS" LD="${CROSS}ld")
else
  MAKEVARS+=(CC="${CROSS}gcc")
fi
# 设备 config 同时有 CONFIG_CPU_32v6K 与 CONFIG_CPU_32v7；强制 ARMv7 指令集，
# 否则部分模块（wcd934x）的 cpsid i 内联汇编在 armv6k 下汇编失败。
MAKEVARS+=(KCFLAGS="${KCFLAGS:--march=armv7-a -Wno-error}")

# ---------- 3. 配置 + modules_prepare ----------
echo "[3/7] olddefconfig + modules_prepare..."
make -C "$KDIR" "${MAKEVARS[@]}" olddefconfig
make -C "$KDIR" "${MAKEVARS[@]}" -j"$JOBS" modules_prepare

RELEASE="$(cat "$KDIR/include/config/kernel.release" 2>/dev/null || true)"
echo "    kernel.release = $RELEASE"
case "$RELEASE" in
  5.4.226) ;;
  *) die "kernel.release 是 '$RELEASE'，不是 5.4.226；检查 Makefile SUBLEVEL / LOCALVERSION / .scmversion" ;;
esac

# ---------- 3b. 诊断：struct module 布局相关配置与设备配置是否一致 ----------
# 设备内核 5.4.226 与本源码 5.4.147 的 struct module 必须布局一致，否则
# 加载模块时 load_module 会因字段错位崩溃。这里打印所有与 struct module
# 布局相关的配置项差异，便于排查。
echo "[3b/7] 检查 struct module 布局相关配置..."
mkdir -p "$OUT_DIR"
cp -f "$KDIR/.config" "$OUT_DIR/config.final"
CFG_DIFF=0
for sym in MODULES_TREE_LOOKUP ARM_UNWIND TRACEPOINTS TREE_SRCU BPF_EVENTS JUMP_LABEL TRACING EVENT_TRACING FTRACE_MCOUNT_RECORD LIVEPATCH CONSTRUCTORS FUNCTION_ERROR_INJECTION MODULE_UNLOAD KALLSYMS KALLSYMS_ALL GENERIC_BUG SMP MODVERSIONS MODULE_SIG CFI_CLANG SYSFS UNUSED_SYMBOLS; do
  a="$(grep -E "^(# )?CONFIG_${sym}(=| )" "$SCRIPT_DIR/device_config.txt" | head -1 || true)"
  b="$(grep -E "^(# )?CONFIG_${sym}(=| )" "$KDIR/.config" | head -1 || true)"
  if [ "$a" != "$b" ]; then
    echo "    CONFIG DIFF $sym: device=[$a] build=[$b]"
    CFG_DIFF=1
  fi
done
[ "$CFG_DIFF" = "0" ] && echo "    与设备配置一致"
echo "    final .config 已保存到 $OUT_DIR/config.final"

# ---------- 4. 准备 techpack/audio 构建 ----------
echo "[4/7] 准备 techpack/audio（Makefile + 头文件软链）..."
AUDIO="$KDIR/techpack/audio"

# 设备内核 5.4.226 的 struct module 在 init 与 exit 之间比开源包 5.4.147 多 8 字节：
# 设备自带模块（ioss.ko / aqc-ioss.ko）的 .gnu.linkonce.this_module 重定位为
# init@0xf4、exit@0x200、section 大小 0x240；而 5.4.147 头文件编出 exit@0x1f8。
# 不修正时 load_module 会按错位字段读 struct module 直接 oops（panic_on_oops 下重启）。
# 在 init_layout 之后插入 8 字节填充（不能插在 init 后面——那里正好是 core_layout
# 的 cacheline 对齐空洞，会被吸收掉），使 this_module 的 exit 偏移与设备内核一致。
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

# 可选诊断补丁（--diag）：在 wcd9xxx_i2c_probe 完成供电使能 + reset 拉高之后，
# 延时 100ms 扫描 i2c 0~5 号总线全部地址（只读探测），确认 codec 是否挂在别的
# 地址/总线上，或复位后需要更长稳定时间。日志带 "MU5120-DIAG" 前缀。
if [ "$DIAG" = "1" ]; then
  echo "[4/7] 打诊断补丁：wcd9xxx-core.c 探测时扫描 i2c 总线..."
  python3 - "$AUDIO/asoc/codecs/wcd9xxx-core.c" <<'PY'
import sys
p = sys.argv[1]
s = open(p).read()
anchor = (
    "\t\tret = wcd9xxx_reset(wcd9xxx->dev);\n"
    "\t\tif (ret) {\n"
    "\t\t\tpr_err(\"%s: Resetting Codec failed\\n\", __func__);\n"
    "\t\t\tgoto err_supplies;\n"
    "\t\t}\n"
)
assert s.count(anchor) == 1, "anchor count=%d" % s.count(anchor)
diag = r"""
#ifdef MU5120_DIAG
	{
		struct i2c_adapter *__adap;
		struct i2c_msg __msg;
		u8 __rbuf;
		int __bus, __addr, __k;

		msleep(100);
		pr_info("MU5120-DIAG: reset done, scanning i2c buses\n");
		for (__bus = 0; __bus <= 5; __bus++) {
			if (__bus == client->adapter->nr) {
				__adap = client->adapter;
			} else {
				__adap = i2c_get_adapter(__bus);
				if (!__adap)
					continue;
			}
			pr_info("MU5120-DIAG: bus %d scan start\n", __bus);
			for (__addr = 0x08; __addr <= 0x77; __addr++) {
				__rbuf = 0;
				__msg.addr = __addr;
				__msg.flags = I2C_M_RD;
				__msg.len = 1;
				__msg.buf = &__rbuf;
				__k = i2c_transfer(__adap, &__msg, 1);
				if (__k == 1)
					pr_info("MU5120-DIAG: bus %d ACK at 0x%02x (val 0x%02x)\n",
						__bus, __addr, __rbuf);
			}
			if (__adap != client->adapter)
				i2c_put_adapter(__adap);
		}
		pr_info("MU5120-DIAG: scan done\n");
	}
#endif
"""
s = s.replace(anchor, anchor + diag)
open(p, 'w').write(s)
PY
  grep -q 'MU5120-DIAG' "$AUDIO/asoc/codecs/wcd9xxx-core.c" || die "诊断补丁失败"
fi

cp -f "$AUDIO/Makefile.am" "$AUDIO/Makefile"
# Makefile.am 原本只服务于 QTI 的独立 dlkm 构建，缺少头文件搜索路径（原
# techpack/audio/Makefile 通过 LINUXINCLUDE 注入 -I.../include/asoc 等）。
# 不补的话 asoc/codecs/wcd9xxx-utils.h 里的 #include "pdata.h" 找不到
# （pdata.h 位于 include/asoc/）。顺带修掉原文多出的一个右括号：
#   ifeq ($(TARGET_SUPPORT), sdxlemur))
sed -i 's/^ifeq (\$(TARGET_SUPPORT), sdxlemur))/ifeq ($(TARGET_SUPPORT), sdxlemur)/' "$AUDIO/Makefile"
grep -q 'MU5120 port: audio include dirs' "$AUDIO/Makefile" || cat >> "$AUDIO/Makefile" <<'EOF'

# --- MU5120 port: audio include dirs (from original techpack/audio/Makefile) ---
LINUXINCLUDE += -I$(AUDIO_ROOT)/include/uapi \
                -I$(AUDIO_ROOT)/include/uapi/audio \
                -I$(AUDIO_ROOT)/include/asoc \
                -I$(AUDIO_ROOT)/include
EOF
mkdir -p "$AUDIO/include/soc/qcom"
ln -sfn "$KDIR/drivers/pinctrl/core.h"          "$AUDIO/soc/core.h"
ln -sfn "$KDIR/drivers/pinctrl/pinctrl-utils.h" "$AUDIO/soc/pinctrl-utils.h"
ln -sfn "$KDIR/drivers/base/regmap/internal.h"  "$AUDIO/include/soc/internal.h"
ln -sfn "$KDIR/include/soc/qcom/secure_buffer.h" "$AUDIO/include/soc/qcom/secure_buffer.h"

# ---------- 5. 编译 21 个 dlkm ----------
echo "[5/7] 编译 techpack/audio（sdxlemur，目标 5.4.226，non-SMP/PREEMPT）..."
# 双保险：include 路径同时通过 KCFLAGS 传给所有子目录（含 asoc/codecs）
AUDIO_INC="-I$AUDIO/include/asoc -I$AUDIO/include -I$AUDIO/include/uapi -I$AUDIO/include/uapi/audio"
DIAG_CFLAG=""
[ "$DIAG" = "1" ] && DIAG_CFLAG="-DMU5120_DIAG"
make -C "$KDIR" "${MAKEVARS[@]}" -j"$JOBS" \
  KCFLAGS="${KCFLAGS:--march=armv7-a -Wno-error} $AUDIO_INC $DIAG_CFLAG" \
  M="$AUDIO" AUDIO_ROOT="$AUDIO" UAPI_OUT="$AUDIO" MODNAME=audio \
  TARGET_SUPPORT=sdxlemur CONFIG_ARCH_SDXLEMUR=y \
  modules

# ---------- 6. 收集产物 ----------
echo "[6/7] 收集 .ko ..."
MODS="
soc/snd_event_dlkm
soc/pinctrl_wcd_dlkm
soc/swr_dlkm
dsp/q6_dlkm
soc/swr_ctrl_dlkm
dsp/q6_pdr_dlkm
dsp/q6_notifier_dlkm
ipc/gpr_dlkm
dsp/spf_core_dlkm
dsp/audio_prm_dlkm
dsp/audpkt_ion_dlkm
ipc/audio_pkt_dlkm
dsp/adsp_loader_dlkm
asoc/codecs/stub_dlkm
asoc/platform_dlkm
asoc/codecs/wcd_core_dlkm
asoc/codecs/mbhc_dlkm
asoc/codecs/wcd9xxx_dlkm
asoc/codecs/wsa881x_dlkm
asoc/codecs/wcd934x/wcd934x_dlkm
asoc/machine_dlkm
"
KO_OUT="$OUT_DIR/ko"
rm -rf "$KO_OUT"; mkdir -p "$KO_OUT"
MISSING=""
for m in $MODS; do
  if [ -f "$AUDIO/$m.ko" ]; then
    mkdir -p "$KO_OUT/$(dirname "$m")"
    cp -f "$AUDIO/$m.ko" "$KO_OUT/$m.ko"
  else
    MISSING="$MISSING $m"
  fi
done
if [ -n "$MISSING" ]; then
  echo "缺少模块:$MISSING" >&2
  echo "（可能该模块在本配置下未启用；请检查上面的编译输出）" >&2
  die "产物不完整"
fi
echo "$MODS" | sed '/^$/d' > "$KO_OUT/modules.list"
cp -f "$SCRIPT_DIR/load_audio_dlkm.sh" "$KO_OUT/load_audio_dlkm.sh"
cp -f "$SCRIPT_DIR/unload_audio_dlkm.sh" "$KO_OUT/unload_audio_dlkm.sh"
tar -czf "$OUT_DIR/mu5120-audio-dlkm.tar.gz" -C "$KO_OUT" .

echo "[7/7] 完成。产物: $OUT_DIR/mu5120-audio-dlkm.tar.gz"
echo "    vermagic 检查（第一个模块）:"
if command -v modinfo >/dev/null 2>&1; then
  modinfo -F vermagic "$KO_OUT/soc/snd_event_dlkm.ko" || true
else
  strings "$KO_OUT/soc/snd_event_dlkm.ko" | grep -m1 '^vermagic=' || true
fi
cat <<NEXT

下一步（在连着 MU5120 的机器上）:
  ./push_and_load.sh            # 推送到 /cache/audio-dlkm 并加载
  adb shell 'cat /proc/asound/cards; ls /dev/snd'
回滚: 重启设备（模块在 /cache，不写入系统分区，重启即消失）
NEXT

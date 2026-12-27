#!/system/bin/sh
# 在 MU5120 设备上加载音频 dlkm（需要 root）。
# 用法: sh load_audio_dlkm.sh [模块目录，默认 /cache/audio-dlkm]
MODDIR="${1:-/cache/audio-dlkm}"

if [ ! -d "$MODDIR" ]; then
  echo "模块目录不存在: $MODDIR"
  exit 1
fi
if [ "$(id -u)" != "0" ]; then
  echo "需要 root 权限运行"
  exit 1
fi

KREL="$(uname -r)"
if [ "$KREL" != "5.4.226" ]; then
  echo "警告: 当前内核是 $KREL，模块按 5.4.226 编译，可能加载失败"
fi

load_one() {
  m="$1"
  if [ ! -f "$MODDIR/$m.ko" ]; then
    echo "缺少 $MODDIR/$m.ko"
    return 1
  fi
  if insmod "$MODDIR/$m.ko" 2>/dev/null; then
    echo "  ok   $m"
    return 0
  fi
  echo "  FAIL $m"
  dmesg | tail -15
  return 1
}

echo "== 第一阶段：DSP/总线/加载器 =="
for m in \
  soc/snd_event_dlkm \
  soc/pinctrl_wcd_dlkm \
  soc/swr_dlkm \
  dsp/q6_dlkm \
  soc/swr_ctrl_dlkm \
  dsp/q6_pdr_dlkm \
  dsp/q6_notifier_dlkm \
  ipc/gpr_dlkm \
  dsp/spf_core_dlkm \
  dsp/audio_prm_dlkm \
  dsp/audpkt_ion_dlkm \
  ipc/audio_pkt_dlkm \
  dsp/adsp_loader_dlkm
do
  load_one "$m" || { echo "加载中断；已加载模块可用 unload_audio_dlkm.sh 逆序卸载，或重启设备恢复"; exit 1; }
done

if [ -e /sys/kernel/boot_adsp/boot ]; then
  echo "== 启动 ADSP（复用 modem 镜像）=="
  echo 1 > /sys/kernel/boot_adsp/boot || echo "写 boot_adsp/boot 失败"
  sleep 2
else
  echo "提示: /sys/kernel/boot_adsp/boot 不存在（adsp_loader 未创建该节点）"
fi

echo "== 第二阶段：codec / platform / machine =="
for m in \
  asoc/codecs/stub_dlkm \
  asoc/platform_dlkm \
  asoc/codecs/wcd_core_dlkm \
  asoc/codecs/mbhc_dlkm \
  asoc/codecs/wcd9xxx_dlkm \
  asoc/codecs/wsa881x_dlkm \
  asoc/codecs/wcd934x/wcd934x_dlkm \
  asoc/machine_dlkm
do
  load_one "$m" || { echo "加载中断；可重启设备恢复"; exit 1; }
done

sleep 2
echo "== 结果 =="
echo "--- /proc/asound/cards"
cat /proc/asound/cards 2>/dev/null
echo "--- /dev/snd"
ls /dev/snd 2>/dev/null
echo "--- dmesg 音频相关（末尾）"
dmesg | grep -iE "snd|asoc|tavil|wsa|wcd|adsp|q6|audio" | tail -20

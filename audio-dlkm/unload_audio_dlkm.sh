#!/system/bin/sh
# 逆序卸载 MU5120 音频 dlkm（能卸多少卸多少；最稳的恢复方式是重启设备）。
MODS="
asoc/machine_dlkm
asoc/codecs/wcd934x/wcd934x_dlkm
asoc/codecs/wsa881x_dlkm
asoc/codecs/wcd9xxx_dlkm
asoc/codecs/mbhc_dlkm
asoc/codecs/wcd_core_dlkm
asoc/platform_dlkm
asoc/codecs/stub_dlkm
dsp/adsp_loader_dlkm
ipc/audio_pkt_dlkm
dsp/audpkt_ion_dlkm
dsp/audio_prm_dlkm
dsp/spf_core_dlkm
ipc/gpr_dlkm
dsp/q6_notifier_dlkm
dsp/q6_pdr_dlkm
soc/swr_ctrl_dlkm
dsp/q6_dlkm
soc/swr_dlkm
soc/pinctrl_wcd_dlkm
soc/snd_event_dlkm
"
for m in $MODS; do
  n="$(basename "$m")"
  if rmmod "$n" 2>/dev/null; then
    echo "  removed $n"
  else
    echo "  skip    $n (未加载或被占用)"
  fi
done
echo "完成。若声卡/模块仍残留，直接重启设备即可恢复。"

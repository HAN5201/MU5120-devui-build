#!/usr/bin/env bash
# 在连着 MU5120（adb 可用）的主机上运行：推送模块到 /cache/audio-dlkm 并加载。
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ADB="${ADB:-adb}"
KO_DIR="$SCRIPT_DIR/out/ko"
[ -d "$KO_DIR" ] || { echo "找不到 $KO_DIR，请先运行 build_audio_dlkm.sh"; exit 1; }
echo "== 推送模块到 /cache/audio-dlkm =="
"$ADB" shell 'rm -rf /cache/audio-dlkm && mkdir -p /cache/audio-dlkm'
"$ADB" push "$KO_DIR/." /cache/audio-dlkm/ >/dev/null
echo "== 在设备上加载 =="
"$ADB" shell 'sh /cache/audio-dlkm/load_audio_dlkm.sh'

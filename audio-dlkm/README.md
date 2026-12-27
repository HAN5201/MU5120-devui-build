# MU5120 音频内核模块（techpack/audio dlkm）构建与加载

## 这是什么

MU5120（SDXLEMUR，内核 5.4.226）原厂固件把音频内核模块裁掉了，但设备树、codec 硬件和用户态音频组件都在。
本目录的脚本用中兴开源站下载的 MU5120 开源源码包（`ZTE_MU5120_OpenSource_code.tgz`，内核 5.4.147）编译出原厂缺失的 21 个 `techpack/audio` 模块，并加载到设备上验证声卡。

### 设备现状（已只读确认）

- 设备树有完整声卡：`/proc/device-tree/soc/sound-tavil`（compatible `qcom,sdx-asoc-snd-tavil`，model `sdx-tavil-i2s-snd-card`，codec 为 `qcom,msm-stub-codec` + `tavil_codec`/`qcom,tavil-i2c`，i2c 上已识别 `3-000d tavil-i2c`）。
- 音频 DSP 复用 modem 镜像：`qcom,msm-adsp-loader` 的 `qcom,proc-img-to-load = modem`，`qcom,msm-audio-apr` 的 `qcom,subsys-name = apr_modem`；`/firmware/image/modem.b00~b30 + modem.mdt` 已在，**不需要单独的 adsp.mbn**。
- 内核允许未签名模块：`CONFIG_MODULES=y`、`CONFIG_MODULE_UNLOAD=y`、`# CONFIG_MODULE_SIG_FORCE is not set`、`# CONFIG_MODVERSIONS is not set`；但 `# CONFIG_SMP is not set`、`CONFIG_PREEMPT=y`、`LOCALVERSION=""`（模块 vermagic 必须是 `5.4.226 preempt mod_unload ARMv7`）。
- 内核已导出 228 个 `snd_soc_*` 符号（`snd_soc_register_card`、`snd_soc_register_component`、`snd_soc_add_component_controls`、`snd_soc_of_parse_audio_routing` 等）以及 `snd_card_new`/`snd_pcm_new` 等 ALSA 核心符号；`techpack/audio` 源码用 `snd_soc_register_component` + `devm_snd_soc_register_card`，不依赖内核缺失的 `snd_soc_register_platform`/`snd_soc_register_codec`。
- 用户态 `start_audio_le`、`agm_server`、`agmcap/agmplay`、audiohal XML 都在，只缺 `/lib/modules/5.4.226/kernel/techpack/audio/*.ko`。

## 目录文件

| 文件 | 用途 |
|---|---|
| `build_audio_dlkm.sh` | 在 Linux 上编译 21 个 dlkm，输出 `out/mu5120-audio-dlkm.tar.gz` |
| `device_config.txt` | 从设备 `/proc/config.gz` 拉取的完整内核配置（6155 行），构建时作为 `.config` 基准 |
| `load_audio_dlkm.sh` | 设备上按原厂顺序 `insmod`，并写 `/sys/kernel/boot_adsp/boot` |
| `unload_audio_dlkm.sh` | 逆序 `rmmod`（可选，最稳的恢复是重启设备） |
| `push_and_load.sh` | 主机上通过 adb 推送模块到 `/cache/audio-dlkm` 并调用加载脚本 |

## 构建（需要一台 Linux x86_64 机器或容器）

依赖：`bash`、`make`、host `gcc`、`flex`、`bison`、`bc`、`libssl-dev`、`tar`、交叉工具链 `gcc-arm-linux-gnueabihf`（或 `clang` + binutils）；磁盘至少 5 GB 空闲。

源码包：`ZTE_MU5120_OpenSource_code.tgz`（997 MB，sha256 `cd730c3c54ff9c6e61ae6c090e25d89462100e3d91b6ceca46660bacf04f89a8`）。当前工作区里在 `../.tools/zte/ZTE_MU5120_OpenSource_code.tgz`。

```bash
cd mu5120-audio-dlkm

# 方式 A：直接从 tgz 解压内核树（只解压 src/kernel/msm-5.4，约 2GB）
./build_audio_dlkm.sh --tgz ../.tools/zte/ZTE_MU5120_OpenSource_code.tgz

# 方式 B：已经解压过 SDX65_OpenSource 时
./build_audio_dlkm.sh --src /path/to/SDX65_OpenSource

# 可选：用 clang 交叉编译
./build_audio_dlkm.sh --tgz ... --clang --cross arm-linux-gnueabihf-
```

脚本会做：
1. 把内核 `Makefile` 的 `SUBLEVEL` 改为 226，`LOCALVERSION=""`，关 `LOCALVERSION_AUTO`、`MODULE_SIG`/`MODULE_SIG_ALL`（设备不强制签名），写入 `device_config.txt` 后 `olddefconfig` + `modules_prepare`；
2. 复制 `techpack/audio/Makefile.am` 为 `Makefile`，补 `soc/core.h` 等 4 个头文件软链；
3. `make M=techpack/audio AUDIO_ROOT=... TARGET_SUPPORT=sdxlemur CONFIG_ARCH_SDXLEMUR=y modules`；
4. 收集 21 个 `.ko` 到 `out/ko/` 并打包 `out/mu5120-audio-dlkm.tar.gz`，打印 vermagic。

预期 `include/config/kernel.release` 和 `modinfo -F vermagic` 都是 `5.4.226`；若不是，脚本会报错停下。

## 推送并加载（主机连着 MU5120、adb 可用）

```bash
ADB=/path/to/adb ./push_and_load.sh
```

脚本会把 `out/ko/` 推到设备 `/cache/audio-dlkm/`（可写，容量约 101 MB），然后执行 `load_audio_dlkm.sh`：按原厂顺序加载
`snd_event → pinctrl_wcd → swr → q6 → swr_ctrl → q6_pdr → q6_notifier → gpr → spf_core → audio_prm → audpkt_ion → audio_pkt → adsp_loader`，
写 `/sys/kernel/boot_adsp/boot`，再加载 `stub/platform/wcd_core/mbhc/wcd9xxx/wsa881x/wcd934x/machine`。

## 验证

```bash
adb shell 'cat /proc/asound/cards'     # 预期出现 sdx-tavil-i2s 声卡（如 0 [sdx-tavil-i2s...]）
adb shell 'ls /dev/snd'                # 预期出现 pcmC0D0p / pcmC0D0c / controlC0 等
adb shell 'dmesg | tail -40'           # 看 probe / 报错
adb shell 'agmcap --help; agmplay --help'   # 原厂音频测试工具
```

如果加载失败，`load_audio_dlkm.sh` 会停在失败模块并打印 `dmesg | tail -15`。

## 回滚

- 模块只在 `/cache/audio-dlkm`，不写入只读系统分区；**重启设备即恢复原状**。
- 也可 `adb shell 'sh /cache/audio-dlkm/unload_audio_dlkm.sh'` 逆序 `rmmod`（有占用时可能卸不掉，重启最稳）。

## 风险与限制

- **内核版本差**：开源包内核 5.4.147，设备运行 5.4.226（2024-01-12 构建）。脚本只把 `SUBLEVEL` 改成 226，5.4.x 间无 `MODVERSIONS` CRC 校验，但 ABI 差异仍可能导致加载失败或内核 panic/重启（设备有恢复模式，但要冒风险）。先只加载第一阶段（到 `adsp_loader`）观察，再加载 codec/machine 更稳妥。
- 模块未签名，加载后内核会 taint；设备 `CONFIG_MODULE_SIG_FORCE` 未开，允许加载。
- 即使声卡注册成功，也只能得到**设备本地音频**（播放/录音，或让 e5-sip 的内线语音走本地声卡）；蜂窝 VoLTE 通话仍缺 IMS 用户态栈。
- 原厂 `init_audio.service`/`start_audio_le` 仍会每 40 秒因 `/lib/modules` 缺文件而失败重试，不影响手动加载的模块；验证成功后可在 `/cache/openwrt/rootfs/mu5120-init.sh` 里加一行调用 `/cache/audio-dlkm/load_audio_dlkm.sh` 实现开机加载。

## 故障排查

| 现象 | 可能原因 / 处理 |
|---|---|
| `insmod: ... version magic '5.4.226 ...' should be '5.4.226 preempt mod_unload ARMv7'` | 编译配置的 SMP/PREEMPT/LOCALVERSION 与设备不一致；检查 `device_config.txt` 是否完整复制、`kernel.release` 是否 5.4.226 |
| `Unknown symbol xxx` | 该符号内核未导出；把 `dmesg` 里的符号名记下来，对照 `dev_snd_soc_syms.txt`（工作区 `.tools/zte/`）确认，可能需要调整源码或放弃该模块 |
| `/sys/kernel/boot_adsp/boot` 不存在 | `adsp_loader_dlkm` 未加载成功或设备树 `qcom,msm-adsp-loader` 未绑定；看 `dmesg` |
| `/proc/asound/cards` 仍为空 | machine/codec 模块未 probe；看 `dmesg` 里 `sdx-tavil`、`wsa881x`、`wcd934x`、`msm-stub-codec` 的报错 |
| 设备重启/卡死 | 长按电源重启；模块不在系统分区，重启后不会自动加载 |

# dist/armv7 — 已預建的產物（32 位 / armv7 musl 靜態）

由 `.github/workflows/devui-armv7.yml` 的相同步驟在本機以 Zig 0.14.1 交叉編譯（`arm-linux-musleabihf`）：
上游 `33333s/zwrt-devui` @ `47a58fa`、freetype @ `25a08f2`、litehtml @ `9bc84b8`（含 `devui/scripts/litehtml.patch`），13 個 U50 Pro 補丁全數套用；另加 2026-12-31 / 2027-01-01 本機修補：解析 datad 主題欄位（`liquid_glass` / `theme_color` / `surface_color` / `home_layout` / `home_tiles`）、處理 `SIGUSR1` 熱載入訊號、修正電源鍵關屏（backlight sysfs 路徑、`key_input` 多 `KEY_POWER` 裝置監聽）、framebuffer 殘影像素（mmap 後清空、第一幀強制全刷），以及 qpic 雙頁 framebuffer 同步（每次更新寫入兩頁、整頁 `pwrite()`、每 2 秒全螢幕自癒重刷）。最終版：**關屏只關閉背光 LED，面板全程保持喚醒**（避免 tlsc 觸控在 panel suspend 時 i2c NACK 及 GPIO 12 被拉低）；`fb_disp.c` 在每次 commit 時把 qpic 的 pan yoffset 在兩個相同的 240x320 頁之間切換（0↔320）並寫入 `/sys/class/graphics/fb0/pan`，強制面板重新掃描 framebuffer（這是畫面卡住問題的最終修正）；`screen_on()` 渲染→全刷→淡入背光→再全刷一次，不做 panel suspend/unblank，因此喚醒不會讓 tlsc 觸控失效；**鎖屏已恢復**：電源鍵關屏會進入鎖屏預覽，提示改為「上滑解鎖」，上滑即可解鎖（有 PIN 時上滑開啟密碼鍵盤，長按仍保留為備用）；關屏後必須先放開、再次按下才以觸控喚醒。

| 檔案 | 說明 | 大小 | SHA-256 |
| --- | --- | --- | --- |
| `zwrt-devui` | DRM 變體，走 `/dev/dri/card0` | 2,461,192 B | `634290316f280a4a40c926ed60c0da5dc91fb1c262045d495e6e04631a11fc36` |
| `zwrt-devui-fbdev` | U50 Pro `/dev/fb0` 變體；額外編入 `tools/devui/fb_disp.c`，定義 `DEVUI_DEFAULT_DIR="/cache/devui-u50pro-app"`、`BL_DIR="/sys/class/leds/backlight_led"` | 2,462,216 B | `5ba60bf38c67e9a94e28843b7c63eeee90fb264034599f59adc4d2f11cb4072a` |
| `devui-font.otf` | Noto Sans SC Regular 子集（21,958 glyphs / 21,603 cmap；`U+0020-007E,U+00A0-00FF,U+2000-206F,U+2190-21FF,U+25A0-25FF,U+2600-26FF,U+3000-303F,U+4E00-9FFF,U+FF00-FFEF`） | 6,051,992 B | `f33cdab3707856431f1b0fea1d45da5ad1877c9d71f2834d1df9fb30d2f99c8f` |
| `SHA256SUMS` | 以上檔案的校驗清單 | 241 B | — |

全部 ELF 均為 `ELF32 ARM`（`e_machine=0x28`）、無 interp（靜態）、已 strip。
> 註：GitHub Actions 目前無法在本倉庫觸發 job（帳號限制），因此這批產物是本機建置後入庫，非 CI artifact。

# dist/armv7 — 已預建的產物（32 位 / armv7 musl 靜態）

由 `.github/workflows/devui-armv7.yml` 的相同步驟在本機以 Zig 0.14.1 交叉編譯（`arm-linux-musleabihf`）：
上游 `33333s/zwrt-devui` @ `47a58fa`、freetype @ `25a08f2`、litehtml @ `9bc84b8`（含 `devui/scripts/litehtml.patch`），13 個 U50 Pro 補丁全數套用；另加 2026-12-31 / 2027-01-01 本機修補：解析 datad 主題欄位（`liquid_glass` / `theme_color` / `surface_color` / `home_layout` / `home_tiles`）、處理 `SIGUSR1` 熱載入訊號、修正電源鍵關屏（backlight sysfs 路徑、`key_input` 多 `KEY_POWER` 裝置監聽、qpic 面板 `fb0/blank` 4/0 休眠喚醒與正確的關屏順序）、framebuffer 殘影像素（mmap 後清空、第一幀強制全刷），以及 qpic 雙頁 framebuffer 同步（每次更新寫入兩頁、整頁 `pwrite()`、開機 `blank=4→0` 重載、喚醒先渲染再 unblank、每 2 秒全螢幕自癒重刷）。

| 檔案 | 說明 | 大小 | SHA-256 |
| --- | --- | --- | --- |
| `zwrt-devui` | DRM 變體，走 `/dev/dri/card0` | 2,460,808 B | `3357adb64d80cc1ed2e3858c8e27a7689a4b005e4501536e70a52374aa60dd65` |
| `zwrt-devui-fbdev` | U50 Pro `/dev/fb0` 變體；額外編入 `tools/devui/fb_disp.c`，定義 `DEVUI_DEFAULT_DIR="/cache/devui-u50pro-app"`、`BL_DIR="/sys/class/leds/backlight_led"` | 2,461,672 B | `a1e4b545c4720cc9b6e62f27c05563c133d2b977524542307fc7a541b937ed89` |
| `devui-font.otf` | Noto Sans SC Regular 子集（21,958 glyphs / 21,603 cmap；`U+0020-007E,U+00A0-00FF,U+2000-206F,U+2190-21FF,U+25A0-25FF,U+2600-26FF,U+3000-303F,U+4E00-9FFF,U+FF00-FFEF`） | 6,051,992 B | `f33cdab3707856431f1b0fea1d45da5ad1877c9d71f2834d1df9fb30d2f99c8f` |
| `SHA256SUMS` | 以上檔案的校驗清單 | 241 B | — |

全部 ELF 均為 `ELF32 ARM`（`e_machine=0x28`）、無 interp（靜態）、已 strip。
> 註：GitHub Actions 目前無法在本倉庫觸發 job（帳號限制），因此這批產物是本機建置後入庫，非 CI artifact。

# dist/armv7 — 已建置的產物（32 位 / armv7 musl 靜態）

由 `.github/workflows/devui-armv7.yml` 的相同步驟在本機以 Zig 0.14.1 交叉編譯（`arm-linux-musleabihf`）：
上游 `33333s/zwrt-devui` @ `47a58fa`、freetype @ `25a08f2`、litehtml @ `9bc84b8`（含 `devui/scripts/litehtml.patch`），13 個 U50 Pro 補丁全數套用。

| 檔案 | 說明 | 大小 | SHA-256 |
| --- | --- | --- | --- |
| `zwrt-devui` | DRM 變體，走 `/dev/dri/card0` | 2,455,304 B | `4c249797fcbfc5dbd0c8f0407e70bf224f518153ce22179adac3f21453be8734` |
| `zwrt-devui-fbdev` | U50 Pro `/dev/fb0` 變體；編入 `tools/devui/fb_disp.c`，定義 `DEVUI_DEFAULT_DIR="/cache/devui-u50pro-app"`、`BL_DIR="/sys/class/leds/backlight_led"` | 2,456,088 B | `b4f75ae35118839dd75662fac3990ba72e118f517497d1cb0aa7e9a5d105a8de` |
| `devui-font.otf` | Noto Sans SC Regular 子集（21,958 glyphs / 21,603 cmap，`U+0020-007E,U+00A0-00FF,U+2000-206F,U+2190-21FF,U+25A0-25FF,U+2600-26FF,U+3000-303F,U+4E00-9FFF,U+FF00-FFEF`） | 6,051,992 B | `f33cdab3707856431f1b0fea1d45da5ad1877c9d71f2834d1df9fb30d2f99c8f` |
| `SHA256SUMS` | 以上檔案的校驗清單 | 241 B | — |

兩個 ELF 均為 `ELF32 ARM`（`e_machine=0x28`）、無 interp（靜態）、已 strip。

> 註：GitHub Actions 目前無法在本倉庫啟動 job（帳戶計費限制），因此這批產物是本機建置後入庫，非 CI artifact。
# UI overrides for the U50 Pro page set

The 240px page set is generated from the upstream U60 Pro pages by
`scripts/rescale-devui-ui.py`. Files here are applied **after** that rescale and
add the interactivity the stock home page lacks (upstream `00-home.html` has no
`act:` targets at all, so taps did nothing):

| Element | Action |
| --- | --- |
| big clock | `act:sub:control.html` (control page) |
| client count row | `act:sub:wifi.html` (Wi-Fi page) |
| "本次已用" card | `act:sub:speedtest.html` |
| "菜单 / 电源/重启" card | `act:menu` (power menu: power off / reboot / cancel) |

Status: deployed to `/cache/zwrt-devui-u50pro-app/ui/00-home.html` and verified
to render on the panel; tap behaviour still needs an on-device tap to confirm.
# Orbit (desktop)

The Orbit desktop app: a firmware workbench that finds official builds for
Samsung (FUS, exact model and CSC), Google Pixel (factory images and full OTA)
and Xiaomi / Redmi / POCO (recovery and fastboot packages), fetches them,
verifies, and on Samsung decrypts and extracts per partition, and keeps a
hash-checked archive. Device lab adds Download mode detection, PIT dump/print,
.tar.md5 verification and explicit confirmed odin4 flash/reboot; the Firmware
page hands off to Unbolt Forge (root) and Crucible (image/AVB analysis). The
`fusclient` CLI ships in `engine/` and is installed as `/usr/bin/fusclient`
(`fusclient --gui` launches this app).

Part of the Unbolt suite. Built as a WebView shell: `app.py` renders
`index.html` + `app.js` in PySide6 QtWebEngine and exposes a small named
bridge (`unbolt`) for device reads over adb, Samsung lookups, the bundled
engine and signed self-updates. The firmware backend lives in `engine/`.

## Packaging

The Linux `.deb` and Windows installer are built by the Unbolt desktop release workspace;
its packaging scripts are not included in this repository.

## Layout

| Path | What |
|---|---|
| `app.py` | QtWebEngine shell, bridge slots and signed update installer |
| `index.html`, `app.js`, `*.css` | the UI |
| `engine/` | FUS client, decrypt, verify, safety checks, `auth_param.dat` |
| `support.py` | crash handler, support bundle and the Help menu |
| `platform-tools/` | bundled adb for Windows builds |
| `orbit.ico` | Windows exe/installer icon |

Downloads, the archive list and verification all use `~/Downloads/orbit`
(override with `UNBOLT_ORBIT_DOWNLOADS`).

## Licence

GPL-3.0-or-later - see `LICENSE`. "Unbolt", "Unbolt One" and the product names
are trademarks of Unbolt Inc.

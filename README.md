# Blob Studio

Design **blob prints** (each blob extruded in place, no lines) and export ready-to-print
files for the **Creality Ender 3 V3 SE**, **Creality Ender 3 V2 Neo**, **Bambu Lab A1**,
**Bambu Lab A1 mini** and **Bambu Lab X2D**.

- Live 3D preview of the blobs, with overhang warnings in red
- Shapes from a radius formula (`r = R*(1 + 0.12*cos(5*theta))`), presets, or any STL
- STL fill: hollow shell, shell + inner rings, or solid
- Blob size formulas, random size/position, twist, spikes, brick stagger, solid floors
- Every motion setting: flow, rise, pause, retraction, lift, speeds, fan, temperatures
- Enders: plain `.gcode` for the SD card, using the bed mesh saved on the printer
- A1, A1 mini and X2D: `.gcode.3mf` so the printer asks which AMS slot to use, with
  the preview as its thumbnail
- Every export passes a safety check: no sideways move at or below the printed blobs
- Save your own designs as presets (★ next to the preset list), and delete them again
- If something goes wrong, a report window shows the details with a button to report it
  on GitHub (*Help → Show log file* has the log)

![Blob Studio: shape builder with a side-profile editor and a live 3D preview of a blob vase](docs/screenshots/vase.png)

| | |
|---|---|
| ![Twisted star pot for the Bambu Lab X2D](docs/screenshots/star-pot.png) | ![Spiky cactus pot, with the blob settings](docs/screenshots/cactus.png) |
| Twisted star pot (Bambu Lab X2D) | Spiky cactus pot: every blob gets a little spike |
| ![Lattice lampshade made of widely spaced blobs](docs/screenshots/lampshade.png) | ![Pebble bowl with random blob sizes, and the motion settings](docs/screenshots/pebble-bowl.png) |
| Lattice lampshade | Pebble bowl with random blob sizes |

## Install

Download the latest version from
[Releases](https://github.com/MagicDippyEgg/blob-studio/releases/latest):

| System | File | How |
|---|---|---|
| Windows | `BlobStudio-…-Windows-Setup.exe` | Run it and follow the steps |
| Any Linux | `BlobStudio-…-x86_64.AppImage` | Make it executable and open it; it offers to add itself to the app menu |
| Ubuntu, Debian, Mint | `blob-studio_…_amd64.deb` | Open it in your software installer |
| Fedora, openSUSE | `blob-studio-….x86_64.rpm` | Open it in your software installer |
| Any Linux | `BlobStudio-…-Linux-Installer.run` | Make it executable and run it; installs for you or everyone, with an uninstaller |

### Updates

Blob Studio checks GitHub for a new version once a day when it starts (turn this off
in *Updates…*). *Updates → Update now* installs it the same way you installed Blob
Studio: the Windows setup and the Linux `.run` install update by themselves, an
AppImage replaces itself, and a `.deb`/`.rpm` opens in your software installer.

## Run from source

Install [uv](https://docs.astral.sh/uv/), then:

- Linux: `./run_linux.sh` (or `uv run blob-studio`)
- Windows: double-click `run_windows.bat`

## Bambu templates

Bambu printers need their own start/end code, so the app reuses a sliced file for that
printer (`blobstudio/templates/`). To change filament, plate, nozzle or AMS slot, slice
any small object in Bambu Studio/Orca for that printer and choose it under
*Printer → Bambu template*: a sliced `.gcode.3mf`, or plain `.gcode`
(*File → Export → Export plate sliced file*).

## Tests

`uv run python tests/smoke.py` plans and exports every preset for every printer plus
STL shell/rings/solid, and runs the safety check on each file.

## Releasing

Push a version tag and GitHub Actions builds every installer and publishes a release:

```
git tag v1.0.0
git push origin v1.0.0
```

*Actions → Build installers → Run workflow* builds them as a test without releasing.

## Licence

[MIT](LICENSE): free to use, change and share, including in your own projects.

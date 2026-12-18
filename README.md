# Blob Studio

Design **blob prints** (each blob extruded in place, no lines) and export ready-to-print
files for the **Creality Ender 3 V3 SE**, **Bambu Lab A1** and **Bambu Lab X2D**.

- Live 3D preview of the blobs, with overhang warnings in red
- Shapes from a radius formula (`r = R*(1 + 0.12*cos(5*theta))`), presets, or any STL
- STL fill: hollow shell, shell + inner rings, or solid
- Blob size formulas, random size/position, twist, spikes, brick stagger, solid floors
- Every motion setting: flow, rise, pause, retraction, lift, speeds, fan, temperatures
- Ender: plain `.gcode`. A1: `.gcode` (template-based). X2D: `.gcode.3mf` so the
  printer asks which AMS slot to use
- Every export passes a safety check: no sideways move at or below the printed blobs

## Run

Install [uv](https://docs.astral.sh/uv/), then:

- Linux: `./run_linux.sh` (or `uv run blob-studio`)
- Windows: double-click `run_windows.bat`

## Bambu templates

Bambu printers need their own start/end code, so the app reuses a sliced file for that
printer (`blobstudio/templates/`). To change filament, plate, nozzle or AMS slot, slice
any small object in Bambu Studio/Orca for that printer and choose it under
*Printer → Bambu template*: plain `.gcode`, or for the X2D a sliced `.gcode.3mf`
(*File → Export → Export plate sliced file*).

## Tests

`uv run python tests/smoke.py` plans and exports every preset for every printer plus
STL shell/rings/solid, and runs the safety check on each file.

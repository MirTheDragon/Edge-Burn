# Edge Burn handbook

Edge Burn is laser control software for GRBL machines (Atomstack A10, MKS DLC32, FluidNC, Grbl_ESP32, grblHAL…),
made by Edge Kinetica. The [project README](../README.md) is the short tour. This handbook is the full manual.

| Chapter | Read it when |
|---|---|
| [1. Getting started](01-getting-started.md) | you are installing Edge Burn and connecting a laser for the first time |
| [2. First test on your laser](02-first-test-on-your-laser.md) | **before the first real burn**: a step-by-step checklist, from no laser at all to a first cut |
| [3. Laser safety](03-laser-safety.md) | you want to know exactly when the laser can switch on, and what happens if something fails |
| [4. Designing a job](04-designing-a-job.md) | you are preparing a cut: files, layers, styles, kerf, cut order, bed check, preview |
| [5. Running a job](05-running-a-job.md) | you are cutting: connect, frame, run, hold, resume, run from a point, auto-cooling |
| [6. Tools](06-tools.md) | you want G-code files, test patterns, custom buttons, laser hours, the GRBL settings editor |
| [7. Settings and files reference](07-settings-reference.md) | you are looking up a setting, a shortcut, or where something is stored |
| [8. G-code reference](08-gcode-reference.md) | you want to know exactly what Edge Burn sends, or how imported G-code is changed |
| [9. Troubleshooting](09-troubleshooting.md) | something doesn't work, or you are reporting a problem |
| [10. Developer guide](10-developer-guide.md) | you are changing the code, running the tests or building the installer |

The [changelog](../CHANGELOG.md) lists what changed in each version.

## Conventions
- **Menu ▸ Item** is a menu path, e.g. *Tools ▸ Test patterns*.
- Keys are written as on the keyboard: **Ctrl+S**, **F7**.
- `$32=1` and similar are GRBL settings, typed in the console or edited in *Grbl ▸ Settings ($$)*.
- **S** is GRBL's power value. Edge Burn shows power in %, and turns it into S using the machine profile's
  *Max S* (`$30`, usually 1000).
- All positions are in millimetres from the work origin (X0 Y0), with Y pointing away from you, as on the bed.

## A word on safety
A laser cutter can blind you and start fires. Edge Burn adds layers of protection (a deliberate laser-on prompt,
watchdogs, laser-off on every way out), but **it does not replace your own precautions**: rated goggles for everyone
in the room, an enclosure or a clear work area, never leaving a running job, and a way to cut the machine's power.
Read [chapter 3](03-laser-safety.md) before your first job.

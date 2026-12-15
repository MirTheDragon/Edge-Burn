# 1. Getting started

## What you need
- **Windows 10 or 11, 64-bit.** The dark installer and dark title bars need Windows 10 version 1809 or later.
- **A screen about 1680 px wide or more** to show both side panels. On smaller screens, slide the panels away with
  **F7** (left) and **F8** (layers).
- **A GRBL laser** connected by USB, or by WiFi on ESP32 boards (Atomstack A10, MKS DLC32, FluidNC, Grbl_ESP32).
  GRBL 1.1 or a compatible firmware is required.
- For USB on most Chinese boards: the **CH340 driver**. Windows usually installs it by itself the first time the
  laser is plugged in.

No Python or other software is needed. The installer contains everything.

## Installing
1. Run **`EdgeBurnSetup-1.0.0.exe`**.
2. **Welcome page:** the Edge Burn logo panel and a short description. Click **Next**.
3. **Install location:** the default is `C:\Program Files\Edge Burn`. Any folder works.
4. **Options:**
   - **Desktop shortcut** and **Start menu shortcut**.
   - **Open .eburn projects with Edge Burn**, which also adds *Open in Edge Burn* to the right-click menu of SVG files.
5. **Installing:** a red progress bar fills while the files are copied, and the Edge Burn avatar waves hello below
   it. At the end the installer runs a short self-test of the installed program.
6. **Finish:** leave **Start Edge Burn now** ticked to start it straight away.

Windows asks for administrator permission (UAC) because the default folder is in Program Files. That is the
installer's only system change apart from the shortcuts and file association you chose.

### Uninstalling
*Settings ▸ Apps ▸ Edge Burn ▸ Uninstall.* Your settings, machine profiles and styles in
`%USERPROFILE%\.edge_burn` are kept, so a reinstall picks them up. Delete that folder by hand for a clean start.

### Updating
Run the new installer over the old one. Settings are kept.

## First start
Edge Burn opens with a splash screen, then the main window:

| Area | What it is |
|---|---|
| **Top bar** | the menus, the file name, the connection state, the outside-bed counter, and the logo |
| **Left panel** (F7) | the **Files** tab (project explorer) and the machine controls: connect, jog, zero, home, overrides, theme |
| **Canvas** | the laser bed, drawn to scale, with your shapes on it |
| **Right panel** (F8) | the **Layers** tab, the **Issues** tab, and the **Console** with the rolling G-code stream |
| **Bottom bar** | your custom buttons, then the machine toolbar: RESET, HOME, UNLOCK, FRAME, ZERO XY, ORIGIN, $$, FIT, PREVIEW, and RUN · HOLD · STOP |

### Set up your machine profile
*Tools ▸ Machine profiles.* A profile describes one laser. Each profile has its own cut styles.

| Field | Set it to |
|---|---|
| Name | anything, e.g. "Atomstack A10" |
| Bed width X / height Y | the usable working area in mm, e.g. 400 × 400 |
| Max S ($30) | the controller's `$30` value, usually **1000**. Edge Burn reads it on connect and warns if it differs |
| Rapid rate | how fast travel moves are, for time estimates (mm/min, e.g. 3000) |
| Homing | ticked if the machine has homing switches (`$22=1`) |
| Default preset for imports | the style new shapes get when an SVG is opened, usually **Cut** |

### Choose a theme
The switch under **RESET 100%** in the left panel flips between two themes. Hover over it to see both side by side.
- **Night:** red on black, low in blue light, for a dim workshop.
- **Studio:** a multicolour code-editor style. Red is kept for menus, STOP and warnings.

## Connecting the laser
Edge Burn looks for the laser by itself at start-up:
1. **USB:** every serial port is asked for a GRBL status reply (Bluetooth ports are skipped).
2. **WiFi:** the last address used, then `fluidnc.local` and `grblesp.local`, then a sweep of your network on
   port 8080 (Atomstack, MKS DLC32) and port 23 (FluidNC, Grbl_ESP32, grblHAL).

*Tools ▸ Connection & app settings* sets the order: USB first, WiFi first, USB only, WiFi only, or a fixed address.
*Grbl ▸ Discover lasers* (**Ctrl+D**) lists every laser and laser-like board on your networks and USB ports, with
a ping time, and connects with one click.

### USB or WiFi?
- **WiFi** dropouts never reset the controller, and Edge Burn resumes exactly where it stopped. For long jobs on an
  ESP32 laser, WiFi is usually the safer link.
- **USB:** on many boards, reconnecting the cable resets the controller and the position is lost. A long USB cable
  near the laser's power supply is the classic cause of dropouts.
- *Grbl ▸ Link test* measures your link. If its headroom is under about 1.5×, use the other link.

### Atomstack A10 and other ESP32 boards: putting the laser on WiFi
1. Connect by **USB** first (115200 baud).
2. *Grbl ▸ Link test:* reads the firmware and settings, measures latency and streams the current job in GRBL's
   **check mode**. Nothing moves and the laser stays off.
3. *Grbl ▸ Set up laser WiFi:* enter your network name and password. ESP32 boards only join **2.4 GHz** networks.
   Edge Burn sends `[ESP100]`, `[ESP101]` and `[ESP110]STA`, restarts the module, reads back its IP address, and
   **Use WiFi from now on** saves it.
4. Run the Link test again over WiFi.
5. If the `[ESP…]` commands get no answer, your board runs different firmware. Set up WiFi from the laser's own
   screen or app, then enter `IP:8080` in *Tools ▸ Connection & app settings*.

ESP32 boards accept **one network client at a time**. While Edge Burn is connected over WiFi, LaserGRBL, LightBurn
or the board's app can't connect, and the other way round.

## Your first job, in short
1. **Open an SVG:** *File ▸ Open* (**Ctrl+O**), or click a card in the Files tab.
2. **Check the Issues tab.** If broken paths are listed, press **Repair**.
3. **Give shapes a style:** select them, right-click ▸ *Style*. Cut, Double Cut, Score, Engrave or Ignore.
4. **Arrange:** drag shapes into place (arrow keys nudge 1 mm), then press **Auto order**.
5. **Preview** (**P**): the cut plays out in colour. Anything cyan (orange in Studio) is outside the bed.
6. **Connect**, **Frame** (traces the job's outline with the laser off), then **RUN**.
7. The **laser-on prompt** appears: read the red warning, then drag the goggles onto her face. The job starts.

Before your very first real burn, go through [chapter 2](02-first-test-on-your-laser.md).

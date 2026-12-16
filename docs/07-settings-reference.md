# 7. Settings and files reference

---

## Machine profiles
*Tools ▸ Machine profiles.* One profile per laser; switch between them there. Each profile keeps its own cut styles
and its own laser-usage counter.

| Field | Default | Meaning |
|---|---|---|
| Name | My laser | shown in the window and in laser usage |
| Bed width X / height Y | 400 / 400 mm | the working area; used by the canvas and the bed check |
| Max S ($30) | 1000 | the controller's maximum power value. Power % × Max S = the S sent |
| Rapid rate | 3000 mm/min | travel speed, for time estimates |
| Homing | on | the machine has homing switches |
| Default preset for imports | Cut | the style new shapes get |

## Connection & app settings
*Tools ▸ Connection & app settings.*

| Setting | Default | Meaning |
|---|---|---|
| Connection | Auto (USB first) | USB first, WiFi first, USB only, WiFi only |
| Find and connect to the laser on start-up | on | |
| WiFi host | empty | a fixed address, `IP:port` (e.g. `192.168.1.50:8080`) |
| USB baud | 115200 | |
| Safe mode | off | one line in flight at a time; errors retried in place. Slower on dense curves |
| USB link timeout | 2 s | silence that counts as a dead USB link |
| WiFi link timeout | 5 s | silence that counts as a dead WiFi link |
| Max RX buffer | 127 bytes | GRBL's receive buffer; Edge Burn never sends more than fits |
| Repair: join gaps up to | 0.5 mm | gaps this small are closed by Repair |
| Auto order: row band | 25 mm | row height for the row-by-row order modes |
| Auto-cooling | off · 10 min · 60 s · ask | see [chapter 5](05-running-a-job.md#auto-cooling) |
| Sounds | on | job finished, job failed / watchdog, laser connected / disconnected |

## View menu
| Item | Default |
|---|---|
| Fit to window (**F**) | |
| Show / hide left panel (**F7**) · layers panel (**F8**) | both shown |
| Live cut preview (**P**) | |
| Show cut order numbers | on |
| Show travel moves | on |
| Highlight broken paths | on |
| Colour by layer / group (off: by style) | on |

## Themes
The switch under **RESET 100%**: **Night** (red on black, low blue light) and **Studio** (multicolour; red only on
menus, STOP and warnings, never in the canvas, layers list or file cards; a red style colour such as Cut is shown in
blue there). Hovering over the switch shows both. The choice is remembered.

---

## Keyboard and mouse
| Keys | Action |
|---|---|
| **Ctrl+O** · **Ctrl+Shift+O** | open SVG · open G-code file |
| **Ctrl+S** · **Ctrl+Shift+S** | save as next version (`cut3 → cut4`) · overwrite |
| **Ctrl+E** | export G-code |
| **Ctrl+P** | cut presets (styles) |
| **Ctrl+R** · **Ctrl+J** | repair all · join selected into one shape |
| **Ctrl+G** · **Ctrl+U** (or **Ctrl+Shift+G**) | group · ungroup |
| **Ctrl+A** · **Delete** | select all · delete selected |
| Arrow keys | nudge 1 mm (**Shift** 10 mm, **Ctrl** 0.1 mm) |
| **F** | fit the view |
| **P** or **Ctrl+Shift+P** | cut preview (**Space** play / pause, **Esc** close) |
| **F7** · **F8** | slide the left panel · the layers panel (**Ctrl+[** and **Ctrl+]** also work) |
| **Ctrl+D** | Discover lasers |
| **Ctrl+5** | numpad jog on / off |
| Right click | context menu (canvas or Layers list) |
| Right drag · middle drag · wheel | pan · pan · zoom |

**Every menu shortcut can be changed** in *Tools ▸ Keyboard shortcuts*: click a shortcut and press the new keys,
Backspace clears it. Keys used twice are caught before saving. **Reset all to defaults** restores them. Whatever the
key, switching the laser on still needs the laser-on prompt.

Decimal fields accept both `.` and `,`, whatever your Windows number format.

---

## Files
Everything Edge Burn stores is in **`%USERPROFILE%\.edge_burn\`** (e.g. `C:\Users\you\.edge_burn`):

| File | Contents |
|---|---|
| `app.json` | all settings, machine profiles and their styles, custom buttons, keyboard shortcuts, theme, test-pattern settings, laser usage. Keys without a dialog: `watchdog_process` (default `true`; leave it on), `rearm_after_s` (default 5: seconds the laser may be unable to burn before continuing needs the prompt again; can only be made shorter), `max_points` (default 1,000,000: the largest SVG that opens, in points; the limit of 30,000 separate shapes scales with it), `max_gcode_lines` (default 2,000,000) and `preview_keep_days` (default 10: work days a folder's preview cards are kept without opening it) |
| `journal.json` | a running job and its progress, saved every second, for crash recovery. Removed when the job ends |
| `crash.log` | why Edge Burn failed to start or crashed |
| `watchdog.log` | everything the two watchdog processes did (`[A]` / `[B]`) |
| `run\<pid>\` | the heartbeat file and watchdog registrations of a running Edge Burn (removed when it's gone) |
| `previews\` | preview cards: one folder per visited folder, plus `workdays.json` (the days Edge Burn was used) |
| `selftest.log` | the installer's self-test of the installed program |
| `linktest_*.md` | Link test reports |
| `thumbs\` | file-card previews (safe to delete) |
| `sounds\` | the generated notification sounds (safe to delete) |

Your WiFi password is sent to the laser during WiFi setup and is not stored.

### Project and job files
| Extension | What |
|---|---|
| `.svg` | layouts saved by Edge Burn: Inkscape-compatible, the page is the bed, styles and cut order inside |
| `.eburn` | Edge Burn project |
| `.nc` (`.gcode`, `.gc`, `.ngc`, `.tap`) | exported G-code; also opens as a G-code job |
| `.json` | custom buttons exported from *Tools ▸ Custom buttons* |
| `.txt` | GRBL settings exported from the $$ window |

### Installed files
`C:\Program Files\Edge Burn\` (or the folder you chose): `Edge Burn.exe` (a small launcher), `app\` (the program,
and this handbook in `app\docs`) and `runtime\` (the bundled Python and Qt). Nothing else is installed system-wide apart from the shortcuts and file
associations you chose.

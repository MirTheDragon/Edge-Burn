# 4. Designing a job

A job is a set of shapes on the bed. Each shape has a cut style, and the shapes have a cut order. This chapter
covers everything from opening a file to a checked, previewed job.

---

## Files

### Opening
| What | How |
|---|---|
| An SVG | *File ▸ Open SVG* (**Ctrl+O**), or click its card in the Files tab |
| Add an SVG to the current job | *File ▸ Add SVG to job*, or right-click a card ▸ *Add to current job* |
| An Edge Burn project (`.eburn`) | *File ▸ Open project*, or click its card |
| A G-code file | *File ▸ Open G-code file* (**Ctrl+Shift+O**). See [chapter 6](06-tools.md#g-code-files) |

**How SVGs are read:**
- Units, viewBox and transforms are resolved, so a 50 mm square drawn in Inkscape is 50 mm on the bed.
- Curves and arcs become short straight segments that stay within **0.01 mm** of the true curve (the beam is about
  0.08 mm wide), using as few segments as possible.
- Inkscape **layers** become layers, with their names, hidden state and locks. Groups are kept.
- New shapes get the profile's *Default preset for imports*, usually **Cut**.
- Files saved by Edge Burn reopen exactly as saved, with styles, cut order and every group.
- **Size limits:** files that would need more than **1 million points**, or that have more than **30,000 separate
  shapes**, are refused with a message saying how many they have (each point costs over 1 KB of memory in the
  editor). Simplify them in your design program (Inkscape: *Path ▸ Simplify*, *Path ▸ Combine*) or split them. The
  limit is `max_points` in `app.json` (the shape limit scales with it).
- Opening a file **waits until a running job has finished** ([why](03-laser-safety.md#while-a-job-runs-the-window-stays-light)).

### The Files tab (project explorer)
- Point it at a folder, local or on a network drive. Every SVG, `.eburn` and G-code file shows as a card with a
  preview in the current theme's colours. Subfolders appear as chips.
- **Quick Access:** ★ pinned folders and ◷ the 8 most recent. Right-click to unpin or remove.
- Right-click a card: *Open*, *Add to current job*, *Show in Explorer*, *Delete* (always asks first).
- Previews are made by a separate, low-priority **preview process**, one file at a time, **smallest first**, and
  saved as small pictures. The window only shows those pictures, so browsing a folder of huge files never slows
  it down, even mid-job. Files over 500,000 points show *too big to preview* (they still open if they're under the
  size limit above); files over the limit show *too big to open*.
- When a file changes, its old card stays up with an *updating…* label until the new one is ready.
- Cards are kept only for **folders you open**, in a cache folder of their own. They are temporary: a folder's cards
  are deleted once you've used Edge Burn on **10 different days** without opening that folder (many starts on one
  day count once; days you don't use Edge Burn don't count). `preview_keep_days` in `app.json` changes the 10.

### Saving
| Command | What it does |
|---|---|
| **Save as next version** (**Ctrl+S**) | `cut3.svg → cut4.svg`, `plate.svg → plate2.svg`. The original stays untouched |
| **Save — overwrite** (**Ctrl+Shift+S**) | writes over the current file |
| **Save as…** | any name |
| **Save project…** | a `.eburn` project |
| **Export G-code…** (**Ctrl+E**) | the compiled job as `.nc` (also `.gcode`, `.gc`, `.ngc`, `.tap`), Windows line endings. Runs the bed check first |

Saved SVGs are normal Inkscape-compatible SVGs: the page is the laser bed, layers are kept, and Edge Burn's styles
and cut order are stored as `data-ec-*` attributes. Switching to another file with unsaved changes offers
*Save as cut4 / Discard / Cancel*.

---

## The canvas
- **Wheel** zooms, **right drag** or **middle drag** pans, **F** fits the view.
- **Click** selects, **Shift/Ctrl+click** adds, **drag on empty space** selects with a box.
- **Drag** moves the selection. **Arrow keys** nudge 1 mm (**Shift** 10 mm, **Ctrl** 0.1 mm).
- Selecting every object of a group counts as selecting the group.
- The bed is drawn to scale with a grid and rulers. The cut order shows as numbered tags (*View ▸ Show cut order
  numbers*); travel moves show as thin lines (*View ▸ Show travel moves*).
- Broken paths are highlighted (*View ▸ Highlight broken paths*).
- With nothing loaded, the full Edge Burn logo shows as a watermark.

### Right-click menu
On a selection (canvas or Layers list):
- **Style ▸** with colour swatches; **Select all '…'** picks every object with that style.
- **Group** (**Ctrl+G**) / **Ungroup** (**Ctrl+U**). Ungroup removes the nearest group; layers are never ungrouped.
- **Move to layer ▸**, **Join into one shape**, **Cut order ▸** first / earlier / later / last.
- **Hide / Show**, **Lock / Unlock**, **Run from here**, **Delete**.

On empty canvas: *Select all*, *Auto-order*, *New layer*, *Fit view*, *Preview*, and **Move laser here** (laser off).

---

## Layers
The Layers tab (right panel, **F8**) shows the tree of layers, groups and shapes.

| Control | Does |
|---|---|
| ◉ | show / hide. Hidden items are **left out of the job** |
| ■ | lock. Locked items can't be selected or dragged |
| Double-click | rename |
| Drag | restack, or move into another layer or group (not inside other objects) |
| **+ Layer** / ✕ | add a layer / delete (asks first) |
| **Apply to layer** | give every object in the layer one style |
| Colour chip | the layer's or group's colour |

Selecting a layer or group selects all its objects, so they move together.

### Colours
By default **every layer and group gets its own colour**, and its shapes follow everywhere: canvas, layers list,
cut preview and legend, console stream and file cards.
- **Night** uses warm colours only (red, orange, amber, cream, rose, gold, peach, deep red), to stay low in blue
  light.
- **Studio** uses green, purple, yellow, blue, teal, white, sand and sage.

*View ▸ Colour by layer / group* switches back to colouring by style. The style is always shown in the **PRESET**
column of the layers list.

---

## Cut styles
Each machine profile has its own styles (*Edit ▸ Cut presets*, **Ctrl+P**). New profiles start with:

| Style | Mode | Power | Speed | Passes | Notes |
|---|---|---|---|---|---|
| Engrave | fill | 30 % | 3000 | 1 | hatch interval 0.1 mm, runs first |
| Score | line | 20 % | 2000 | 1 | |
| Cut | line | 100 % | 400 | 1 | overcut 0.5 mm |
| Double Cut | line | 100 % | 400 | 2 | overcut 0.5 mm |
| Ignore | skip | – | – | – | never burns |

These are starting points. Find your own with the [cutting test](06-tools.md#test-patterns).

### Settings
| Setting | Meaning |
|---|---|
| **Mode** | **line** follows the vector · **fill** hatches inside closed shapes · **skip** never burns |
| **Power %** | of Max S (`$30`). Sent as `S` with laser mode `M4`, so power scales with speed in corners |
| **Speed** | mm/min while burning |
| **Passes** | how many times each path is burned |
| **Interval mm, Angle °** | fill hatching spacing and direction |
| **Air** | air assist on (`M8`) for shapes with this style |
| **Colour** | colour on the canvas and in the preview when colouring by style |
| **Order** | auto-order priority: lower runs first (Engrave 10, Score 20, Cut 40, Double Cut 45) |
| **Kerf mm** | beam width. Closed line cuts are offset by half of it. 0 = off |
| **Kerf side** | **part:** outlines grow, holes shrink (you keep the piece) · **pocket:** the opposite (you keep the opening) |
| **Overcut mm** | keep cutting this far past the start of a closed loop, so the start point is cut through |

### Kerf compensation
The beam burns away a strip about 0.1–0.2 mm wide. Without compensation, parts come out smaller and holes larger by
that much. With a kerf set, Edge Burn offsets each closed line cut by half the kerf (rounded corners).
- Whether a loop is an **outline** or a **hole** is decided across the whole job, by how many other loops surround it,
  so a hole drawn as a separate object still counts as a hole.
- Open paths and fill engraving are never offset.
- A hole smaller than the kerf disappears from the job, with a warning in the console.
- The preview, bed check and time estimate all use the compensated paths.

**Measuring it:** *Tools ▸ Kerf test.* Add the test square, cut it with the style you're measuring, measure the piece
that falls out with calipers, and enter the measurement. The kerf is calculated and saved into the style. A kerf the
style already has is taken into account.

---

## Broken paths: the Issues tab
Edge Burn checks every visible shape and lists:

| Issue | Means | Repair does |
|---|---|---|
| **gap** | a path's ends are within the join tolerance (default 0.5 mm) | closes it |
| **open path** | the ends are further apart | nothing: it may be meant to be open. Join it by hand if not |
| **tiny fragment** | a scrap too small to matter | removes it |
| **duplicate** | the same path twice (it would cut twice) | removes the copy |

**Repair** (button or **Ctrl+R**) fixes everything it can and logs what it did. **Join** (**Ctrl+J**) merges the
selected shapes into one and closes gaps between them. The join tolerance is in *Tools ▸ Connection & app settings*.

---

## Cut order
The order matters: inner details must be cut before the outline that frees the part, or the part moves.

**Auto order** (button in the left panel, or *Edit ▸ Auto order*) sorts the visible shapes:
- **Shapes inside others always go first.**
- Then by style priority (lower first), and with *engrave first* ticked, all engraving before any cutting.
- Then by the chosen direction:

| Mode | Order |
|---|---|
| Bottom → top, right → left (default) | rows from the front of the bed, right to left in each row |
| Bottom → top, left → right | |
| Top → bottom, left → right | |
| Top → bottom, right → left | |
| Left → right, bottom → top | columns |
| Right → left, bottom → top | |
| Shortest travel | always the nearest next shape |

Rows are bands of *Auto order: row band* mm (default 25), set in *Tools ▸ Connection & app settings*.

To change the order by hand: **▲ / ▼** (one step earlier / later), right-click ▸ *Cut order ▸*, or drag in the
Layers list. The numbered tags on the canvas show the result.

---

## Bed check
Every compiled move is checked against the profile's bed: burns, fill hatching, and the travel into each shape.
- Objects outside it are highlighted **cyan** (orange in Studio), and the top bar counts them.
- **RUN**, **FRAME** and **Export G-code** stop with a list showing how far out each object goes:
  - **Move onto bed** shifts the **whole job** just far enough to fit, so separate holes stay aligned with their
    parts. Only if the job is bigger than the bed are objects moved one by one.
  - **Fix** selects the objects and frames them with the bed edge in view.
  - **Continue** goes ahead anyway (logged).
  - **Cancel.**

The bed is measured from the work origin (X0 Y0), as drawn. If you zero somewhere else than the bed corner, the
check moves with it. GRBL soft limits remain the hardware backstop.

---

## Cut preview
**PREVIEW** (**P**, or **Ctrl+Shift+P**) plays the compiled job on the canvas:
- burns in their layer (or style) colours, travel as thin lines, with a legend on the canvas;
- play / pause with **Space**, speed **1× / 5× / 10× / 20×**, scrub with the slider, close with **Esc**;
- the console switches to the stream view and follows the preview line by line;
- the time shown is the estimate for the real job.

The preview uses exactly what will be sent: kerf compensation, overcut, passes and cut order included.

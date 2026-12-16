# Edge Burn — interface test

50/50 checks passed.

| # | check | result | detail |
|---|---|---|---|
| 1 | explorer lists vector files as cards | PASS | 5 cards |
| 2 | subfolder shown as chip | PASS |  |
| 3 | natural sort (cut1, cut2 before layered) | PASS |  |
| 4 | thumbnails rendered | PASS | 5 thumbs |
| 5 | clicking a card opens it | PASS | panels.svg, 48 shapes |
| 6 | import auto-ordered: holes before their panel | PASS |  |
| 7 | bottom-right part is cut first | PASS | first shape bbox (249.00013446, 19.000010259999982) |
| 8 | inner-before-outer held after re-order | PASS |  |
| 9 | preview bar slid in | PASS |  |
| 10 | 5× preview advances the head | PASS | t=14.0s of 632s |
| 11 | preview follows the cut order exactly | PASS | 48 shapes |
| 12 | speed 10× selected | PASS |  |
| 13 | scrubbing backwards rebuilds the burn path | PASS |  |
| 14 | real-time playback runs | PASS |  |
| 15 | Esc closes preview, bar slides away | PASS |  |
| 16 | left panel slides closed | PASS |  |
| 17 | layers panel slides closed | PASS |  |
| 18 | canvas takes the freed space | PASS | canvas 1642 px |
| 19 | panels restored to full width | PASS |  |
| 20 | DRO stays in the canvas corner | PASS |  |
| 21 | dragging moves the shape | PASS | dx=25.7 mm |
| 22 | explorer card shows unsaved | PASS |  |
| 23 | save button names the next file | PASS | Save as panels2.svg |
| 24 | asked before discarding changes | PASS |  |
| 25 | saved as next number | PASS |  |
| 26 | then opened the clicked file | PASS |  |
| 27 | moved part reloaded at its new position | PASS |  |
| 28 | increment: panels2 → panels3 | PASS |  |
| 29 | no number → adds 2 | PASS | Save as plate2.svg |
| 30 | delete asks for confirmation | PASS |  |
| 31 | file removed and card gone | PASS |  |
| 32 | layers + nested group imported | PASS | Cut outlines, panelA, holes A, holeA1, holeA2, panelB |
| 33 | hidden Inkscape layer stays hidden and out of the job | PASS |  |
| 34 | eye toggles layer off | PASS |  |
| 35 | hidden layer's shapes leave the canvas | PASS |  |
| 36 | eye toggles back on | PASS |  |
| 37 | locked → not selectable | PASS |  |
| 38 | unlock restores | PASS |  |
| 39 | group selection selects its objects | PASS | 2 selected |
| 40 | Ctrl+G makes a group | PASS |  |
| 41 | rename by editing | PASS |  |
| 42 | Ctrl+Shift+G ungroups | PASS |  |
| 43 | object moved into 'Cut outlines' | PASS |  |
| 44 | every object in the layer got the preset | PASS | 5 objects |
| 45 | + Layer adds a layer on top | PASS |  |
| 46 | layers survive save + reopen | PASS |  |
| 47 | Ctrl+5 turns numpad jog on | PASS |  |
| 48 | click snaps to the nearest corner | PASS | (0.0, 89.99983259999999) |
| 49 | left panel slide is smooth | PASS | 14 frames in 240 ms |
| 50 | layers panel slide is smooth | PASS | 16 frames in 240 ms |

## Frame times (ms per frame: event handling + layout + repaint of what changed, 1600×960)

| animation | frames | median | 95th pct | max |
|---|---|---|---|---|
| preview 5× frame | 73 | 12.5 | 17.0 | 23.1 |
| preview 10× frame | 79 | 12.6 | 15.5 | 17.0 |
| left panel slide | 6 | 13.8 | 23.2 | 33.1 |
| right panel slide | 7 | 19.6 | 20.1 | 21.8 |
| both panels slide in | 4 | 27.2 | 27.9 | 31.0 |
| left panel slide (real speed) | 58 | 1.3 | 17.3 | 21.2 |
| layers panel slide (real speed) | 52 | 9.0 | 13.6 | 15.7 |
| explorer scroll | 38 | 2.6 | 3.8 | 4.3 |

A frame budget of 16.7 ms is 60 fps. These numbers come from software rendering in a headless test VM (no GPU), so a Windows desktop will normally be faster.

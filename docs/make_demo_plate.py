"""Writes docs/demo_plate.svg: a realistic Inkscape-style job used for the README screenshots.

Layers: Parts (cut, with holes as separate objects and groups), Score (fold lines),
Engrave (fill marks), Notes (hidden). Presets are stored with data-ec-preset like Edge Burn saves them.
"""
import math
import pathlib

OUT = pathlib.Path(__file__).with_name("demo_plate.svg")


def rrect(x, y, w, h, r):
    return (f"M{x + r} {y} H{x + w - r} A{r} {r} 0 0 1 {x + w} {y + r} V{y + h - r} "
            f"A{r} {r} 0 0 1 {x + w - r} {y + h} H{x + r} A{r} {r} 0 0 1 {x} {y + h - r} "
            f"V{y + r} A{r} {r} 0 0 1 {x + r} {y} Z")


def poly(pts):
    return "M" + " L".join(f"{x:.2f} {y:.2f}" for x, y in pts) + " Z"


def gear(cx, cy, r_out, r_in, teeth):
    pts = []
    for i in range(teeth * 4):
        a = 2 * math.pi * i / (teeth * 4)
        r = r_out if i % 4 in (1, 2) else r_in
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return poly(pts)


def hexagon(cx, cy, r, rot=0.0):
    return poly([(cx + r * math.cos(rot + k * math.pi / 3), cy + r * math.sin(rot + k * math.pi / 3)) for k in range(6)])


def el(tag, id_, preset, **a):
    attrs = " ".join(f'{k.replace("_", "-")}="{v}"' for k, v in a.items())
    return f'    <{tag} id="{id_}" inkscape:label="{id_}" data-ec-preset="{preset}" {attrs} fill="none" stroke="#e3122b"/>'


parts, score, engrave = [], [], []

# bracket with four bolt holes and a slot (holes grouped)
parts.append(el("path", "bracket", "Cut", d=rrect(15, 20, 150, 80, 8)))
parts.append('   <g id="bracket_holes" inkscape:label="bracket holes">')
for i, (x, y) in enumerate([(30, 35), (150, 35), (30, 85), (150, 85)], 1):
    parts.append(el("circle", f"bolt {i}", "Cut", cx=x, cy=y, r=4.2))
parts.append(el("path", "slot", "Cut", d=rrect(60, 54, 60, 12, 6)))
parts.append("   </g>")

# gear with a hub and six lightening holes
parts.append(el("path", "gear", "Double Cut", d=gear(245, 62, 46, 40, 18)))
parts.append('   <g id="gear_holes" inkscape:label="gear holes">')
parts.append(el("circle", "hub", "Cut", cx=245, cy=62, r=7))
for k in range(6):
    a = k * math.pi / 3
    parts.append(el("circle", f"window {k + 1}", "Cut", cx=f"{245 + 24 * math.cos(a):.2f}",
                    cy=f"{62 + 24 * math.sin(a):.2f}", r=7))
parts.append("   </g>")

# hex panel
parts.append(el("path", "hex panel", "Cut", d=hexagon(345, 62, 42, math.pi / 6)))
parts.append(el("path", "hex window", "Cut", d=hexagon(345, 62, 22, math.pi / 6)))
score.append(el("path", "hex score", "Score", d=hexagon(345, 62, 32, math.pi / 6)))
score.append(el("path", "bracket score", "Score", d=rrect(22, 27, 136, 66, 5)))

# a row of name tags, each with an engraved mark
for i in range(6):
    x = 15 + i * 62
    parts.append(el("path", f"tag {i + 1}", "Cut", d=rrect(x, 125, 54, 30, 5)))
    parts.append(el("circle", f"tag hole {i + 1}", "Cut", cx=x + 8, cy=140, r=2.5))
    engrave.append(el("path", f"mark {i + 1}", "Engrave", d=hexagon(x + 33, 140, 9)).replace('fill="none"', 'fill="#222"'))

# a long strip of finger-joint teeth
teeth = [(15, 175)]
for k in range(14):
    x0 = 15 + k * 25
    teeth += [(x0 + 5, 175), (x0 + 5, 170), (x0 + 17, 170), (x0 + 17, 175)]
teeth += [(375, 175), (375, 195), (15, 195)]
parts.append(el("path", "finger strip", "Cut", d=poly(teeth)))

svg = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"
     xmlns:sodipodi="http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd" width="390mm" height="210mm" viewBox="0 0 390 210">
 <g inkscape:groupmode="layer" id="L_parts" inkscape:label="Parts">
{chr(10).join(parts)}
 </g>
 <g inkscape:groupmode="layer" id="L_score" inkscape:label="Score lines">
{chr(10).join(score)}
 </g>
 <g inkscape:groupmode="layer" id="L_engrave" inkscape:label="Engrave">
{chr(10).join(engrave)}
 </g>
 <g inkscape:groupmode="layer" id="L_notes" inkscape:label="Notes (hidden)" style="display:none">
    <rect id="note" x="5" y="5" width="30" height="10" fill="none" stroke="blue"/>
 </g>
</svg>
'''
OUT.write_text(svg)
print("wrote", OUT)

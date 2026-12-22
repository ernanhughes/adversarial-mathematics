"""Draw Heawood's Fig. 18 as a graph, before and after Kempe's two swaps.

Reads the frozen transcription (heawood-fig18.json) and the experiment
(math_engine.proofs.kempe_compute), and writes
static/images/books/math/diagrams/kempe-heawood-chains.svg.

Regions are dots placed roughly where they sit on Heawood's plate; a line joins
two regions that share a boundary. This is a schematic, not a copy of the plate.

    python experiments/investigations/p06-kempe/draw_chains.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from math_engine.proofs import kempe_compute  # noqa: E402

DATA = ROOT / "experiments" / "investigations" / "p06-kempe" / "heawood-fig18.json"
OUT = ROOT / "static" / "images" / "books" / "math" / "diagrams" / "kempe-heawood-chains.svg"

POS = {
    "Gout": (250, 52), "Y1": (305, 112), "B1": (188, 112), "R1": (238, 138), "G1": (178, 160),
    "Y2": (232, 172), "G2": (285, 160), "R2": (138, 205), "B2": (192, 205), "R3": (246, 205),
    "B3": (318, 205), "Y3": (168, 258), "X": (250, 258), "R4": (328, 268), "G3": (246, 312),
    "Bout": (72, 300), "B4": (302, 322), "G4": (360, 345), "Y4": (186, 350), "R5": (248, 350),
    "G5": (222, 392), "Y5": (296, 386), "R6": (166, 418), "B5": (282, 428), "Yout": (250, 478),
}
FILL = {"r": "#e8826f", "b": "#7aa6e8", "y": "#ecd36b", "g": "#86c995", None: "#ffffff"}
NAME = {"r": "red", "b": "blue", "y": "yellow", "g": "green"}
FONT = "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
INK, ACCENT, MUTED, CLASH = "#1a1a2e", "#b45309", "#9ca3af", "#c0262d"
CENTRE = (250, 270)
OUTER = {"Gout", "Yout", "Bout"}


def edge_path(a: str, b: str, dx: int) -> str:
    (x1, y1), (x2, y2) = POS[a], POS[b]
    x1, x2 = x1 + dx, x2 + dx
    if {a, b} & OUTER:
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        vx, vy = mx - (CENTRE[0] + dx), my - CENTRE[1]
        length = max((vx * vx + vy * vy) ** 0.5, 1.0)
        push = 70 if {a, b} == {"Gout", "Yout"} else 28
        cx, cy = mx + vx / length * push, my + vy / length * push
        if {a, b} == {"Gout", "Yout"}:
            cx, cy = 455 + dx, 265
        return f"M{x1},{y1} Q{cx:.0f},{cy:.0f} {x2},{y2}"
    return f"M{x1},{y1} L{x2},{y2}"


def panel(dx: int, col: dict, adj: dict, title: str, sub: str, chains, clash) -> list[str]:
    out = [
        f'<text x="{250 + dx}" y="20" font-family="{FONT}" font-size="17" font-weight="700" '
        f'fill="{INK}" text-anchor="middle">{title}</text>',
        f'<text x="{250 + dx}" y="38" font-family="{FONT}" font-size="12.5" fill="#4b5563" '
        f'text-anchor="middle">{sub}</text>',
    ]
    done = set()
    for a in sorted(adj):
        for b in sorted(adj[a]):
            if frozenset((a, b)) in done:
                continue
            done.add(frozenset((a, b)))
            style = f'stroke="{MUTED}" stroke-width="1.1"'
            for members, colour in chains:
                if a in members and b in members:
                    style = f'stroke="{colour}" stroke-width="4"'
            if frozenset((a, b)) in clash:
                style = f'stroke="{CLASH}" stroke-width="5" stroke-dasharray="9 5"'
            out.append(f'<path d="{edge_path(a, b, dx)}" fill="none" {style}/>')
    for v, (x, y) in POS.items():
        c = col[v]
        ring = ' stroke-dasharray="4 3"' if c is None else ""
        out.append(
            f'<circle cx="{x + dx}" cy="{y}" r="15" fill="{FILL[c]}" stroke="{INK}" '
            f'stroke-width="1.4"{ring}/>'
        )
        label = v.replace("out", "∞") if v in OUTER else v
        out.append(
            f'<text x="{x + dx}" y="{y + 4}" font-family="{FONT}" font-size="10" '
            f'font-weight="600" fill="{INK}" text-anchor="middle">{label}</text>'
        )
    return out


def main() -> int:
    colour, adj, n = kempe_compute.load(DATA, [])
    rg = kempe_compute.region(adj, colour, n[1], "r", "g")
    ry = kempe_compute.region(adj, colour, n[3], "r", "y")
    both = kempe_compute.swap(kempe_compute.swap(colour, rg, "r", "g"), ry, "r", "y")
    clash = {frozenset(p) for p in kempe_compute.clashes(adj, both)}
    assert clash == {frozenset(("Gout", "Yout"))}, clash
    touching = {frozenset(("Gout", "Yout"))}
    w, h = 1000, 600
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" '
        'aria-labelledby="title desc">',
        "  <title id=\"title\">Kempe's two swaps on Heawood's map</title>",
        '  <desc id="desc">Heawood\'s 1890 map drawn as a graph: 25 regions as dots, '
        "a line wherever two regions share a boundary. The unlettered region X touches "
        "R3, B3, R4, G3 and Y3 (Heawood's 1 to 5). Left: the red-green region of 1 "
        "(R3, R1, R2, G1, G2 and the outer green ring) and the red-yellow region of 3 "
        "(R4, R5, R6, Y4, Y5 and the outer yellow ring) are drawn thick; they touch "
        "where the outer green and outer yellow rings meet. Right: after both swaps "
        "X's neighbours no longer use red, but the outer green and outer yellow rings "
        "have both become red and share a boundary.</desc>",
        f'  <rect x="0" y="0" width="{w}" height="{h}" rx="8" fill="#fafafa"/>',
    ]
    left = panel(
        0, colour, adj, "Before: Heawood's colouring",
        "Thick: 1's red\u2013green region and 3's red\u2013yellow region",
        [(rg, INK), (ry, ACCENT)], set(),
    )
    # mark where the two regions touch
    left.append(
        f'<path d="{edge_path("Gout", "Yout", 0)}" fill="none" stroke="{CLASH}" '
        'stroke-width="2" stroke-dasharray="3 4"/>'
    )
    right = panel(
        500, both, adj, "After both swaps",
        "X's neighbours lose red, but two neighbours become red together",
        [], clash,
    )
    parts += ["  " + s for s in left + right]
    legend_y = 560
    parts.append(
        f'  <text x="20" y="{legend_y}" font-family="{FONT}" font-size="12" fill="{INK}">'
        "Dots are regions, placed roughly as on Heawood's plate (Fig. 18, 1890); a line means "
        "a shared boundary. ∞ marks the three outer rings. X is the region to be coloured.</text>"
    )
    parts.append(
        f'  <text x="20" y="{legend_y + 20}" font-family="{FONT}" font-size="12" fill="{CLASH}">'
        "Dashed red: G∞ and Y∞ share a boundary, so the two swaps cannot both be made. "
        f"After them both are {NAME['r']}.</text>"
    )
    parts.append("</svg>")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(parts) + "\n", encoding="utf-8")
    print(OUT.relative_to(ROOT), len(touching))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

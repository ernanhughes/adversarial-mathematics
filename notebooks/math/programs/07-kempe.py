"""Kempe's double swap on Heawood's 1890 map (Fig. 18), by exhaustive computation.

The map is the project's transcription of Heawood's plate: 25 regions, 69 shared
boundaries. Colours: r red, b blue, y yellow, g green; X is the uncoloured region.
Standard library only.
"""
COLOUR = dict(
    Gout="g", Bout="b", Yout="y", Y1="y", B1="b", R1="r", G1="g", Y2="y", G2="g", R2="r",
    B2="b", R3="r", B3="b", Y3="y", X=None, R4="r", G3="g", B4="b", G4="g", Y4="y",
    R5="r", G5="g", Y5="y", R6="r", B5="b",
)
HEAWOOD = {1: "R3", 2: "B3", 3: "R4", 4: "G3", 5: "Y3"}   # X's neighbours, in order round X
BOUNDARIES = """B1-G1 B1-Gout B1-R1 B1-R2 B1-Y1 B2-R2 B2-R3 B3-Gout B3-R4 B3-Y1 B3-Yout B4-G4
B4-R5 B4-Y5 B5-Yout Bout-G3 Bout-Gout Bout-Y3 Bout-Yout G1-B2 G1-R1 G1-R2 G1-Y2 G2-B3 G2-R3
G2-Y1 G3-B4 G3-R5 G3-Y4 G4-B5 G4-Y5 G4-Yout G5-B5 G5-Y5 Gout-Yout R1-G2 R1-Y1 R1-Y2 R2-Gout
R3-B3 R3-X R4-B4 R4-G3 R4-G4 R4-Yout R5-G5 R5-Y5 R6-B5 R6-Bout R6-G5 R6-Y4 R6-Yout X-B3 X-G3
X-R4 X-Y3 Y1-Gout Y2-B2 Y2-G2 Y2-R3 Y3-B2 Y3-G3 Y3-Gout Y3-R2 Y3-R3 Y4-Bout Y4-G5 Y4-R5
Y5-B5""".split()


def neighbours(drop=()):
    adj = {v: set() for v in COLOUR}
    for e in BOUNDARIES:
        a, b = e.split("-")
        if e not in drop:
            adj[a].add(b)
            adj[b].add(a)
    return adj


def chain(adj, col, start, c1, c2):
    """The Kempe chain: the connected two-coloured region containing start."""
    seen, stack = {start}, [start]
    while stack:
        for w in adj[stack.pop()]:
            if col.get(w) in (c1, c2) and w not in seen:
                seen.add(w)
                stack.append(w)
    return seen


def swap(col, part, c1, c2):
    return {v: (c2 if c == c1 else c1) if v in part else c for v, c in col.items()}


def clashes(adj, col):
    return sorted({tuple(sorted((a, b))) for a in adj for b in adj[a] if col[a] and col[a] == col[b]})


def free(adj, col):
    return sorted(set("rbyg") - {col[v] for v in adj["X"]})


def four_colourable(adj):
    order, col = sorted(adj, key=lambda v: -len(adj[v])), {}

    def go(i):
        if i == len(order):
            return True
        for c in "rbyg":
            if all(col.get(w) != c for w in adj[order[i]]):
                col[order[i]] = c
                if go(i + 1):
                    return True
                del col[order[i]]
        return False

    return go(0)


def analyse(drop=()):
    adj, n, col = neighbours(drop), HEAWOOD, COLOUR
    rg = chain(adj, col, n[1], "r", "g")
    ry = chain(adj, col, n[3], "r", "y")
    both = swap(swap(col, rg, "r", "g"), ry, "r", "y")
    steps = {
        "printed colouring is proper": clashes(adj, col) == [],
        "X's neighbours are r, b, r, g, y": [col[n[k]] for k in range(1, 6)] == list("rbrgy"),
        "2 and 5 in one blue-yellow chain": n[5] in chain(adj, col, n[2], "b", "y"),
        "2 and 4 in one blue-green chain": n[4] in chain(adj, col, n[2], "b", "g"),
        "1's red-green chain avoids 4": n[4] not in rg,
        "3's red-yellow chain avoids 5": n[5] not in ry,
        "red-green swap alone frees nothing": free(adj, swap(col, rg, "r", "g")) == [],
        "red-yellow swap alone frees nothing": free(adj, swap(col, ry, "r", "y")) == [],
        "both swaps together clash": clashes(adj, both) != [],
        "the map is four-colourable anyway": four_colourable(adj),
    }
    return steps, clashes(adj, both)


print(f"{len(COLOUR)} regions, {len(BOUNDARIES)} boundaries")
steps, clash = analyse()
for name, ok in steps.items():
    print(f"  {'yes' if ok else 'NO ':3}  {name}")
print(f"after both swaps, neighbouring regions with the same colour: {clash}")
print(f"Kempe's step fails as Heawood says: {all(steps.values())}")
print()
# Failure control: remove the one boundary Heawood's premise depends on.
steps, _ = analyse(drop=("B3-Gout",))
print(f"control, without the B3-Gout boundary: Heawood's account holds? {all(steps.values())}")

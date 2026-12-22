"""Maps, graphs and colourings: the hard case of Heawood's five-colour proof (standard library only).

The graph is the icosahedron: planar, and every vertex has degree 5. Remove the top
vertex v, colour the rest so that v's five neighbours get five different colours, and
then do what Heawood's proof does: swap one Kempe chain to free a colour for v.
"""
TOP, RING, LOW, BOTTOM = 0, [1, 2, 3, 4, 5], [6, 7, 8, 9, 10], 11
EDGES = ([(TOP, r) for r in RING] + [(RING[i], RING[(i + 1) % 5]) for i in range(5)]
         + [(RING[i], LOW[i]) for i in range(5)] + [(RING[i], LOW[(i + 1) % 5]) for i in range(5)]
         + [(LOW[i], LOW[(i + 1) % 5]) for i in range(5)] + [(BOTTOM, w) for w in LOW])
ADJ = {v: set() for v in range(12)}
for a, b in EDGES:
    ADJ[a].add(b)
    ADJ[b].add(a)

V, E, F = 12, len(EDGES), 20
print(f"icosahedron: V - E + F = {V} - {E} + {F} = {V - E + F}; E <= 3V - 6: {E} <= {3 * V - 6}")
print(f"every degree is {sorted({len(n) for n in ADJ.values()})}: the proof's vertex of degree <= 5 always exists")


def colour_rest(fixed):
    """Complete a proper 5-colouring of G - TOP that agrees with `fixed`, by search."""
    col, todo = dict(fixed), [u for u in sorted(ADJ) if u != TOP and u not in fixed]

    def go(i):
        if i == len(todo):
            return True
        for c in range(5):
            if all(col.get(w) != c for w in ADJ[todo[i]]):
                col[todo[i]] = c
                if go(i + 1):
                    return True
                del col[todo[i]]
        return False

    assert go(0)
    return col


col = colour_rest({r: i for i, r in enumerate(RING)})       # the hard case: five neighbours, five colours
print(f"\nG - v coloured; v's neighbours {RING} have colours {[col[r] for r in RING]}: no colour free for v")


def chain(start, c1, c2):
    seen, stack = {start}, [start]
    while stack:
        for w in ADJ[stack.pop()] - {TOP}:
            if col[w] in (c1, c2) and w not in seen:
                seen.add(w)
                stack.append(w)
    return seen


# Heawood: neighbours 1 and 3 are not adjacent. If they lie in one chain, that chain and v
# form a closed curve separating 2 from 4, so 2 and 4 cannot share a chain. Try 1-3, then 2-4.
for a, b in ((RING[0], RING[2]), (RING[1], RING[3])):
    ka = chain(a, col[a], col[b])
    print(f"neighbours {a} and {b} (colours {col[a]}, {col[b]}): {a}'s {col[a]}-{col[b]} chain is {sorted(ka)}; "
          f"contains {b}? {b in ka}")
    if b not in ka:
        ca, cb = col[a], col[b]
        for u in ka:
            col[u] = cb if col[u] == ca else ca
        print(f"  swap that chain: {a} becomes {col[a]}, so colour {ca} is free for v")
        col[TOP] = ca
        break
    print(f"  same chain: it closes a curve through v that separates {RING[1]} from {RING[3]}")

proper = all(col[x] != col[y] for x, y in EDGES)
print(f"\nfinal colouring {dict(sorted(col.items()))}")
print(f"proper: {proper}; colours used: {len(set(col.values()))}")

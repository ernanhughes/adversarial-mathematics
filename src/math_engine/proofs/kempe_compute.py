"""Kempe's double transposition on Heawood's own map (P06-KEMPE).

Loads the transcription of Heawood's 1890 Fig. 18
(``experiments/investigations/p06-kempe/heawood-fig18.json``) and checks, by
exhaustive computation on the 25-region map:

1. the printed colouring is proper, and the unlettered region X has exactly
   five neighbours, coloured red, blue, red, green, yellow (Heawood's 1-5);
2. Kempe's first resort fails: 2 and 5 lie in one blue-yellow region, and 2 and
   4 in one blue-green region (so neither single blue swap frees a colour);
3. Kempe's resort: 1's red-green region does not contain 4, and 3's red-yellow
   region does not contain 5, so each swap alone removes one red;
4. but performing both, as Kempe does, either makes the colouring improper (if
   both regions are taken from the original colouring) or frees no colour (if
   the second region is recomputed after the first swap).

Prints one JSON object; exit 0 when every step comes out as Heawood says.
``--drop A-B`` removes a boundary, to show the result depends on the reading.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

DATA = Path("experiments/investigations/p06-kempe/heawood-fig18.json")


def load(path: Path, drop: list[tuple[str, str]]) -> tuple[dict, dict, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    colour = {r["id"]: r["printed"] for r in data["regions"]}
    number = {r["heawood_number"]: r["id"] for r in data["regions"] if "heawood_number" in r}
    dropped = {frozenset(e) for e in drop}
    adj: dict[str, set[str]] = {v: set() for v in colour}
    for e in data["adjacent"]:
        if frozenset((e["a"], e["b"])) in dropped:
            continue
        adj[e["a"]].add(e["b"])
        adj[e["b"]].add(e["a"])
    return colour, adj, number


def region(adj: dict, col: dict, start: str, c1: str, c2: str) -> set[str]:
    """The connected two-coloured region (Kempe chain) containing ``start``."""
    seen, stack = {start}, [start]
    while stack:
        u = stack.pop()
        for w in adj[u]:
            if col.get(w) in (c1, c2) and w not in seen:
                seen.add(w)
                stack.append(w)
    return seen


def swap(col: dict, part: set[str], c1: str, c2: str) -> dict:
    out = dict(col)
    for v in part:
        out[v] = c2 if col[v] == c1 else c1
    return out


def clashes(adj: dict, col: dict) -> list[list[str]]:
    return sorted(
        sorted((a, b)) for a in adj for b in adj[a] if a < b and col[a] and col[a] == col[b]
    )


def free(adj: dict, col: dict, x: str) -> list[str]:
    return sorted(set("rbyg") - {col[v] for v in adj[x]})


def four_colouring(adj: dict) -> dict | None:
    """Some proper 4-colouring of the whole map, by backtracking (largest degree first)."""
    order = sorted(adj, key=lambda v: -len(adj[v]))
    col: dict[str, str] = {}

    def go(i: int) -> bool:
        if i == len(order):
            return True
        v = order[i]
        for c in "rbyg":
            if all(col.get(w) != c for w in adj[v]):
                col[v] = c
                if go(i + 1):
                    return True
                del col[v]
        return False

    return dict(col) if go(0) else None


def check(path: Path = DATA, drop: list[tuple[str, str]] | None = None) -> dict:
    colour, adj, n = load(path, drop or [])
    x = "X"
    edges = sum(len(s) for s in adj.values()) // 2
    nbrs = sorted(adj[x], key=lambda v: next((k for k, r in n.items() if r == v), 9))
    by = region(adj, colour, n[2], "b", "y")
    bg = region(adj, colour, n[2], "b", "g")
    rg = region(adj, colour, n[1], "r", "g")
    ry = region(adj, colour, n[3], "r", "y")
    after_rg = swap(colour, rg, "r", "g")
    after_ry = swap(colour, ry, "r", "y")
    both = swap(after_rg, ry, "r", "y")
    ry_again = region(adj, after_rg, n[3], "r", "y")
    sequential = swap(after_rg, ry_again, "r", "y")
    whole = four_colouring(adj)
    steps = {
        "printed_colouring_proper": clashes(adj, colour) == [],
        "x_has_five_neighbours_rbrgy": [colour[v] for v in nbrs] == ["r", "b", "r", "g", "y"],
        "two_and_five_same_blue_yellow_region": n[5] in by,
        "two_and_four_same_blue_green_region": n[4] in bg,
        "one_red_green_region_avoids_four": n[4] not in rg,
        "three_red_yellow_region_avoids_five": n[5] not in ry,
        "single_red_green_swap_frees_nothing": free(adj, after_rg, x) == [],
        "single_red_yellow_swap_frees_nothing": free(adj, after_ry, x) == [],
        "both_swaps_from_original_colouring_clash": clashes(adj, both) != [],
        "second_region_recomputed_frees_nothing": free(adj, sequential, x) == [],
        "whole_map_is_four_colourable_anyway": whole is not None,
    }
    ok = all(steps.values())
    return {
        "schema": "p06-kempe-compute/1",
        "regions": len(colour),
        "boundaries": edges,
        "dropped": sorted("-".join(sorted(e)) for e in (drop or [])),
        "x_neighbours_in_heawood_order": nbrs,
        "red_green_region_of_1": sorted(rg),
        "red_yellow_region_of_3": sorted(ry),
        "both_swaps_clash": clashes(adj, both),
        "both_swaps_free": free(adj, both, x),
        "red_yellow_region_of_3_after_first_swap": sorted(ry_again),
        "a_four_colouring_of_the_whole_map": whole,
        "steps": steps,
        "verdict": "kempe_step_fails_as_heawood_says" if ok else "not_as_heawood_says",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kempe_compute")
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--drop", action="append", default=[], metavar="A-B")
    args = parser.parse_args(argv)
    drop = [tuple(d.split("-", 1)) for d in args.drop]
    record = check(args.data, drop)
    print(json.dumps(record, indent=2))
    return 0 if record["verdict"] == "kempe_step_fails_as_heawood_says" else 1


if __name__ == "__main__":
    raise SystemExit(main())

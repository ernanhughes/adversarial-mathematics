# Adversarial Mathematics

Programs, formal proofs, worked examples and recorded runs for ***Adversarial
Mathematics: From First Principles*** by Ernan Hughes
([read it at programmer.ie](https://programmer.ie/books/math/)).

The book asks how we decide what to believe when mathematics can be produced faster
than anyone can read it. It works through eight cases, from Fermat's prime formula to
an AI-written proof whose main theorem was never proved. This repository lets you check
them.

## Start with one program

The programs in `notebooks/math/programs/` need only Python 3.11 or later, or Lean for
the few that end in `.lean`:

```bash
python notebooks/math/programs/02-fermat.py
```

## Check the recorded runs

```bash
pip install -e .
math-engine proof --list
math-engine proof fermat --verify experiments/investigations/n1-fermat/kernel-runs/2026-11-13-approved
```

`--verify` checks that a record is complete and unaltered. It does not repeat the proof.

| Investigation | Chapter | Recorded run, under `experiments/investigations/` | Can be run again here |
| --- | --- | --- | --- |
| `fermat` | 2 | `n1-fermat/kernel-runs/2026-11-13-approved` | yes |
| `abel-f1` | 3 | `n2-abel-f1/kernel-runs/2026-11-13-pinned` | yes |
| `haraux` | 4 | `p03-haraux/runner-runs/2026-11-13-pinned` | no; see `PROVENANCE.md` |
| `wrong-theorem` | 5 | `p04-wrong-theorem/runner-runs/2026-11-13-pinned` | yes |
| `grasshopper` | 6 | `n3-grasshopper/runner-runs/2026-11-13-pinned` | no; see `PROVENANCE.md` |
| `kempe` | 7 | `p06-kempe/runner-runs/2026-11-13-pinned` | yes |
| `simpson` | 8 | `p07-simpson/kernel-runs/2026-11-13-v2-pinned` | yes |
| `gabriel` | 9 | `p08-gabriel/runner-runs/2026-11-13-v2-pinned` | yes |
| `cube-tutorial` | 28 | `t1-cube-tutorial/runner-runs/2026-11-14-pinned` | yes |

Runs that use Lean with Mathlib, or Rocq, need the Docker image described in
`docker/README.md`, which takes about 40 GB to build. It has not yet been built from
this public copy. If you reproduce a run, or fail to, please open an issue. That would
be the most useful thing anyone could tell us.

## What is where

| Folder | Contents |
| --- | --- |
| `notebooks/math/` | a notebook and a short program for each of Chapters 2 to 28 |
| `content/examples/math/` | the same examples as pages |
| `formal/` | the Lean and Rocq statements and proofs |
| `experiments/investigations/` | claim contracts, data and recorded runs |
| `src/`, `docker/` | the runner and its pinned environment |

## Licence

MIT for code and formal proofs; CC BY 4.0 for documentation, notebooks, data and
records. See `LICENSING.md`. The book's text and cover are not included and are not
covered. `PROVENANCE.md` says what was left out, and why.

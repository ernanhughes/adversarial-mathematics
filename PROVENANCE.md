# Provenance

This is a public edition of the private repository where the book was made. It was
assembled by `scripts/build_reproduction_package.py` from commit `6f7f8ed240f551b48e636c4453597bf5f4454bb5`, from an
explicit list of files. Nothing was edited on the way: `MANIFEST.sha256` gives the
hash of every file. The private history is not included, so a commit named in a
recorded run cannot be checked out here. Each run does record the hashes of the files
it used.

## Left out on purpose

| Named in the book | Why it is not here |
| --- | --- |
| Haraux's paper and its reviews; Lau's paper and e-print | not ours to redistribute; get them from the publishers |
| `experiments/investigations/n3-grasshopper/kernel-runs/` | the logs quote statements from an artifact with no licence |
| `experiments/investigations/math-inv-02/` except `reader_events.py` | the working record of an earlier investigation, tied to the papers above |
| `docs/`, `editorial/`, `Claude outputs/` | working notes, reviews and the earlier edition |
| `tests/`, `reports/`, `artifacts/` | the wider project's own test suite and older reports |
| Heawood's plate | the scan is at Göttingen; `scripts/heawood_plate_check.py` has the address |

## What follows from that

- `math-engine proof haraux` and `math-engine proof grasshopper` cannot run here. They
  import the withheld files. Their recorded results are here and can be verified.
- `math-engine` has other commands from the earlier edition. They need files that are
  not here and are kept only so that the package is the one the runs used.
- In the Docker image, `mathenv check NN` also belongs to the earlier edition.

## Status of the evidence

No one outside the project has reproduced these runs. Only the Fermat claim's
correspondence, between the words and the formal statement, has been approved by the
author. Chapter 7 of the book reports a disagreement with MathWorld about one boundary
of Heawood's map. The grasshopper audit used Lean 4.28.0, which predates two repairs
to Lean's kernel in July 2026.

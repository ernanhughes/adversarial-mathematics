# math-env: building the book's proof environment

`math-env` is one Docker image that holds every tool the Math book uses to check a
claim. You build it once from this repository. After that, any chapter can be
re-checked with one command, in the same environment, on any machine that runs
Docker.

This document covers five things:

- how to build it;
- how to confirm the build is good;
- how to run the checks and read the results;
- what today's baseline looks like;
- how to change or publish the environment.

```text
docker/
  Dockerfile               the image (multi-stage; every pin explicit)
  Dockerfile.dockerignore  what the build context leaves out
  tools.lock.json          every pinned version and digest, with where it came from
  chapter-checks.json      what `mathenv check NN` runs for each of the 30 chapters
  mathenv                  the entrypoint inside the image
  mathenv_check.py         runs and records checks; reports tool versions
scripts/check_docker_environment.py   fails if the pins or the chapter list drift
scripts/compare_math01_rerun.py       compares a MATH01 re-run with the accepted report
tests/test_docker_environment.py      runs the drift check in the normal test suite
```

## 1. What is inside

| Tool | Version | Where it comes from |
| --- | --- | --- |
| Base OS, opam, Rocq | Debian 12, Rocq 9.0.1 | `rocq/rocq-prover:9.0.1`, pinned by the digest recorded in Chapter 12 |
| Python, SymPy, Z3, Pydantic, pytest, ruff | Python 3.13; packages from `uv.lock` | uv 0.9.8, `uv sync --locked --all-groups` |
| Lean 4 + Mathlib | Lean 4.35.0; Mathlib `56a00585…` | elan; Mathlib build cache from `formal/lean/lake-manifest.json` |
| Isabelle/HOL | Isabelle2026, HOL heap prebuilt | copied from `makarius/isabelle`, pinned by the digest recorded in MATH-AP-00 and Chapter 13 |
| SageMath | 10.9 | conda-forge (Miniforge), in its own prefix `/opt/sage` |
| P8 toolchain | Lean 4.34.1, `leanprover/comparator` `ca04cfc7…`, `lean4export` v4.34.0 (compiled with Lean 4.34.1), landrun 0.1.17 | pins from `experiments/external/oai-cannon/p8.plan.json` |
| P8 external project | `oai-math-revised` `adc7f124…`, `lean/` only, Mathlib cache fetched | sparse clone; the solution is **not** prebuilt, because building it is the recorded P8 step |
| The book | the commit you built from | the build context, copied to `/opt/book` with its `.git` |

**Isabelle and Sage are off `PATH` by default.** The accepted MATH01 runs had
neither tool installed. A re-run that suddenly found them would not be reproducing
those runs. A check that needs one of them gets only that tool's directory added to
`PATH`.

**From AlphaProof Code, only `comparator` is included.** It is the checker that
AlphaProof Code's gatekeeper uses, and the book uses it in Chapter 28.
AlphaProof Code's agents and models are not publicly released.

**The image holds no credentials.** The project's own AI proposer code is in the
image, but it needs model credentials. Pass them at run time with `docker run -e`
if you need them.

## 2. Before you build

- Docker Desktop (Windows, macOS) or Docker Engine (Linux), with BuildKit. Any
  current Docker includes it.
- About 40 GB free disk while building. The finished image is smaller, but
  layers are unpacked during export.
- Network access to Docker Hub, GitHub, `ghcr.io`, `conda.anaconda.org` and the
  Lean/Mathlib cache servers.
- A **clean checkout**. `git status` should show no changes to tracked files. The
  image copies the working tree as it is. Uncommitted edits end up inside it, and
  the image then records `book_tracked_files_modified: true`. That is honest, but
  nobody else can reproduce it.
- The image is `linux/amd64`.

## 3. Build

From the repository root:

```bash
docker build -f docker/Dockerfile -t math-env \
  --build-arg BOOK_COMMIT=$(git rev-parse HEAD) .
```

In PowerShell, use the same command on one line. `$(git rev-parse HEAD)` works
as written. Do not leave off the final `.`, which is the build context (the
repository root). Without it, Docker stops with `requires 1 argument`.

To keep a build log you can share:

```powershell
docker build --progress=plain -f docker/Dockerfile -t math-env --build-arg BOOK_COMMIT=$(git rev-parse HEAD) . 2>&1 | Tee-Object build.log
```

**How long it takes.** These times were measured on Windows, with Docker Desktop on
WSL2, on 2026-11-12. The first build took about 37 minutes, about 11 of which was
exporting the image. The slowest steps were:

- the P8 external project and its Mathlib cache: about 6–7 minutes;
- SageMath: about 3–4 minutes;
- comparator and lean4export: about 3 minutes;
- elan and the Lean toolchains: about 3 minutes;
- the book's Mathlib cache: about 2–3 minutes.

When Docker reuses the cached tool layers, a rebuild after editing the book takes
minutes. A rebuild where Docker had dropped some of those layers took about 22
minutes.

**What the build does, in order.** Each step is one layer, so a change re-runs
only the steps after it:

1. Pulls the pinned Rocq base image, and the pinned Isabelle image to copy
   from.
2. Builds landrun with Go, in a throwaway stage.
3. Installs uv, elan, Lean 4.35.0 and 4.34.1, and Python 3.13.
4. Builds comparator, with its own toolchain, and lean4export, with the P8
   toolchain. lean4export reads compiled `.olean` files, so it has to be compiled
   by the same Lean that wrote them.
5. Sparse-clones the P8 external project and fetches its Mathlib cache.
6. Installs SageMath 10.9 from conda-forge.
7. Fetches the Mathlib cache for the book's own Lean files.
8. Installs the locked Python dependencies, then copies the book and installs
   the project.
9. Installs `mathenv`, and records the tool versions in
   `/opt/mathenv/build-info.json`.

## 4. Confirm the build

```bash
docker run --rm math-env selftest
```

Every line should start with `ok`:

```text
ok   python packages  ok
ok   lean + mathlib
ok   rocq             ok
ok   isabelle         Isabelle2026
ok   sage             2 * 1013
ok   comparator
ok   lean4export
ok   landrun          landrun version 0.1.17
```

Then record what you built:

```bash
docker image inspect math-env --format '{{.Id}}'
docker run --rm math-env info > math-env-info.json
```

`info` prints the following:

- the book commit;
- whether tracked files were modified;
- the hash of the book snapshot;
- the hashes of `tools.lock.json` and `chapter-checks.json`;
- the version string each tool actually reports.

Keep this file alongside any results you report.

## 5. Run the checks

```bash
mkdir out
docker run --rm -v "$PWD/out:/out" math-env check all       # every chapter
docker run --rm -v "$PWD/out:/out" math-env check 20        # one chapter
docker run --rm math-env list                               # what each chapter runs
docker run --rm -it math-env                                # a shell in a fresh copy
```

In PowerShell, write the mount as `-v "${PWD}/out:/out"`.

How a run works:

- **Every chapter runs in its own fresh copy of the book** in `/workspace`. One
  chapter's outputs cannot affect the next.
- **The default source is the snapshot inside the image.** To check your current
  working tree instead, mount it read-only at `/source` with
  `-v "$PWD:/source:ro"`. The copy is made before anything runs, so a check can
  never change your repository or the accepted evidence.
- **With `/out` mounted, you get:**
  - `out/run.log`: everything the run printed, headed by the image's tool
    versions. This is the file to share.
  - `out/selftest.log`: the same, for `selftest`.
  - `out/chapter-NN/result.json`: for each check, its exit code, any expected
    output lines that were missing, its duration and log hash, the source commit,
    and the image's recorded versions.
  - `out/chapter-NN/<check>.log`: one log per check.
  - `out/chapter-NN/ci/`: the chapter's own pipeline logs and reports from
    `.ci/`. A failing pipeline explains itself here, for example with the
    comparator's stdout and stderr.
- **To skip steps that need the network** (only P8 acquisition), set
  `-e MATHENV_OFFLINE=1`.
- `check all` takes roughly half an hour. Chapter 28 alone takes about 13
  minutes, because it builds an external Lean solution.

## 6. What a good run looks like

A chapter check re-runs the commands the chapter itself gives (its *Try it
yourself* section and evidence record). It compares their exit codes, and, where
the chapter prints them, their expected output lines.

**A pass** means those commands still behave as the chapter says, in this
environment. It is not a new accepted `EvidenceResult`, and it does not change any
claim's status.

**A failure** is a finding about the chapter, the code or the environment, and it
needs a look.

Chapters 8 and 29 re-run MATH01 into `.ci/math01-rerun`. They never re-run it
over `artifacts/math01`, the accepted report. Instead they compare the re-run
with the accepted report claim by claim:

```text
same  incorrect-transform-preserves-interval@1.0.0  acd1fd6ee8c17a89  refuted_by_valid_counterexample
same  lorentz-gamma-relation-1d@1.0.0  bb601c71a98a5ad9  formally_verified
same  lorentz-interval-invariance-1d-algebraic@1.0.0  5493a872385fddc2  formally_verified
same  lorentz-interval-invariance-1d-physical@1.0.0  acf0193ab4b17e25  computation_verified_within_stated_domain
rerun matches the accepted report
```

A re-run is never byte-identical, because the report records when and where it
ran. What must match is its conclusions: the same claims, at the same versions and
fingerprints, with the same statuses.

### Baseline: 2026-11-12

Windows, Docker Desktop on WSL2, image built from `4ef56c3`: **29 of 30 chapters
pass.**

- Every Lean, Rocq, Isabelle (including the Nitpick countermodel), SageMath and
  Z3/SymPy check behaves as the book says. So do the P5–P8 pipelines.
- Both MATH01 re-runs match the accepted report.
- Chapter 28 reproduces the P8 qualification in full:
  - the external solution is kernel-accepted;
  - the axioms are only `propext`, `Quot.sound` and `Classical.choice`;
  - comparator accepts;
  - the consistency check reports `ok: true` against the plan.

The first full run had 28 of 30 pass. Chapter 28 was the extra failure, and it
was an environment problem, now fixed. The comparator stopped while exporting the
challenge, with `failed to read file '…/CannonGeometricAction.olean', incompatible
header`. lean4export had been compiled with Lean 4.34.0, as its repository names,
but the project's `.olean` files are written by Lean 4.34.1. The image now
compiles lean4export with 4.34.1. The P8 evidence record pins lean4export v4.34.0
but does not say which Lean compiled it. This run shows it must have been 4.34.1.

The one remaining failure is Chapter 8, and it is a repository problem, not the
environment:

- **`test-suite`.** The suite had 34 failures and 40 errors, from two causes:
  - Two committed files still point at `book/chapters/math/20-chapter.md`, which
    no longer exists:
    - `experiments/relativity/notebooks/math01.manuscript-reference.json`
    - `scripts/generate_math_book_dev02_contracts.py`

    The manuscript now lives in `content/books/math/`. The manuscript reference
    is pinned evidence, so fixing it needs a deliberate new version.
  - Tests read `.ci/` outputs from earlier pipeline runs (the P6 bundle, P10A
    data), so they cannot pass on a fresh checkout.
- **`lint`.** `ruff check .` reports 233 existing findings, mostly in
  `scripts/build_math_diagrams.py`.

Update this baseline whenever the image or the book changes.

## 7. Changing the environment

Adding or upgrading a tool is a versioned change, made like a new claim version:

1. Change the `ARG` in `docker/Dockerfile`, and the matching entry in
   `docker/tools.lock.json` with its provenance.
2. Add or change the chapter's entry in `docker/chapter-checks.json`.
3. Run `uv run python scripts/check_docker_environment.py`. It fails if any of
   these drift apart:
   - a Dockerfile pin and the lock file;
   - the Lean toolchain;
   - the Mathlib revision;
   - the P8 plan;
   - the chapter list and the manuscript.
4. Rebuild, run `selftest` and the affected chapters, and record the new image
   ID and `info` output.

Evidence produced in an older environment stays bound to it. It does not carry
over to a new image silently, just as evidence for a claim at 1.0.0 does not carry
over to 1.1.0.

## 8. Publishing the image (optional; not done yet)

Anyone can build the image from this repository, so publishing it is a
convenience, not a requirement. To publish:

1. Commit and push the book first, and build from that clean commit. The image's
   recorded commit must be one others can check out.
2. Decide on visibility. The image contains the whole repository, including
   `.git` history, and the bundled tools. That includes GPL-licensed software
   (SageMath), which is redistributed in binary form, with its sources public
   upstream.
3. Push to GitHub's registry. The image already carries the
   `org.opencontainers.image.source` label that links it to the repository.

```powershell
$env:CR_PAT | docker login ghcr.io -u ernanhughes --password-stdin   # token with write:packages
$c = git rev-parse --short HEAD
docker tag math-env ghcr.io/ernanhughes/math-env:$c
docker push ghcr.io/ernanhughes/math-env:$c
```

Point readers at the commit tag or the pushed digest, never at `latest`. Then
everyone gets exactly the environment the book was checked in:

```bash
docker run --rm ghcr.io/ernanhughes/math-env:<commit> check 20
```

## 9. Known limits

- **Not every step's version is fixed in advance.** Every tool is pinned to an
  exact version or digest. Four steps still take whatever version is current at
  build time:
  - the elan installer script;
  - the Miniforge installer;
  - Debian package updates;
  - conda's dependency solve for `sage=10.9`.

  `mathenv info` records what was actually installed.
- **SageMath is a different build.** It is a conda-forge build of 10.9, not the
  `sagemath/sagemath:10.9` image Chapter 14 used.
- **landrun is best-effort.** Inside Docker it may get less Landlock support than
  on a bare WSL kernel. The P8 log records what it actually got.
- **If the Isabelle digest stops resolving**, use `makarius/isabelle:Isabelle2026`
  and record the new digest in `tools.lock.json`.

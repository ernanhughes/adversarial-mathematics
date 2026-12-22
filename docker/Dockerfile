# syntax=docker/dockerfile:1.7
#
# math-env: the redistributable proof environment for the Math book.
#
# Build once, from the repository root:
#
#   docker build -f docker/Dockerfile -t math-env .
#
# Then re-check any chapter:
#
#   docker run --rm math-env check 20
#   docker run --rm -it math-env            # interactive shell
#
# Every pin below is also recorded in docker/tools.lock.json, and
# scripts/check_docker_environment.py fails if the two disagree.
# See docker/README.md and Chapter 1 for what the environment is for.

ARG ROCQ_IMAGE=rocq/rocq-prover:9.0.1@sha256:3ed9c46fa02e9fd7748a959abebb11b36f8818d10738dcc93edc67354c313ce2
ARG ISABELLE_IMAGE=makarius/isabelle@sha256:d6e7b8995f30a7e33172b750a1db9f5d46d39d8dcd59303c2390df4fdd5dae93
ARG GO_IMAGE=golang:1.24-bookworm
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.9.8

# ---------------------------------------------------------------------------
# Isabelle2026: copied whole from the image the book already used (Chapter 13).
# The distribution is self-contained and relocatable; its HOL heap is prebuilt.
FROM ${ISABELLE_IMAGE} AS isabelle

# ---------------------------------------------------------------------------
# landrun: the best-effort Landlock sandbox the P8 pipeline records.
FROM ${GO_IMAGE} AS landrun
ARG LANDRUN_VERSION=0.1.17
RUN GOBIN=/out go install github.com/zouuup/landrun/cmd/landrun@v${LANDRUN_VERSION}

# ---------------------------------------------------------------------------
FROM ${UV_IMAGE} AS uv

# ---------------------------------------------------------------------------
# The environment itself. Rocq 9.0.1 and opam come from the base image.
FROM ${ROCQ_IMAGE} AS math-env
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

ARG PYTHON_VERSION=3.13
ARG LEAN_TOOLCHAIN=leanprover/lean4:v4.35.0
ARG P8_LEAN_TOOLCHAIN=leanprover/lean4:v4.34.1
ARG COMPARATOR_COMMIT=ca04cfc72b550331658ec314bf47685281bfd4bf
ARG LEAN4EXPORT_COMMIT=076e8e57707e813375e8f9da8bf989799ace9680
ARG OAI_COMMIT=adc7f1241b42e322a6451854ab7e4b4c146bf78a
ARG SAGE_VERSION=10.9
ARG SAGE_PYTHON=3.13
ARG WITH_P8_EXTERNAL=1

USER root
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates curl git xz-utils zstd bzip2 \
      libfontconfig1 libfreetype6 libxrender1 libxtst6 libxi6 \
 && rm -rf /var/lib/apt/lists/* \
 && mkdir -p /opt/elan /opt/uv-python /opt/uv-cache /opt/venv /opt/mathlib \
             /opt/p8/bin /opt/conda /opt/sage /opt/book /opt/mathenv /workspace \
 && chown -R rocq:rocq /opt/elan /opt/uv-python /opt/uv-cache /opt/venv /opt/mathlib \
             /opt/p8 /opt/conda /opt/sage /opt/book /opt/mathenv /workspace

COPY --from=uv /uv /uvx /usr/local/bin/
COPY --from=landrun /out/landrun /opt/p8/bin/landrun
COPY --from=isabelle --chown=rocq:rocq /home/isabelle/Isabelle /opt/isabelle

ENV ELAN_HOME=/opt/elan \
    UV_PYTHON=${PYTHON_VERSION} \
    UV_PYTHON_INSTALL_DIR=/opt/uv-python \
    UV_PYTHON_PREFERENCE=only-managed \
    UV_CACHE_DIR=/opt/uv-cache \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    LAKE_RESTORE_ARTIFACTS=true \
    MATHENV_HOME=/opt/mathenv \
    PATH=/opt/elan/bin:/opt/p8/bin:${PATH}

USER rocq

# --- Lean: elan with the book's toolchain and the P8 toolchain --------------
RUN curl -sSfL https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh \
      | sh -s -- -y --no-modify-path --default-toolchain "${LEAN_TOOLCHAIN}" \
 && elan toolchain install "${P8_LEAN_TOOLCHAIN}" \
 && ln -s "/opt/elan/toolchains/$(echo "${P8_LEAN_TOOLCHAIN}" | sed 's#/#--#; s#:#---#')/bin/lake" /opt/p8/bin/lake-p8 \
 && ln -s "/opt/elan/toolchains/$(echo "${P8_LEAN_TOOLCHAIN}" | sed 's#/#--#; s#:#---#')/bin/lean" /opt/p8/bin/lean-p8 \
 && lean --version && /opt/p8/bin/lean-p8 --version

# --- Python 3.13, managed by uv ----------------------------------------------
RUN uv python install "${PYTHON_VERSION}"

# --- P8 external tools: comparator, lean4export (AlphaProof Code's checker) --
# comparator builds with its own lean-toolchain. lean4export reads .olean files,
# whose header must match the Lean that wrote them, so it is built with the P8
# project's toolchain (4.34.1), not the v4.34.0 named in its repository.
RUN git init -q /opt/p8/comparator \
 && git -C /opt/p8/comparator fetch -q --depth 1 https://github.com/leanprover/comparator "${COMPARATOR_COMMIT}" \
 && git -C /opt/p8/comparator checkout -q FETCH_HEAD \
 && cd /opt/p8/comparator && lake build \
 && ln -s /opt/p8/comparator/.lake/build/bin/comparator /opt/p8/bin/comparator \
 && git init -q /opt/p8/lean4export \
 && git -C /opt/p8/lean4export fetch -q --depth 1 https://github.com/leanprover/lean4export "${LEAN4EXPORT_COMMIT}" \
 && git -C /opt/p8/lean4export checkout -q FETCH_HEAD \
 && echo "${P8_LEAN_TOOLCHAIN}" > /opt/p8/lean4export/lean-toolchain \
 && cd /opt/p8/lean4export && lake build \
 && ln -s /opt/p8/lean4export/.lake/build/bin/lean4export /opt/p8/bin/lean4export

# --- P8 external project: only its lean/ tree, at the pinned commit ----------
# The solution is NOT prebuilt here: building it is the recorded P8 execution.
RUN if [ "${WITH_P8_EXTERNAL}" = "1" ]; then \
      git init -q /opt/p8/oai \
   && git -C /opt/p8/oai sparse-checkout set lean \
   && git -C /opt/p8/oai fetch -q --depth 1 --filter=blob:none \
        https://github.com/mathcommunity/oai-math-revised "${OAI_COMMIT}" \
   && git -C /opt/p8/oai checkout -q FETCH_HEAD \
   && cd /opt/p8/oai/lean && lake exe cache get ; \
    fi

# --- SageMath 10.9 from conda-forge, in its own prefix ------------------------
RUN arch="$(uname -m)" \
 && curl -fsSL -o /tmp/miniforge.sh \
      "https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-Linux-${arch}.sh" \
 && bash /tmp/miniforge.sh -b -u -p /opt/conda \
 && rm /tmp/miniforge.sh \
 && /opt/conda/bin/conda create -y -q -p /opt/sage --override-channels -c conda-forge \
      "sage=${SAGE_VERSION}" "python=${SAGE_PYTHON}" \
 && /opt/conda/bin/conda clean -afy \
 && /opt/sage/bin/sage --version

# --- Mathlib for the book's Lean files (cache only, no lake update) ----------
COPY --chown=rocq:rocq formal/lean/lakefile.lean formal/lean/lake-manifest.json formal/lean/lean-toolchain /opt/mathlib/
RUN cd /opt/mathlib && lake exe cache get

# --- Locked Python dependencies -----------------------------------------------
COPY --chown=rocq:rocq pyproject.toml uv.lock /opt/book/
RUN cd /opt/book && uv sync --locked --all-groups --no-install-project

# --- The book snapshot this image was built from -----------------------------
COPY --chown=rocq:rocq . /opt/book/
RUN cd /opt/book && uv sync --locked --all-groups \
 && ln -s /opt/mathlib/.lake /opt/book/formal/lean/.lake \
 && find . \( -path ./.git -o -path ./formal/lean/.lake \) -prune -o -type f -print0 | LC_ALL=C sort -z \
      | xargs -0 sha256sum > /opt/mathenv/snapshot.sha256

# --- The mathenv driver ---------------------------------------------------------
COPY --chown=rocq:rocq docker/mathenv docker/mathenv_check.py docker/chapter-checks.json docker/tools.lock.json /opt/mathenv/
USER root
RUN chmod 0755 /opt/mathenv/mathenv && ln -s /opt/mathenv/mathenv /usr/local/bin/mathenv
USER rocq
# Isabelle and Sage stay off PATH by default, as they were in the accepted runs;
# a check that needs one gets only that tool's directory prepended.
RUN mkdir -p /opt/mathenv/bin-isabelle /opt/mathenv/bin-sage \
 && ln -s /opt/isabelle/bin/isabelle /opt/mathenv/bin-isabelle/isabelle \
 && ln -s /opt/sage/bin/sage /opt/mathenv/bin-sage/sage

# The snapshot's commit comes from its own .git; BOOK_COMMIT only labels the image.
ARG BOOK_COMMIT=unknown
ARG BUILD_DATE=unknown
RUN git config --global --add safe.directory '*' \
 && opam exec -- mathenv info --record > /opt/mathenv/build-info.json

LABEL org.opencontainers.image.title="math-env" \
      org.opencontainers.image.description="Proof environment for the Math book: Python 3.13 + SymPy/Z3, Lean 4.35.0 + Mathlib, Rocq 9.0.1, Isabelle2026, SageMath 10.9, and the P8 comparator toolchain." \
      org.opencontainers.image.source="https://github.com/ernanhughes/math" \
      org.opencontainers.image.revision="${BOOK_COMMIT}" \
      org.opencontainers.image.created="${BUILD_DATE}"

WORKDIR /workspace
ENTRYPOINT ["opam", "exec", "--", "mathenv"]
CMD ["shell"]

# N3-GRASSHOPPER-00: an isolated, pinned Lean 4.28 + Mathlib environment for
# auditing the Lau (2026) Grasshopper artifact. It is separate from math-env:
# building or running it changes nothing in the math-env image or its evidence.
#
#   docker build -t grasshopper-env:4.28.0 docker/grasshopper      (needs network)
#
# Pins: Lean leanprover/lean4:v4.28.0 and Mathlib commit 8f9d9cff…, the exact
# revision in the artifact's own lake-manifest.json. The artifact itself is not
# copied into the image; the audit reads it from the pinned e-print at run time.
FROM ubuntu:24.04
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl git python3 \
 && rm -rf /var/lib/apt/lists/*
RUN useradd -m -s /bin/bash audit
USER audit
WORKDIR /home/audit
RUN curl -sSfL https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh -o elan-init.sh \
 && sh elan-init.sh -y --default-toolchain none \
 && rm elan-init.sh
ENV PATH=/home/audit/.elan/bin:$PATH
COPY --chown=audit:audit env/ /home/audit/env/
RUN cd /home/audit/env \
 && lake exe cache get \
 && lake build \
 && lean --version > /home/audit/env/BUILD-LEAN-VERSION \
 && sha256sum lake-manifest.json > /home/audit/env/BUILD-MANIFEST.sha256
WORKDIR /home/audit/env

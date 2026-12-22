import Lake
open Lake DSL

package «adversarial-math-formal»

require mathlib from git
  "https://github.com/leanprover-community/mathlib4.git" @ "v4.35.0"

@[default_target]
lean_lib AdversarialMath where
  srcDir := "."
  roots := #[
    `LorentzInterval,
    `GammaBridge,
    `AlgebraicInterface,
    `BridgeInterface,
    `PhysicalComposition
  ]

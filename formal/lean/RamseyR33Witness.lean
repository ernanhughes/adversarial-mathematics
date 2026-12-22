/-
Elementary Ramsey base case: the 5-vertex lower-bound witness for R(3,3) = 6.

This file proves the *lower bound half* (R(3,3) > 5) by exhibiting the standard
red 5-cycle coloring of K5 with no monochromatic triangle, checked by `decide`.
It does NOT prove the upper bound (every red/blue coloring of K6 has a
monochromatic triangle); that exhaustive 2^15 check is done in Python
(`src/math_engine/proofs/ramsey_r33_compute.py`) and reported as computation
evidence, not as a kernel theorem. The advanced multicolor asymptotic bound
`ErdosProblems.MulticolourTriangleRamsey.erdos_problem_183_explicit` is a
separate OpenAI artifact and is not imported or claimed here.

No sorry. Core Lean only (no Mathlib).
-/

/-- Red edges of the 5-cycle witness on vertices 0..4 (each undirected pair once). -/
def isRed (a b : Nat) : Bool :=
  match a, b with
  | 0, 1 => true | 1, 0 => true
  | 1, 2 => true | 2, 1 => true
  | 2, 3 => true | 3, 2 => true
  | 3, 4 => true | 4, 3 => true
  | 4, 0 => true | 0, 4 => true
  | _, _ => false

/-- A triple of vertices is monochromatic when all three pairwise colors agree. -/
def isMono (a b d : Nat) : Bool :=
  (isRed a b == isRed a d) && (isRed a b == isRed b d)

/-- No triple of distinct vertices of `Fin 5` is monochromatic (all checked). -/
theorem witness_no_mono_triangle :
    ∀ a b d : Fin 5, a ≠ b → a ≠ d → b ≠ d → isMono a.val b.val d.val = false := by
  decide

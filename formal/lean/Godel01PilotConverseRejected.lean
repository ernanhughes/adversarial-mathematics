/-!
# GÖDEL-01-PILOT-01 negative control (expected kernel failure)

Project-authored. Wrong-definition control: the converse
`(A → B) → (B → A)` is false in general. The proof attempt must fail.
This file must NOT compile.
-/

namespace Godel01PilotConverseRejected

theorem converse_rejected (A B : Prop) (h : A → B) (hb : B) : A :=
  h hb

end Godel01PilotConverseRejected

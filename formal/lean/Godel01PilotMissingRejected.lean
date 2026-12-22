/-!
# GÖDEL-01-PILOT-01 negative control (expected kernel failure)

Project-authored. Missing-premise control: tries to produce `B` from only `A`.
The kernel must reject it. This file must NOT compile.
-/

namespace Godel01PilotRejected

theorem missing_premise_rejected (A B : Prop) (ha : A) : B :=
  ha

end Godel01PilotRejected

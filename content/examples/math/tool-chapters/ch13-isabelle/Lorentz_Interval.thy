theory Lorentz_Interval
  imports Complex_Main
begin

text \<open>
  Algebraic Lorentz interval invariance in 1+1 dimensions. The gamma relation
  is an explicit assumption, not a derivation from the physical square-root
  definition.
\<close>

theorem lorentz_interval_invariant_algebraic:
  fixes t x v gamma :: real
  assumes hgamma: "gamma^2 * (1 - v^2) = 1"
  shows "(gamma * (t - v*x))^2 - (gamma * (x - v*t))^2 = t^2 - x^2"
proof -
  have "(gamma * (t - v*x))^2 - (gamma * (x - v*t))^2 =
      (gamma^2 * (1 - v^2)) * (t^2 - x^2)"
    by (simp add: algebra_simps power2_eq_square)
  also have "... = t^2 - x^2"
    using hgamma by simp
  finally show ?thesis .
qed

end

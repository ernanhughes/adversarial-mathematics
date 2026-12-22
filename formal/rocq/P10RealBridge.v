(** P10-B concrete real-number bridge certificate (Rocq).

    This module proves that the concrete Rocq/Stdlib real numbers instantiate
    the frozen P10-B ordered-field and square-root contracts, and binds the
    existing historical gamma-bridge and physical-composition theorems to those
    contracts.

    It does not establish model equivalence between Rocq `R` and Lean `ℝ`. The
    relation slot remains mapped, not identified, and completeness/Archimedean
    properties are explicitly excluded from the contract. *)

From Stdlib Require Import Reals.
From Stdlib Require Import Cring.
From Stdlib Require Import Lra.
Require Import LorentzInterval.
Require Import GammaBridge.
Require Import BridgeInterface.
Require Import PhysicalComposition.

Open Scope R_scope.

Section P10BBridge.

(** Concrete carrier witness: Rocq real numbers are associative for addition. *)
Theorem p10b_real_add_assoc (x y z : R) : (x + y) + z = x + (y + z).
Proof. intros. ring. Qed.

(** Additive commutativity on `R`. *)
Theorem p10b_real_add_comm (x y : R) : x + y = y + x.
Proof. intros. ring. Qed.

(** Additive right identity on `R`. *)
Theorem p10b_real_add_zero (x : R) : x + 0 = x.
Proof. intros. ring. Qed.

(** Additive right inverse on `R`. *)
Theorem p10b_real_add_neg (x : R) : x + -x = 0.
Proof. intros. ring. Qed.

(** Multiplicative associativity on `R`. *)
Theorem p10b_real_mul_assoc (x y z : R) : (x * y) * z = x * (y * z).
Proof. intros. ring. Qed.

(** Multiplicative commutativity on `R`. *)
Theorem p10b_real_mul_comm (x y : R) : x * y = y * x.
Proof. intros. ring. Qed.

(** Multiplicative right identity on `R`. *)
Theorem p10b_real_mul_one (x : R) : x * 1 = x.
Proof. intros. ring. Qed.

(** Multiplication by zero on `R`. *)
Theorem p10b_real_mul_zero (x : R) : x * 0 = 0.
Proof. intros. ring. Qed.

(** Distributivity on `R`. *)
Theorem p10b_real_distrib (x y z : R) : x * (y + z) = x * y + x * z.
Proof. intros. ring. Qed.

(** Subtraction is addition of a negation on `R`. *)
Theorem p10b_real_sub_def (x y : R) : x - y = x + -y.
Proof. intros. ring. Qed.

(** Absolute-value strict bound characterization on `R`. *)
Theorem p10b_real_abs_lt_equiv (v : R) : Rabs v < 1 <-> -1 < v /\ v < 1.
Proof.
  intros. split.
  - intro H. destruct (Rabs_def2 _ _ H) as [H1 H2]. split.
    + exact H2.
    + exact H1.
  - intros [H1 H2]. apply Rabs_def1.
    + exact H2.
    + exact H1.
Qed.

(** Absolute value is nonnegative on `R`. *)
Theorem p10b_real_abs_nonneg (x : R) : 0 <= Rabs x.
Proof. intros. apply Rabs_pos. Qed.

(** Positivity of `1 - v * v` from a strict velocity bound on `R`. *)
Theorem p10b_real_one_sub_sq_pos (v : R) : -1 < v -> v < 1 -> 0 < 1 - v * v.
Proof. intros H1 H2. nra. Qed.

(** Square root is nonnegative on `R`. *)
Theorem p10b_real_sqrt_nonneg (x : R) : 0 <= sqrt x.
Proof. intros. apply sqrt_pos. Qed.

(** Square law for square root on nonnegative inputs on `R`. *)
Theorem p10b_real_sqrt_sq (x : R) : 0 <= x -> sqrt x * sqrt x = x.
Proof. intros H. apply sqrt_sqrt. exact H. Qed.

(** Square root of a positive number is nonzero on `R`. *)
Theorem p10b_real_sqrt_ne_zero (x : R) : 0 < x -> sqrt x <> 0.
Proof.
  intros H. apply Rgt_not_eq. apply sqrt_lt_R0. exact H.
Qed.

(** Division distributes over multiplication on `R`. *)
Theorem p10b_real_div_mul_mul (a b c d : R) :
  (a / c) * (b / d) = (a * b) / (c * d).
Proof. intros. unfold Rdiv. rewrite Rinv_mult. ring. Qed.

(** Division cancellation on `R` under an explicit nonzero hypothesis. *)
Theorem p10b_real_div_mul_cancel (a c : R) : c <> 0 -> (a / c) * c = a.
Proof. intros H. unfold Rdiv. rewrite Rmult_assoc. rewrite Rinv_l by exact H. rewrite Rmult_1_r. reflexivity. Qed.

(** Power normalization used by the shared contract on `R`. *)
Theorem p10b_real_pow_two (a : R) : a ^ 2 = a * a.
Proof. intros. simpl. ring. Qed.

(** The concrete gamma bridge holds on `R` via the historical theorem. *)
Theorem p10b_real_gamma_bridge_holds (v gamma : R) :
  Rabs v < 1 ->
  gamma = 1 / sqrt (1 - v ^ 2) ->
  gamma ^ 2 * (1 - v ^ 2) = 1.
Proof. intros Hv Hgamma. apply gamma_relation_of_definition; assumption. Qed.

(** The concrete physical composition holds on `R` via the historical theorem. *)
Theorem p10b_real_physical_holds (t x v gamma : R) :
  Rabs v < 1 ->
  gamma = 1 / sqrt (1 - v ^ 2) ->
  (gamma * (t - v * x)) ^ 2 - (gamma * (x - v * t)) ^ 2 = t ^ 2 - x ^ 2.
Proof. intros Hv Hgamma_def. apply lorentz_interval_invariant_physical; assumption. Qed.

End P10BBridge.

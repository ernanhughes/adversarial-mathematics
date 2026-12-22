(** P10-A checked shared commutative-ring certificate.

    This module proves the shared canonical proposition and its local
    equivalence to the existing abstract interface theorem. It does not
    establish concrete Rocq real-number model equivalence. *)

From Stdlib Require Import Cring.
Require Import AlgebraicInterface.
Require Import P10ACanonical.

Section P10ACertificate.
Context {A : Type} `{Rr : Ring A}.

(** The existing interface proposition, written with setoid equality. *)
Definition p10a_interface_prop (t x v gamma : A) : Prop :=
  gamma * gamma * (1 - v * v) == 1 ->
  (gamma * (t - v * x)) * (gamma * (t - v * x)) -
      (gamma * (x - v * t)) * (gamma * (x - v * t)) == t * t - x * x.

(** The canonical proposition is locally equivalent to the interface proposition. *)
Theorem p10a_canonical_iff_interface (Hc : Cring (Rr:=Rr)) (t x v gamma : A) :
  p10a_canonical_prop (p10a_ops_of_ring) t x v gamma <->
  p10a_interface_prop t x v gamma.
Proof.
  intros. unfold p10a_canonical_prop, p10a_ops_of_ring, p10a_interface_prop.
  simpl. reflexivity.
Qed.

(** The kernel-checked Rocq interpretation of the canonical proposition. *)
Theorem p10a_canonical_holds (Hc : Cring (Rr:=Rr)) (t x v gamma : A) :
  p10a_canonical_prop (p10a_ops_of_ring) t x v gamma.
Proof.
  intros. unfold p10a_canonical_prop, p10a_ops_of_ring.
  simpl. intro Hgamma.
  exact (lorentz_interval_invariant_cring (Rr:=Rr) Hc t x v gamma Hgamma).
Qed.

(** Commutative-ring law witness: addition commutes. *)
Theorem p10a_add_comm_witness (Hc : Cring (Rr:=Rr)) (x y : A) :
  x + y == y + x.
Proof. intros. cring. Qed.

(** Commutative-ring law witness: multiplication commutes. *)
Theorem p10a_mul_comm_witness (Hc : Cring (Rr:=Rr)) (x y : A) :
  x * y == y * x.
Proof. intros. cring. Qed.

(** Commutative-ring law witness: addition associates. *)
Theorem p10a_add_assoc_witness (Hc : Cring (Rr:=Rr)) (x y z : A) :
  (x + y) + z == x + (y + z).
Proof. intros. cring. Qed.

(** Commutative-ring law witness: zero is a right additive identity. *)
Theorem p10a_add_zero_witness (Hc : Cring (Rr:=Rr)) (x : A) :
  x + 0 == x.
Proof. intros. cring. Qed.

(** Commutative-ring law witness: additive inverses cancel on the right. *)
Theorem p10a_add_neg_witness (Hc : Cring (Rr:=Rr)) (x : A) :
  x + -x == 0.
Proof. intros. cring. Qed.

(** Commutative-ring law witness: one is a right multiplicative identity. *)
Theorem p10a_mul_one_witness (Hc : Cring (Rr:=Rr)) (x : A) :
  x * 1 == x.
Proof. intros. cring. Qed.

(** Commutative-ring law witness: multiplication by zero. *)
Theorem p10a_mul_zero_witness (Hc : Cring (Rr:=Rr)) (x : A) :
  x * 0 == 0.
Proof. intros. cring. Qed.

(** Commutative-ring law witness: subtraction is addition of a negation. *)
Theorem p10a_sub_def_witness (Hc : Cring (Rr:=Rr)) (x y : A) :
  x - y == x + -y.
Proof. intros. cring. Qed.

(** Commutative-ring law witness: multiplication associates. *)
Theorem p10a_mul_assoc_witness (Hc : Cring (Rr:=Rr)) (x y z : A) :
  (x * y) * z == x * (y * z).
Proof. intros. cring. Qed.

(** Commutative-ring law witness: distributivity. *)
Theorem p10a_distrib_witness (Hc : Cring (Rr:=Rr)) (x y z : A) :
  x * (y + z) == x * y + x * z.
Proof. intros. cring. Qed.

(** Relation law witness: setoid equality is reflexive. *)
Theorem p10a_eq_refl_witness (x : A) : x == x.
Proof. reflexivity. Qed.

(** Relation law witness: setoid equality is symmetric. *)
Theorem p10a_eq_sym_witness (x y : A) : x == y -> y == x.
Proof. intros H. symmetry. exact H. Qed.

(** Relation law witness: setoid equality is transitive. *)
Theorem p10a_eq_trans_witness (x y z : A) : x == y -> y == z -> x == z.
Proof. intros Hxy Hyz. transitivity y; assumption. Qed.

(** Relation law witness: setoid equality is congruent for addition. *)
Theorem p10a_eq_congruent_add_witness (x1 x2 y1 y2 : A) :
  x1 == x2 -> y1 == y2 -> x1 + y1 == x2 + y2.
Proof. intros Hx Hy. rewrite Hx, Hy. reflexivity. Qed.

(** Relation law witness: setoid equality is congruent for multiplication. *)
Theorem p10a_eq_congruent_mul_witness (x1 x2 y1 y2 : A) :
  x1 == x2 -> y1 == y2 -> x1 * y1 == x2 * y2.
Proof. intros Hx Hy. rewrite Hx, Hy. reflexivity. Qed.

(** Relation law witness: setoid equality is congruent for subtraction. *)
Theorem p10a_eq_congruent_sub_witness (x1 x2 y1 y2 : A) :
  x1 == x2 -> y1 == y2 -> x1 - y1 == x2 - y2.
Proof. intros Hx Hy. rewrite Hx, Hy. reflexivity. Qed.

(** Relation law witness: setoid equality is congruent for negation. *)
Theorem p10a_eq_congruent_neg_witness (x y : A) :
  x == y -> -x == -y.
Proof. intros H. rewrite H. reflexivity. Qed.

End P10ACertificate.

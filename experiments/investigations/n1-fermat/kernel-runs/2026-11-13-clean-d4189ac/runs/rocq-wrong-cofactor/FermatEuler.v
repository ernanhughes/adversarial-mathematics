(** N1-FERMAT-01: Fermat's claim about 2 ^ (2 ^ n) + 1, and Euler's divisor 641.

    Claim contract: experiments/investigations/n1-fermat/investigation.json.

    Integers here are Rocq's [Z] and primality is [Znumtheory.prime]; the Lean
    file uses [Nat] and Mathlib's [Nat.Prime]. The correspondence between the
    two is recorded in the claim contract and awaits author review.
    Every statement is written out in full, without local definitions. *)

From Stdlib Require Import ZArith Znumtheory.
Open Scope Z_scope.

(** The sixth number, for n = 5. *)
Theorem fifth_value : 2 ^ (2 ^ 5) + 1 = 4294967297.
Proof. vm_compute. reflexivity. Qed.

(** Euler's factorization. *)
Theorem euler_factorization : 2 ^ (2 ^ 5) + 1 = 641 * 6700419.
Proof. vm_compute. reflexivity. Qed.

(** Euler's divisor. *)
Theorem euler_divisor : (641 | 2 ^ (2 ^ 5) + 1).
Proof. exists 6700417. vm_compute. reflexivity. Qed.

(** Fermat's claim is false. *)
Theorem fermat_claim_false : ~ (forall n : nat, prime (2 ^ (2 ^ Z.of_nat n) + 1)).
Proof.
  intro H.
  destruct (prime_divisors _ (H 5%nat) 641 euler_divisor) as [E | [E | [E | E]]];
    vm_compute in E; discriminate.
Qed.

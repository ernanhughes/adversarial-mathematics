(** P07 Simpson's paradox: exact rational comparisons.

    Claim contract: experiments/investigations/p07-simpson/investigation.json.
    Rates are rationals [a # b] = a/b; [<] is Qlt and [==] is Qeq (equality of
    rationals). Every statement is written out with its cell counts. *)

From Stdlib Require Import QArith.
Open Scope Q_scope.

(** Simpson (1951), Table 4: men, untreated 4 alive of 7, treated 8 of 13. *)
Theorem simpson_men : 4 # 7 < 8 # 13.
Proof. reflexivity. Qed.

(** Women: untreated 2 alive of 5, treated 12 of 27. *)
Theorem simpson_women : 2 # 5 < 12 # 27.
Proof. reflexivity. Qed.

(** Combined: untreated 6 of 12, treated 20 of 40: equal rates. *)
Theorem simpson_combined_equal : (4 + 2) # (7 + 5) == (8 + 12) # (13 + 27).
Proof. reflexivity. Qed.

(** Simpson's own table shows a vanishing association, not a reversal. *)
Theorem simpson_not_reversal : ~ ((8 + 12) # (13 + 27) < (4 + 2) # (7 + 5)).
Proof. intro H. vm_compute in H. discriminate. Qed.

(** Kidney stones (Charig et al. 1986), small stones: B 234/270 < A 81/87. *)
Theorem stones_small : 234 # 270 < 81 # 87.
Proof. reflexivity. Qed.

(** Large stones: B 55/80 < A 192/263. *)
Theorem stones_large : 55 # 80 < 192 # 263.
Proof. reflexivity. Qed.

(** All stones: A 273/350 < B 289/350, the reversal. *)
Theorem stones_combined : (81 + 192) # (87 + 263) < (234 + 55) # (270 + 80).
Proof. reflexivity. Qed.

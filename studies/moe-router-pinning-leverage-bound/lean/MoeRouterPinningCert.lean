/-
  Mixed-Precision MoE Router-Pinning Leverage Bound & Discontinuous Top-k Swap-Cliff Theorem.
  Pure-Init `prelude` Lean 4.36.0 (targeted `Init.*` imports only, zero Mathlib).
  Every public theorem is universally quantified over `Nat`/`Int`/`List` and axiom-free
  (`#print axioms` reports `[]`: zero `Classical.choice`, `propext`, `Quot.sound`,
  `sorry`, `axiom`, `admit`, or `native_decide`).
-/

prelude
import Init.Data.Nat.Basic
import Init.Data.Int.Basic
import Init.Data.List.Basic
import Init.NotationExtra

set_option linter.unusedVariables false

namespace MoeRouterPinning

/-! ### Axiom-free `Nat` & `Int` Grothendieck-balance kernel (`[]` axioms) -/

private theorem add_mul_d (a b c : Nat) : (a + b) * c = a * c + b * c := by
  rw [Nat.mul_comm, Nat.mul_add, Nat.mul_comm c a, Nat.mul_comm c b]

private theorem mul_assoc' (a b c : Nat) : (a * b) * c = a * (b * c) := by
  induction c with
  | zero => rfl
  | succ k ih => show (a * b) * k + a * b = a * (b * k + b); rw [Nat.mul_add, ih]

private theorem eq_cancel_r (k a b : Nat) (h : a + k = b + k) : a = b := by
  induction k with | zero => exact h | succ _ ih => exact ih (Nat.succ.inj h)

private theorem le_cancel_r (k a b : Nat) (h : a + k ≤ b + k) : a ≤ b := by
  induction k with | zero => exact h | succ _ ih => exact ih (Nat.le_of_succ_le_succ h)

private theorem le_cancel_l (k a b : Nat) (h : k + a ≤ k + b) : a ≤ b :=
  le_cancel_r k a b (by rw [Nat.add_comm a k, Nat.add_comm b k]; exact h)

private theorem lt_cancel_r (k a b : Nat) (h : a + k < b + k) : a < b := by
  induction k with | zero => exact h | succ _ ih => exact ih (Nat.lt_of_succ_lt_succ h)

private theorem nat_zero_sub (n : Nat) : 0 - n = 0 := by
  induction n with | zero => rfl | succ j ih => show Nat.pred (0 - j) = 0; rw [ih]; rfl

private theorem nat_succ_sub_succ (a b : Nat) : (a + 1) - (b + 1) = a - b := by
  induction b with
  | zero => rfl
  | succ j ih => show Nat.pred ((a + 1) - (j + 1)) = Nat.pred (a - j); rw [ih]

private theorem nat_sub_add {x y : Nat} (h : y ≤ x) : (x - y) + y = x := by
  induction y generalizing x with
  | zero => exact Nat.add_zero x
  | succ j ih =>
    cases x with
    | zero => cases h
    | succ x' => rw [nat_succ_sub_succ, ← Nat.add_assoc, ih (Nat.le_of_succ_le_succ h)]

private theorem nat_sub_pos {a b : Nat} (h : a < b) : 0 < b - a := by
  induction a generalizing b with
  | zero => exact h
  | succ _ ih => cases b with | zero => cases h | succ _ => rw [nat_succ_sub_succ]; exact ih (Nat.lt_of_succ_lt_succ h)

private theorem nat_mul_pos' {a b : Nat} (ha : 0 < a) (hb : 0 < b) : 0 < a * b := by
  cases b with
  | zero => cases hb
  | succ b' =>
    show 0 < a * b' + a
    exact Nat.lt_of_lt_of_le ha (by rw [Nat.add_comm]; exact Nat.le_add_right a (a * b'))

private theorem nat_le_of_sub_zero {a b : Nat} (h : a - b = 0) : a ≤ b := by
  induction a generalizing b with
  | zero => exact Nat.zero_le b
  | succ _ ih =>
    cases b with | zero => cases h | succ _ => rw [nat_succ_sub_succ] at h; exact Nat.succ_le_succ (ih h)

private theorem nat_add_sub_assoc' {a b c : Nat} (h : c ≤ b) : a + (b - c) = (a + b) - c := by
  induction c generalizing b with
  | zero => rfl
  | succ _ ih =>
    cases b with
    | zero => cases h
    | succ _ => rw [nat_succ_sub_succ, ← Nat.add_assoc, nat_succ_sub_succ]; exact ih (Nat.le_of_succ_le_succ h)

private theorem rear4 (a b c d : Nat) : (a + b) + (c + d) = (a + c) + (b + d) := by
  rw [Nat.add_assoc, ← Nat.add_assoc b c d, Nat.add_comm b c, Nat.add_assoc c b d, ← Nat.add_assoc]

private def posP : Int → Nat | Int.ofNat n => n | Int.negSucc _ => 0
private def negP : Int → Nat | Int.ofNat _ => 0 | Int.negSucc n => n + 1

private theorem int_eq_parts {a b : Int} (h : posP a + negP b = posP b + negP a) : a = b := by
  cases a with
  | ofNat m =>
    cases b with
    | ofNat n => change m + 0 = n + 0 at h; rw [Nat.add_zero, Nat.add_zero] at h; rw [h]
    | negSucc n => change m + (n + 1) = 0 + 0 at h; cases h
  | negSucc m =>
    cases b with
    | ofNat n => change 0 + 0 = n + (m + 1) at h; cases h
    | negSucc n =>
      change 0 + (n + 1) = 0 + (m + 1) at h; rw [Nat.zero_add, Nat.zero_add] at h; rw [Nat.succ.inj h]

private theorem bal_eq {pA nA pC nC pX nX : Nat}
    (h1 : pA + nX = nA + pX) (h2 : pC + nX = nC + pX) : pA + nC = pC + nA := by
  have s := congrArg (fun x => x + pC) h1
  have eL : pA + nX + pC = (pA + nC) + pX := by
    calc pA + nX + pC = (pC + nX) + pA := by
            rw [Nat.add_comm pA nX, Nat.add_assoc, Nat.add_comm pA pC, ← Nat.add_assoc, Nat.add_comm nX pC]
      _ = (nC + pX) + pA := by rw [h2]
      _ = (pA + nC) + pX := by rw [Nat.add_comm (nC + pX) pA, ← Nat.add_assoc]
  have eR : nA + pX + pC = (pC + nA) + pX := by
    rw [Nat.add_assoc, Nat.add_comm pX pC, ← Nat.add_assoc, Nat.add_comm nA pC]
  rw [eL, eR] at s; exact eq_cancel_r pX _ _ s

private theorem subNatNat_bal (x y : Nat) :
    posP (Int.subNatNat x y) + y = negP (Int.subNatNat x y) + x := by
  unfold Int.subNatNat
  cases h : y - x with
  | zero => show (x - y) + y = 0 + x; rw [Nat.zero_add, nat_sub_add (nat_le_of_sub_zero h)]
  | succ k =>
    show 0 + y = (k + 1) + x; rw [Nat.zero_add]
    have hle : x ≤ y := by
      induction x generalizing y with
      | zero => exact Nat.zero_le y
      | succ x' ih =>
        cases y with
        | zero => rw [nat_zero_sub] at h; cases h
        | succ y' => rw [nat_succ_sub_succ] at h; exact Nat.succ_le_succ (ih y' h)
    have hb := nat_sub_add hle; rw [h] at hb; exact hb.symm

private theorem add_bal (a b : Int) :
    posP (a + b) + (negP a + negP b) = negP (a + b) + (posP a + posP b) := by
  cases a with
  | ofNat m =>
    cases b with
    | ofNat n => show (m + n) + (0 + 0) = 0 + (m + n); rw [Nat.add_zero, Nat.zero_add]
    | negSucc n =>
      show posP (Int.subNatNat m (n + 1)) + (0 + (n + 1)) = negP (Int.subNatNat m (n + 1)) + (m + 0)
      rw [Nat.zero_add, Nat.add_zero]; exact subNatNat_bal m (n + 1)
  | negSucc m =>
    cases b with
    | ofNat n =>
      show posP (Int.subNatNat n (m + 1)) + ((m + 1) + 0) = negP (Int.subNatNat n (m + 1)) + (0 + n)
      rw [Nat.add_zero, Nat.zero_add]; exact subNatNat_bal n (m + 1)
    | negSucc n =>
      show 0 + ((m + 1) + (n + 1)) = (m + n + 1 + 1) + (0 + 0)
      rw [Nat.zero_add, Nat.add_zero, Nat.add_assoc m 1 (n + 1),
        Nat.add_comm 1 (n + 1), ← Nat.add_assoc m (n + 1) 1, ← Nat.add_assoc m n 1]

private theorem neg_bal (a : Int) : posP (-a) = negP a ∧ negP (-a) = posP a := by
  cases a with
  | ofNat m => cases m with | zero => exact ⟨rfl, rfl⟩ | succ _ => exact ⟨rfl, rfl⟩
  | negSucc _ => exact ⟨rfl, rfl⟩

private theorem sub_bal (a b : Int) :
    posP (a - b) + (negP a + posP b) = negP (a - b) + (posP a + negP b) := by
  have h := add_bal a (-b); have hn := neg_bal b; rw [hn.1, hn.2] at h; exact h

private theorem mul_nat_bal (w : Nat) (a : Int) :
    posP (Int.ofNat w * a) + w * negP a = negP (Int.ofNat w * a) + w * posP a := by
  cases a with
  | ofNat n => show w * n + w * 0 = 0 + w * n; rw [Nat.mul_zero, Nat.add_zero, Nat.zero_add]
  | negSucc n =>
    cases w with
    | zero =>
      show posP (Int.negOfNat (0 * (n + 1))) + 0 * (n + 1) =
        negP (Int.negOfNat (0 * (n + 1))) + 0 * 0
      rw [Nat.zero_mul]; rfl
    | succ k =>
      show posP (Int.negOfNat ((k + 1) * (n + 1))) + (k + 1) * (n + 1) =
        negP (Int.negOfNat ((k + 1) * (n + 1))) + (k + 1) * 0
      have hp : (k + 1) * (n + 1) = (k + 1) * n + k + 1 := by rw [Nat.mul_add, Nat.mul_one, ← Nat.add_assoc]
      rw [hp]; change 0 + ((k + 1) * n + k + 1) = ((k + 1) * n + k + 1) + (k + 1) * 0
      rw [Nat.zero_add, Nat.mul_zero, Nat.add_zero]

private theorem bal_chain {pA nA pB nB pC nC pD nD : Nat}
    (h1 : pA + (nB + nC) = nA + (pB + pC)) (h2 : pB + nD = nB + pD) :
    pA + (nD + nC) = nA + (pD + pC) := by
  have s := congrArg (fun x => x + nD) h1
  have eL : pA + (nB + nC) + nD = pA + (nD + nC) + nB := by
    rw [Nat.add_assoc pA, Nat.add_assoc pA, Nat.add_comm nB nC, Nat.add_assoc nC nB nD,
      Nat.add_comm nB nD, ← Nat.add_assoc nC nD nB, Nat.add_comm nC nD, ← Nat.add_assoc pA]
  have eR : nA + (pB + pC) + nD = nA + (pD + pC) + nB := by
    calc nA + (pB + pC) + nD = nA + ((pB + nD) + pC) := by
            rw [Nat.add_assoc nA, Nat.add_assoc pB, Nat.add_comm pC nD, ← Nat.add_assoc pB]
      _ = nA + ((nB + pD) + pC) := by rw [h2]
      _ = nA + (pD + pC) + nB := by rw [Nat.add_assoc nB pD pC, Nat.add_comm nB (pD + pC), ← Nat.add_assoc]
  rw [eL, eR] at s; exact eq_cancel_r nB _ _ s

private theorem z_add_comm (a b : Int) : a + b = b + a := by
  have h2 := add_bal b a; rw [Nat.add_comm (negP b), Nat.add_comm (posP b)] at h2
  exact int_eq_parts (bal_eq (add_bal a b) h2)

private theorem z_add_zero (a : Int) : a + 0 = a := by
  apply int_eq_parts; have h := add_bal a 0
  change posP (a + 0) + (negP a + 0) = negP (a + 0) + (posP a + 0) at h
  rw [Nat.add_zero, Nat.add_zero, Nat.add_comm (negP (a + 0))] at h; exact h

private theorem z_sub_zero (a : Int) : a - 0 = a := by
  apply int_eq_parts; have h := sub_bal a 0
  change posP (a - 0) + (negP a + 0) = negP (a - 0) + (posP a + 0) at h
  rw [Nat.add_zero, Nat.add_zero, Nat.add_comm (negP (a - 0))] at h; exact h

private theorem z_add_assoc (a b c : Int) : (a + b) + c = a + (b + c) := by
  have hL := bal_chain (add_bal (a + b) c) (add_bal a b)
  have hR' := add_bal a (b + c); rw [Nat.add_comm (negP a), Nat.add_comm (posP a)] at hR'
  have hR := bal_chain hR' (add_bal b c)
  rw [Nat.add_comm (negP b + negP c) (negP a), ← Nat.add_assoc (negP a),
      Nat.add_comm (posP b + posP c) (posP a), ← Nat.add_assoc (posP a)] at hR
  exact int_eq_parts (bal_eq hL hR)

private theorem z_two_mul (a : Int) : (2 : Int) * a = a + a := by
  have h1 := mul_nat_bal 2 a; rw [Nat.two_mul, Nat.two_mul] at h1
  exact int_eq_parts (bal_eq h1 (add_bal a a))

private theorem z_sub_self (a : Int) : a - a = 0 := by
  apply int_eq_parts; have h := sub_bal a a
  rw [Nat.add_comm (negP a) (posP a)] at h
  have := eq_cancel_r (posP a + negP a) _ _ h
  show posP (a - a) + 0 = 0 + negP (a - a); rw [Nat.add_zero, Nat.zero_add]; exact this

private theorem z_sub_add_cancel (a b : Int) : (a - b) + b = a := by
  have h := bal_chain (add_bal (a - b) b) (sub_bal a b)
  have eL : posP ((a - b) + b) + ((negP a + posP b) + negP b) =
      posP ((a - b) + b) + negP a + (posP b + negP b) := by
    rw [Nat.add_assoc (negP a), ← Nat.add_assoc (posP ((a - b) + b))]
  have eR : negP ((a - b) + b) + ((posP a + negP b) + posP b) =
      negP ((a - b) + b) + posP a + (posP b + negP b) := by
    rw [Nat.add_assoc (posP a), Nat.add_comm (negP b) (posP b), ← Nat.add_assoc (negP ((a - b) + b))]
  rw [eL, eR] at h
  have := eq_cancel_r (posP b + negP b) _ _ h
  rw [Nat.add_comm (negP ((a - b) + b)) (posP a)] at this; exact int_eq_parts this

private theorem z_sub_add_r (a b c : Int) : (b + c) - (a + c) = b - a := by
  have h1 := bal_chain (sub_bal (b + c) (a + c)) (add_bal b c)
  have h1' : posP ((b + c) - (a + c)) + (posP (a + c) + (negP b + negP c)) =
      negP ((b + c) - (a + c)) + (negP (a + c) + (posP b + posP c)) := by
    rw [Nat.add_comm (posP (a + c)), Nat.add_comm (negP (a + c))]; exact h1
  have s := congrArg (fun x => x + (negP a + negP c)) h1'
  have eL : posP ((b + c) - (a + c)) + (posP (a + c) + (negP b + negP c)) + (negP a + negP c) =
      posP ((b + c) - (a + c)) + (negP b + posP a) + (negP (a + c) + (posP c + negP c)) := by
    calc _ = posP ((b + c) - (a + c)) + ((posP (a + c) + (negP a + negP c)) + (negP b + negP c)) := by
              rw [Nat.add_assoc (posP ((b + c) - (a + c))), Nat.add_assoc (posP (a + c)),
                Nat.add_comm (negP b + negP c), ← Nat.add_assoc (posP (a + c))]
      _ = posP ((b + c) - (a + c)) + ((negP (a + c) + (posP a + posP c)) + (negP b + negP c)) := by rw [add_bal a c]
      _ = _ := by
              rw [Nat.add_assoc (negP (a + c)), rear4 (posP a) (posP c) (negP b) (negP c),
                Nat.add_comm (posP a) (negP b), ← Nat.add_assoc (negP (a + c)),
                Nat.add_comm (negP (a + c)) (negP b + posP a), Nat.add_assoc (negP b + posP a), ← Nat.add_assoc]
  have eR : negP ((b + c) - (a + c)) + (negP (a + c) + (posP b + posP c)) + (negP a + negP c) =
      negP ((b + c) - (a + c)) + (posP b + negP a) + (negP (a + c) + (posP c + negP c)) := by
    rw [Nat.add_assoc (negP ((b + c) - (a + c))), Nat.add_assoc (negP (a + c)),
      rear4 (posP b) (posP c) (negP a) (negP c), ← Nat.add_assoc (negP (a + c)),
      Nat.add_comm (negP (a + c)) (posP b + negP a), Nat.add_assoc (posP b + negP a), ← Nat.add_assoc]
  rw [eL, eR] at s
  exact int_eq_parts (bal_eq (eq_cancel_r (negP (a + c) + (posP c + negP c)) _ _ s) (sub_bal b a))

private theorem z_sub_tele (a b c : Int) : (c - b) + (b - a) = c - a := by
  have h1 := bal_chain (add_bal (c - b) (b - a)) (sub_bal c b)
  rw [Nat.add_comm (negP c + posP b), Nat.add_comm (posP c + negP b)] at h1
  have h2 := bal_chain h1 (sub_bal b a)
  have eL : (negP b + posP a) + (negP c + posP b) = (negP c + posP a) + (posP b + negP b) := by
    rw [Nat.add_comm (negP b) (posP a), rear4 (posP a) (negP b) (negP c) (posP b),
      Nat.add_comm (posP a) (negP c), Nat.add_comm (negP b) (posP b)]
  have eR : (posP b + negP a) + (posP c + negP b) = (posP c + negP a) + (posP b + negP b) := by
    rw [Nat.add_comm (posP b) (negP a), rear4 (negP a) (posP b) (posP c) (negP b),
      Nat.add_comm (negP a) (posP c)]
  rw [eL, eR, ← Nat.add_assoc (posP _), ← Nat.add_assoc (negP _)] at h2
  exact int_eq_parts (bal_eq (eq_cancel_r (posP b + negP b) _ _ h2) (sub_bal c a))

private theorem z_mul_nat_add (w : Nat) (a b : Int) :
    Int.ofNat w * (a + b) = Int.ofNat w * a + Int.ofNat w * b := by
  have h1 := bal_chain (add_bal (Int.ofNat w * a) (Int.ofNat w * b)) (mul_nat_bal w a)
  rw [Nat.add_comm (w * negP a), Nat.add_comm (w * posP a)] at h1
  have h2 := bal_chain h1 (mul_nat_bal w b)
  rw [Nat.add_comm (w * negP b), Nat.add_comm (w * posP b), ← Nat.mul_add, ← Nat.mul_add] at h2
  have h3 : w * posP (a + b) + w * (negP a + negP b) = w * negP (a + b) + w * (posP a + posP b) := by
    rw [← Nat.mul_add, ← Nat.mul_add, add_bal]
  have hL : posP (Int.ofNat w * (a + b)) + w * (negP a + negP b) + w * negP (a + b) =
      negP (Int.ofNat w * (a + b)) + w * (posP a + posP b) + w * negP (a + b) := by
    calc _ = (posP (Int.ofNat w * (a + b)) + w * negP (a + b)) + w * (negP a + negP b) := by
              rw [Nat.add_assoc, Nat.add_comm (w * (negP a + negP b)), ← Nat.add_assoc]
      _ = (negP (Int.ofNat w * (a + b)) + w * posP (a + b)) + w * (negP a + negP b) := by rw [mul_nat_bal w (a + b)]
      _ = negP (Int.ofNat w * (a + b)) + (w * posP (a + b) + w * (negP a + negP b)) := by rw [Nat.add_assoc]
      _ = negP (Int.ofNat w * (a + b)) + (w * negP (a + b) + w * (posP a + posP b)) := by rw [h3]
      _ = _ := by rw [Nat.add_comm (w * negP (a + b)), ← Nat.add_assoc]
  exact int_eq_parts (bal_eq (eq_cancel_r (w * negP (a + b)) _ _ hL) h2)

private theorem z_mul_nat_sub (w : Nat) (b a : Int) :
    Int.ofNat w * b - Int.ofNat w * a = Int.ofNat w * (b - a) :=
  calc Int.ofNat w * b - Int.ofNat w * a
      = (Int.ofNat w * (b - a) + Int.ofNat w * a) - (0 + Int.ofNat w * a) := by
          rw [← z_mul_nat_add, z_sub_add_cancel, z_add_comm 0, z_add_zero]
    _ = Int.ofNat w * (b - a) - 0 := z_sub_add_r 0 (Int.ofNat w * (b - a)) (Int.ofNat w * a)
    _ = Int.ofNat w * (b - a) := z_sub_zero _

private theorem z_add_nat_mul (w1 w2 : Nat) (a : Int) :
    (Int.ofNat w1 + Int.ofNat w2) * a = Int.ofNat w1 * a + Int.ofNat w2 * a := by
  have h1 := bal_chain (add_bal (Int.ofNat w1 * a) (Int.ofNat w2 * a)) (mul_nat_bal w1 a)
  rw [Nat.add_comm (w1 * negP a), Nat.add_comm (w1 * posP a)] at h1
  have h2 := bal_chain h1 (mul_nat_bal w2 a)
  rw [Nat.add_comm (w2 * negP a), Nat.add_comm (w2 * posP a), ← add_mul_d, ← add_mul_d] at h2
  exact int_eq_parts (bal_eq (mul_nat_bal (w1 + w2) a) h2)

private theorem nonneg_add {x y : Int} (hx : Int.NonNeg x) (hy : Int.NonNeg y) : Int.NonNeg (x + y) :=
  match hx, hy with | .mk m, .mk n => Int.NonNeg.mk (m + n)

private theorem nonneg_mul_nat (w : Nat) {x : Int} (hx : Int.NonNeg x) : Int.NonNeg (Int.ofNat w * x) :=
  match hx with | .mk n => Int.NonNeg.mk (w * n)

private theorem z_le_refl (a : Int) : a ≤ a := by
  show Int.NonNeg (a - a); rw [z_sub_self]; exact Int.NonNeg.mk 0

private theorem z_le_trans {a b c : Int} (h1 : a ≤ b) (h2 : b ≤ c) : a ≤ c := by
  show Int.NonNeg (c - a); rw [← z_sub_tele a b c]; exact nonneg_add h2 h1

private theorem z_add_le_r {a b : Int} (h : a ≤ b) (c : Int) : a + c ≤ b + c := by
  show Int.NonNeg ((b + c) - (a + c)); rw [z_sub_add_r]; exact h

private theorem z_add_le_l {a b : Int} (h : a ≤ b) (c : Int) : c + a ≤ c + b := by
  rw [z_add_comm c a, z_add_comm c b]; exact z_add_le_r h c

private theorem z_add_le_add {a b c d : Int} (h1 : a ≤ b) (h2 : c ≤ d) : a + c ≤ b + d :=
  z_le_trans (z_add_le_r h1 c) (z_add_le_l h2 b)

private theorem z_le_of_add_r {a b c : Int} (h : a + c ≤ b + c) : a ≤ b := by
  show Int.NonNeg (b - a); rw [← z_sub_add_r a b c]; exact h

private theorem z_le_of_add_l {a b c : Int} (h : c + a ≤ c + b) : a ≤ b :=
  z_le_of_add_r (by rw [z_add_comm a c, z_add_comm b c]; exact h)

private theorem z_add_lt_r {a b : Int} (h : a < b) (c : Int) : a + c < b + c := by
  show (a + c) + 1 ≤ b + c; rw [z_add_assoc, z_add_comm c 1, ← z_add_assoc]; exact z_add_le_r h c

private theorem z_add_lt_l {a b : Int} (h : a < b) (c : Int) : c + a < c + b := by
  rw [z_add_comm c a, z_add_comm c b]; exact z_add_lt_r h c

private theorem z_lt_of_add_r {a b c : Int} (h : a + c < b + c) : a < b := by
  show a + 1 ≤ b; apply z_le_of_add_r (c := c)
  rw [z_add_assoc, z_add_comm 1 c, ← z_add_assoc]; exact h

private theorem z_lt_of_add_l {a b c : Int} (h : c + a < c + b) : a < b :=
  z_lt_of_add_r (by rw [z_add_comm a c, z_add_comm b c]; exact h)

private theorem z_lt_of_le_lt {a b c : Int} (h1 : a ≤ b) (h2 : b < c) : a < c :=
  z_le_trans (z_add_le_r h1 1) h2

private theorem z_lt_of_lt_le {a b c : Int} (h1 : a < b) (h2 : b ≤ c) : a < c :=
  z_le_trans h1 h2

private theorem z_mul_nat_le (w : Nat) {a b : Int} (h : a ≤ b) :
    Int.ofNat w * a ≤ Int.ofNat w * b := by
  show Int.NonNeg (Int.ofNat w * b - Int.ofNat w * a); rw [z_mul_nat_sub]; exact nonneg_mul_nat w h

/-! ### Module 1: Amortized bit-budget overhead law (universal cleared denominators over `Nat`) -/

theorem budget_decomp (P_r P_e b_e d : Nat) :
    P_r * (b_e + d) + P_e * b_e = b_e * (P_r + P_e) + d * P_r := by
  rw [Nat.mul_add, Nat.mul_add, Nat.mul_comm P_r b_e, Nat.mul_comm P_r d,
    Nat.mul_comm P_e b_e, Nat.add_assoc, Nat.add_comm (d * P_r) (b_e * P_e), ← Nat.add_assoc]

theorem overhead_cleared_denom (P_r P_e b_e b_r : Nat) (h : b_e ≤ b_r) :
    (b_r - b_e) * P_r + b_e * (P_r + P_e) = P_r * b_r + P_e * b_e := by
  have hd : b_e + (b_r - b_e) = b_r := by rw [Nat.add_comm, nat_sub_add h]
  calc (b_r - b_e) * P_r + b_e * (P_r + P_e)
      = b_e * (P_r + P_e) + (b_r - b_e) * P_r := Nat.add_comm _ _
    _ = P_r * (b_e + (b_r - b_e)) + P_e * b_e := (budget_decomp P_r P_e b_e (b_r - b_e)).symm
    _ = P_r * b_r + P_e * b_e := by rw [hd]

theorem beff_convex_lower (P_r P_e b_e b_r : Nat) (h : b_e ≤ b_r) :
    b_e * (P_r + P_e) ≤ P_r * b_r + P_e * b_e :=
  calc b_e * (P_r + P_e) = b_e * P_r + b_e * P_e := Nat.mul_add b_e P_r P_e
    _ ≤ b_r * P_r + b_e * P_e := Nat.add_le_add_right (Nat.mul_le_mul_right P_r h) (b_e * P_e)
    _ = P_r * b_r + P_e * b_e := by rw [Nat.mul_comm b_r P_r, Nat.mul_comm b_e P_e]

theorem beff_convex_upper (P_r P_e b_e b_r : Nat) (h : b_e ≤ b_r) :
    P_r * b_r + P_e * b_e ≤ b_r * (P_r + P_e) :=
  calc P_r * b_r + P_e * b_e
      ≤ P_r * b_r + P_e * b_r := Nat.add_le_add_left (Nat.mul_le_mul_left P_e h) (P_r * b_r)
    _ = (P_r + P_e) * b_r := (add_mul_d P_r P_e b_r).symm
    _ = b_r * (P_r + P_e) := Nat.mul_comm (P_r + P_e) b_r

theorem beff_convex (P_r P_e b_e b_r : Nat) (h : b_e ≤ b_r) :
    b_e * (P_r + P_e) ≤ P_r * b_r + P_e * b_e ∧ P_r * b_r + P_e * b_e ≤ b_r * (P_r + P_e) :=
  ⟨beff_convex_lower P_r P_e b_e b_r h, beff_convex_upper P_r P_e b_e b_r h⟩

theorem beff_lower_strict (P_r P_e b_e b_r : Nat) (h : b_e < b_r) (hp : 0 < P_r) :
    b_e * (P_r + P_e) < P_r * b_r + P_e * b_e :=
  calc b_e * (P_r + P_e) = b_e * P_r + b_e * P_e := Nat.mul_add b_e P_r P_e
    _ < b_r * P_r + b_e * P_e := Nat.add_lt_add_right (Nat.mul_lt_mul_of_pos_right h hp) (b_e * P_e)
    _ = P_r * b_r + P_e * b_e := by rw [Nat.mul_comm b_r P_r, Nat.mul_comm b_e P_e]

theorem beff_upper_strict (P_r P_e b_e b_r : Nat) (h : b_e < b_r) (hp : 0 < P_e) :
    P_r * b_r + P_e * b_e < b_r * (P_r + P_e) :=
  calc P_r * b_r + P_e * b_e
      < P_r * b_r + P_e * b_r := Nat.add_lt_add_left (Nat.mul_lt_mul_of_pos_left h hp) (P_r * b_r)
    _ = (P_r + P_e) * b_r := (add_mul_d P_r P_e b_r).symm
    _ = b_r * (P_r + P_e) := Nat.mul_comm (P_r + P_e) b_r

theorem overhead_le_span (P_r P_e d : Nat) : d * P_r ≤ d * (P_r + P_e) :=
  Nat.mul_le_mul_left d (Nat.le_add_right P_r P_e)

theorem overhead_lt_span (P_r P_e d : Nat) (hd : 0 < d) (he : 0 < P_e) :
    d * P_r < d * (P_r + P_e) :=
  Nat.mul_lt_mul_of_pos_left (Nat.lt_add_of_pos_right he) hd

theorem overhead_decay (P_r P_e b_e b_r K : Nat) (h : K * P_r ≤ P_e) :
    (b_r - b_e) * P_r * (K + 1) ≤ (b_r - b_e) * (P_r + P_e) := by
  have hs : P_r * (K + 1) ≤ P_r + P_e := by
    rw [Nat.mul_add, Nat.mul_one, Nat.mul_comm P_r K, Nat.add_comm (K * P_r) P_r]
    exact Nat.add_le_add_left h P_r
  rw [mul_assoc']; exact Nat.mul_le_mul_left (b_r - b_e) hs

theorem overhead_decay_strict (P_r P_e b_e b_r K : Nat) (h : K * P_r < P_e) (hb : b_e < b_r) :
    (b_r - b_e) * P_r * (K + 1) < (b_r - b_e) * (P_r + P_e) := by
  have hs : P_r * (K + 1) < P_r + P_e := by
    rw [Nat.mul_add, Nat.mul_one, Nat.mul_comm P_r K, Nat.add_comm (K * P_r) P_r]
    exact Nat.add_lt_add_left h P_r
  rw [mul_assoc']; exact Nat.mul_lt_mul_of_pos_left hs (nat_sub_pos hb)

theorem overhead_lt_inv_bound (P_r P_e b_e b_r K M : Nat)
    (hp : 0 < P_r) (hK : K * P_r ≤ P_e) (hM : (b_r - b_e) * M < K + 1) :
    (b_r - b_e) * P_r * M < P_r + P_e := by
  have h1 : (b_r - b_e) * P_r * M = ((b_r - b_e) * M) * P_r := by
    rw [mul_assoc', Nat.mul_comm P_r M, ← mul_assoc']
  have h3 : (K + 1) * P_r ≤ P_r + P_e := by
    rw [add_mul_d, Nat.one_mul, Nat.add_comm (K * P_r) P_r]; exact Nat.add_le_add_left hK P_r
  rw [h1]; exact Nat.lt_of_lt_of_le (Nat.mul_lt_mul_of_pos_right hM hp) h3

theorem overhead_swiglu_cancellation (E d_model d_ff d : Nat) :
    d * (E * d_model) * (3 * d_ff + 1) = d * (E * d_model + E * (3 * d_model * d_ff)) := by
  have hpe : E * (3 * d_model * d_ff) = (3 * d_ff) * (E * d_model) := by
    calc E * (3 * d_model * d_ff) = E * (3 * (d_model * d_ff)) := by rw [mul_assoc' 3 d_model d_ff]
      _ = E * ((3 * d_ff) * d_model) := by rw [Nat.mul_comm d_model d_ff, ← mul_assoc' 3 d_ff d_model]
      _ = (E * (3 * d_ff)) * d_model := (mul_assoc' E (3 * d_ff) d_model).symm
      _ = ((3 * d_ff) * E) * d_model := by rw [Nat.mul_comm E (3 * d_ff)]
      _ = (3 * d_ff) * (E * d_model) := mul_assoc' (3 * d_ff) E d_model
  rw [hpe, mul_assoc' d (E * d_model) (3 * d_ff + 1), Nat.mul_add, Nat.mul_one,
    Nat.mul_comm (E * d_model) (3 * d_ff), Nat.add_comm ((3 * d_ff) * (E * d_model)) (E * d_model)]

theorem overhead_swiglu_lt_inv (E d_model d_ff b_e b_r M : Nat)
    (hE : 0 < E) (hD : 0 < d_model) (hM : (b_r - b_e) * M < 3 * d_ff + 1) :
    (b_r - b_e) * (E * d_model) * M < E * d_model + E * (3 * d_model * d_ff) := by
  have heq : E * (3 * d_model * d_ff) = (3 * d_ff) * (E * d_model) := by
    calc E * (3 * d_model * d_ff) = E * (3 * (d_model * d_ff)) := by rw [mul_assoc' 3 d_model d_ff]
      _ = E * ((3 * d_ff) * d_model) := by rw [Nat.mul_comm d_model d_ff, ← mul_assoc' 3 d_ff d_model]
      _ = (E * (3 * d_ff)) * d_model := (mul_assoc' E (3 * d_ff) d_model).symm
      _ = ((3 * d_ff) * E) * d_model := by rw [Nat.mul_comm E (3 * d_ff)]
      _ = (3 * d_ff) * (E * d_model) := mul_assoc' (3 * d_ff) E d_model
  exact overhead_lt_inv_bound (E * d_model) (E * (3 * d_model * d_ff)) b_e b_r (3 * d_ff) M
    (nat_mul_pos' hE hD) (by rw [heq]; exact Nat.le_refl _) hM

theorem overhead_swiglu_768_bf16_q3 (E d_model : Nat) (hE : 0 < E) (hD : 0 < d_model) :
    (16 - 3) * (E * d_model) * 100 < E * d_model + E * (3 * d_model * 768) :=
  overhead_swiglu_lt_inv E d_model 768 3 16 100 hE hD
    (nat_le_of_sub_zero (rfl : ((16 - 3) * 100 + 1) - (3 * 768 + 1) = 0))

theorem overhead_antitone_expert (P_r P_e P_e' d : Nat) (h : P_e ≤ P_e') :
    d * P_r * (P_r + P_e) ≤ d * P_r * (P_r + P_e') :=
  Nat.mul_le_mul_left (d * P_r) (Nat.add_le_add_left h P_r)

theorem overhead_mono_router_bw (P_r P_e b_e b_r b_r' : Nat) (h : b_r ≤ b_r') :
    P_r * b_r + P_e * b_e ≤ P_r * b_r' + P_e * b_e :=
  Nat.add_le_add_right (Nat.mul_le_mul_left P_r h) (P_e * b_e)

theorem overhead_zero_diff (P_r P_e b_e : Nat) :
    P_r * b_e + P_e * b_e = b_e * (P_r + P_e) := by rw [← add_mul_d, Nat.mul_comm]

/-! ### Module 2: Universal top-k margin non-swap, contraposition & sharpness (`Int` & `Nat`) -/

def WithinEps (s q eps : Int) : Prop := q ≤ s + eps ∧ s ≤ q + eps

theorem int_margin_preserved_gap (s_in s_out q_in q_out gap eps : Int)
    (hgap : s_out + gap ≤ s_in) (hin : WithinEps s_in q_in eps) (hout : WithinEps s_out q_out eps) :
    q_out + gap ≤ q_in + 2 * eps := by
  have h1 := z_add_le_r hout.1 gap
  rw [z_add_assoc, z_add_comm eps gap, ← z_add_assoc] at h1
  have h2 := z_le_trans h1 (z_add_le_r hgap eps)
  have h3 := z_le_trans h2 (z_add_le_r hin.2 eps)
  rw [z_add_assoc, ← z_two_mul] at h3; exact h3

theorem int_no_swap_strict (s_in s_out q_in q_out gap eps : Int)
    (hgap : s_out + gap ≤ s_in) (hin : WithinEps s_in q_in eps) (hout : WithinEps s_out q_out eps)
    (h2 : 2 * eps < gap) : q_out < q_in :=
  z_lt_of_add_r (z_lt_of_le_lt (int_margin_preserved_gap s_in s_out q_in q_out gap eps hgap hin hout)
    (z_add_lt_l h2 q_in))

theorem int_no_swap_tie (s_in s_out q_in q_out gap eps : Int)
    (hgap : s_out + gap ≤ s_in) (hin : WithinEps s_in q_in eps) (hout : WithinEps s_out q_out eps)
    (h2 : 2 * eps ≤ gap) : q_out ≤ q_in :=
  z_le_of_add_r (z_le_trans (int_margin_preserved_gap s_in s_out q_in q_out gap eps hgap hin hout)
    (z_add_le_l h2 q_in))

theorem int_swap_forces_small_gap (s_in s_out q_in q_out gap eps : Int)
    (hgap : s_out + gap ≤ s_in) (hin : WithinEps s_in q_in eps) (hout : WithinEps s_out q_out eps)
    (hswap : q_in ≤ q_out) : gap ≤ 2 * eps := by
  have h1 := z_le_trans hgap hin.2
  have h2 := z_le_trans h1 (z_add_le_r hswap eps)
  have h3 := z_le_trans h2 (z_add_le_r hout.1 eps)
  rw [z_add_assoc, ← z_two_mul] at h3; exact z_le_of_add_l h3

theorem int_strict_swap_forces_strict_gap (s_in s_out q_in q_out gap eps : Int)
    (hgap : s_out + gap ≤ s_in) (hin : WithinEps s_in q_in eps) (hout : WithinEps s_out q_out eps)
    (hswap : q_in < q_out) : gap < 2 * eps := by
  have h1 := z_le_trans hgap hin.2
  have h2 := z_lt_of_le_lt h1 (z_add_lt_r hswap eps)
  have h3 := z_lt_of_lt_le h2 (z_add_le_r hout.1 eps)
  rw [z_add_assoc, ← z_two_mul] at h3; exact z_lt_of_add_l h3

private theorem z_within_witness (s_out gap eps : Int) (heps : 0 ≤ eps) :
    WithinEps (s_out + gap) ((s_out + gap) - eps) eps ∧ WithinEps s_out (s_out + eps) eps := by
  have h0 : (0 : Int) ≤ eps + eps := z_add_le_add heps heps
  refine ⟨⟨?_, ?_⟩, ⟨z_le_refl _, ?_⟩⟩
  · apply z_le_of_add_r (c := eps); rw [z_sub_add_cancel, z_add_assoc]
    have h1 := z_add_le_l h0 (s_out + gap); rw [z_add_zero] at h1; exact h1
  · rw [z_sub_add_cancel]; exact z_le_refl _
  · rw [z_add_assoc]; have h1 := z_add_le_l h0 s_out; rw [z_add_zero] at h1; exact h1

theorem int_swap_witness_sharp (s_out gap eps : Int) (heps : 0 ≤ eps) (h : gap ≤ 2 * eps) :
    ∃ q_in q_out : Int, WithinEps (s_out + gap) q_in eps ∧ WithinEps s_out q_out eps ∧ q_in ≤ q_out := by
  have ⟨hi, ho⟩ := z_within_witness s_out gap eps heps
  refine ⟨(s_out + gap) - eps, s_out + eps, hi, ho, ?_⟩
  apply z_le_of_add_r (c := eps); rw [z_sub_add_cancel, z_add_assoc, ← z_two_mul]
  exact z_add_le_l h s_out

theorem int_strict_swap_witness_sharp (s_out gap eps : Int) (heps : 0 ≤ eps) (h : gap < 2 * eps) :
    ∃ q_in q_out : Int, WithinEps (s_out + gap) q_in eps ∧ WithinEps s_out q_out eps ∧ q_in < q_out := by
  have ⟨hi, ho⟩ := z_within_witness s_out gap eps heps
  refine ⟨(s_out + gap) - eps, s_out + eps, hi, ho, ?_⟩
  apply z_lt_of_add_r (c := eps); rw [z_sub_add_cancel, z_add_assoc, ← z_two_mul]
  exact z_add_lt_l h s_out

theorem int_eps_monotone (s q eps eps' : Int) (h : eps ≤ eps') (hb : WithinEps s q eps) :
    WithinEps s q eps' :=
  ⟨z_le_trans hb.1 (z_add_le_l h s), z_le_trans hb.2 (z_add_le_l h q)⟩

theorem int_gap_pos_of_strict (eps gap : Int) (he : 0 ≤ eps) (h : 2 * eps < gap) : 0 < gap := by
  have h2 : (0 : Int) ≤ 2 * eps := by rw [z_two_mul]; exact z_add_le_add he he
  exact z_lt_of_le_lt h2 h

theorem nat_no_swap_strict (s_in s_out q_in q_out gap eps : Nat)
    (hgap : s_out + gap ≤ s_in)
    (hin : q_in ≤ s_in + eps ∧ s_in ≤ q_in + eps)
    (hout : q_out ≤ s_out + eps ∧ s_out ≤ q_out + eps)
    (h2 : 2 * eps < gap) : q_out < q_in := by
  have hc : q_out + gap ≤ q_in + 2 * eps :=
    calc q_out + gap ≤ (s_out + eps) + gap := Nat.add_le_add_right hout.1 gap
      _ = (s_out + gap) + eps := by rw [Nat.add_assoc, Nat.add_comm eps gap, ← Nat.add_assoc]
      _ ≤ s_in + eps := Nat.add_le_add_right hgap eps
      _ ≤ (q_in + eps) + eps := Nat.add_le_add_right hin.2 eps
      _ = q_in + 2 * eps := by rw [Nat.two_mul, Nat.add_assoc]
  exact lt_cancel_r gap q_out q_in (Nat.lt_of_le_of_lt hc (Nat.add_lt_add_left h2 q_in))

theorem nat_swap_forces_small_gap (s_in s_out q_in q_out gap eps : Nat)
    (hgap : s_out + gap ≤ s_in)
    (hin : q_in ≤ s_in + eps ∧ s_in ≤ q_in + eps)
    (hout : q_out ≤ s_out + eps ∧ s_out ≤ q_out + eps)
    (hswap : q_in ≤ q_out) : gap ≤ 2 * eps := by
  have hc : s_out + gap ≤ s_out + 2 * eps :=
    calc s_out + gap ≤ s_in := hgap
      _ ≤ q_in + eps := hin.2
      _ ≤ q_out + eps := Nat.add_le_add_right hswap eps
      _ ≤ (s_out + eps) + eps := Nat.add_le_add_right hout.1 eps
      _ = s_out + 2 * eps := by rw [Nat.two_mul, Nat.add_assoc]
  exact le_cancel_l s_out gap (2 * eps) hc

/-! ### Module 3: Arbitrary-`k` signed linear output-error bound & swap-cliff separation -/

structure ActiveExpert where
  w : Nat
  v : Int
  vq : Int
  err : Int

def sumWNat : List ActiveExpert → Nat
  | [] => 0
  | x :: xs => x.w + sumWNat xs

def sumWV : List ActiveExpert → Int
  | [] => 0
  | x :: xs => Int.ofNat x.w * x.v + sumWV xs

def sumWVq : List ActiveExpert → Int
  | [] => 0
  | x :: xs => Int.ofNat x.w * x.vq + sumWVq xs

def sumWE : List ActiveExpert → Int
  | [] => 0
  | x :: xs => Int.ofNat x.w * x.err + sumWE xs

def AllWithinErr : List ActiveExpert → Prop
  | [] => True
  | x :: xs => WithinEps x.v x.vq x.err ∧ AllWithinErr xs

def AllErrLe (eps : Int) : List ActiveExpert → Prop
  | [] => True
  | x :: xs => x.err ≤ eps ∧ AllErrLe eps xs

theorem int_expert_err_mul (w : Nat) (v vq e : Int) (h : WithinEps v vq e) :
    WithinEps (Int.ofNat w * v) (Int.ofNat w * vq) (Int.ofNat w * e) :=
  ⟨by rw [← z_mul_nat_add]; exact z_mul_nat_le w h.1,
   by rw [← z_mul_nat_add]; exact z_mul_nat_le w h.2⟩

theorem int_within_eps_add {v1 vq1 e1 v2 vq2 e2 : Int}
    (h1 : WithinEps v1 vq1 e1) (h2 : WithinEps v2 vq2 e2) :
    WithinEps (v1 + v2) (vq1 + vq2) (e1 + e2) := by
  have re4 : ∀ a b c d : Int, (a + b) + (c + d) = (a + c) + (b + d) := fun a b c d => by
    rw [z_add_assoc, ← z_add_assoc b c d, z_add_comm b c, z_add_assoc c b d, ← z_add_assoc]
  exact ⟨by rw [← re4]; exact z_add_le_add h1.1 h2.1,
         by rw [← re4]; exact z_add_le_add h1.2 h2.2⟩

theorem list_weighted_err_bounds (xs : List ActiveExpert) (h : AllWithinErr xs) :
    WithinEps (sumWV xs) (sumWVq xs) (sumWE xs) := by
  induction xs with
  | nil => exact ⟨z_le_refl 0, z_le_refl 0⟩
  | cons x xs ih => exact int_within_eps_add (int_expert_err_mul x.w x.v x.vq x.err h.1) (ih h.2)

theorem list_common_eps_bound (xs : List ActiveExpert) (eps_e : Int) (h : AllErrLe eps_e xs) :
    sumWE xs ≤ Int.ofNat (sumWNat xs) * eps_e := by
  induction xs with
  | nil =>
    have h0 : Int.ofNat 0 * eps_e = 0 := by
      apply int_eq_parts; have hb := mul_nat_bal 0 eps_e
      rw [Nat.zero_mul, Nat.zero_mul, Nat.add_zero, Nat.add_zero] at hb
      show posP _ + 0 = 0 + negP _; rw [Nat.add_zero, Nat.zero_add]; exact hb
    show (0 : Int) ≤ Int.ofNat 0 * eps_e; rw [h0]; exact z_le_refl 0
  | cons x xs ih =>
    show Int.ofNat x.w * x.err + sumWE xs ≤ Int.ofNat (x.w + sumWNat xs) * eps_e
    have hcast : Int.ofNat (x.w + sumWNat xs) = Int.ofNat x.w + Int.ofNat (sumWNat xs) := rfl
    rw [hcast, z_add_nat_mul]
    exact z_add_le_add (z_mul_nat_le x.w h.1) (ih h.2)

theorem list_weighted_uniform_err (xs : List ActiveExpert) (eps_e : Int)
    (hw : AllWithinErr xs) (he : AllErrLe eps_e xs) :
    WithinEps (sumWV xs) (sumWVq xs) (Int.ofNat (sumWNat xs) * eps_e) :=
  int_eps_monotone (sumWV xs) (sumWVq xs) (sumWE xs) (Int.ofNat (sumWNat xs) * eps_e)
    (list_common_eps_bound xs eps_e he) (list_weighted_err_bounds xs hw)

theorem orthogonal_swap_jump_identity (w D e_num : Nat) (h : e_num ≤ D) :
    w * D + w * (D - e_num) = w * (2 * D - e_num) := by
  rw [← Nat.mul_add, Nat.two_mul, nat_add_sub_assoc' h]

theorem orthogonal_swap_exceeds_weight (w D e_num : Nat) (hw : 0 < w) (h : e_num < D) :
    w * D < w * D + w * (D - e_num) :=
  Nat.lt_add_of_pos_right (nat_mul_pos' hw (nat_sub_pos h))

theorem cliff_ratio_separation (e_pin e_uni B_pin B_uni R : Nat)
    (hpin : e_pin ≤ B_pin) (huni : B_uni ≤ e_uni) (hR : R * B_pin ≤ B_uni) :
    R * e_pin ≤ e_uni :=
  Nat.le_trans (Nat.mul_le_mul_left R hpin) (Nat.le_trans hR huni)

theorem cliff_ratio_separation_strict (e_pin e_uni B_pin B_uni R : Nat)
    (hpin : e_pin ≤ B_pin) (huni : B_uni ≤ e_uni) (hR : R * B_pin < B_uni) :
    R * e_pin < e_uni :=
  Nat.lt_of_le_of_lt (Nat.mul_le_mul_left R hpin) (Nat.lt_of_lt_of_le hR huni)

theorem cliff_ratio_orthogonal_witness (w W D e_num R e_pin e_uni : Nat)
    (he : e_num ≤ D) (hR : R * (W * e_num) ≤ w * (2 * D - e_num))
    (hpin : e_pin ≤ W * e_num) (huni : w * D + w * (D - e_num) ≤ e_uni) :
    R * e_pin ≤ e_uni := by
  rw [orthogonal_swap_jump_identity w D e_num he] at huni
  exact cliff_ratio_separation e_pin e_uni (W * e_num) (w * (2 * D - e_num)) R hpin huni hR

/-! ### Axiom audit: every public theorem must report `[]` -/

#print axioms budget_decomp
#print axioms overhead_cleared_denom
#print axioms beff_convex_lower
#print axioms beff_convex_upper
#print axioms beff_convex
#print axioms beff_lower_strict
#print axioms beff_upper_strict
#print axioms overhead_le_span
#print axioms overhead_lt_span
#print axioms overhead_decay
#print axioms overhead_decay_strict
#print axioms overhead_lt_inv_bound
#print axioms overhead_swiglu_cancellation
#print axioms overhead_swiglu_lt_inv
#print axioms overhead_swiglu_768_bf16_q3
#print axioms overhead_antitone_expert
#print axioms overhead_mono_router_bw
#print axioms overhead_zero_diff
#print axioms int_margin_preserved_gap
#print axioms int_no_swap_strict
#print axioms int_no_swap_tie
#print axioms int_swap_forces_small_gap
#print axioms int_strict_swap_forces_strict_gap
#print axioms int_swap_witness_sharp
#print axioms int_strict_swap_witness_sharp
#print axioms int_eps_monotone
#print axioms int_gap_pos_of_strict
#print axioms nat_no_swap_strict
#print axioms nat_swap_forces_small_gap
#print axioms int_expert_err_mul
#print axioms int_within_eps_add
#print axioms list_weighted_err_bounds
#print axioms list_common_eps_bound
#print axioms list_weighted_uniform_err
#print axioms orthogonal_swap_jump_identity
#print axioms orthogonal_swap_exceeds_weight
#print axioms cliff_ratio_separation
#print axioms cliff_ratio_separation_strict
#print axioms cliff_ratio_orthogonal_witness

end MoeRouterPinning

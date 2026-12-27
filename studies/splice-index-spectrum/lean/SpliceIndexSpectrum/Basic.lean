import SpliceIndexSpectrum.Defs
/-! Finite sums, `relu`, scaling, and sublists of repeated edits. -/
namespace SpliceIndex

theorem relu_cases (x : Int) : (0 ≤ x ∧ relu x = x) ∨ (x < 0 ∧ relu x = 0) := by
  unfold relu; split
  · exact Or.inl ⟨by assumption, rfl⟩
  · exact Or.inr ⟨Int.not_le.mp (by assumption), rfl⟩

theorem relu_of_nonneg {x : Int} (h : 0 ≤ x) : relu x = x := by
  rcases relu_cases x with a | a <;> omega

theorem relu_of_nonpos {x : Int} (h : x ≤ 0) : relu x = 0 := by
  rcases relu_cases x with a | a <;> omega

theorem relu_nonneg (x : Int) : 0 ≤ relu x := by
  rcases relu_cases x with a | a <;> omega

theorem relu_scale (q x : Int) (hq : 0 < q) : relu (q * x) = q * relu x := by
  rcases relu_cases x with ⟨a, b⟩ | ⟨a, b⟩
  · rw [b, relu_of_nonneg (Int.mul_nonneg (Int.le_of_lt hq) a)]
  · rw [b, Int.mul_zero, relu_of_nonpos (Int.le_of_lt (Int.mul_neg_of_pos_of_neg hq a))]

theorem relu_split (x : Int) :
    0 ≤ relu x ∧ 0 ≤ relu (-x) ∧ (relu x = 0 ∨ relu (-x) = 0) ∧ x = relu x - relu (-x) := by
  rcases relu_cases x with ⟨a, b⟩ | ⟨a, b⟩ <;> rcases relu_cases (-x) with ⟨c, d⟩ | ⟨c, d⟩ <;>
    refine ⟨by omega, by omega, ?_, by omega⟩ <;> first | (left; omega) | (right; omega)

theorem sumTo_congr (n : Nat) (f g : Nat → Int) (h : ∀ r, r < n → f r = g r) :
    sumTo n f = sumTo n g := by
  induction n with
  | zero => rfl
  | succ n ih =>
    simp only [sumTo]
    rw [ih (fun r hr => h r (Nat.lt_succ_of_lt hr)), h n (Nat.lt_succ_self n)]

theorem sumTo_add (n : Nat) (f g : Nat → Int) :
    sumTo n (fun r => f r + g r) = sumTo n f + sumTo n g := by
  induction n with
  | zero => rfl
  | succ n ih => simp only [sumTo, ih]; omega

theorem sumTo_mul (n : Nat) (c : Int) (f : Nat → Int) :
    sumTo n (fun r => c * f r) = c * sumTo n f := by
  induction n with
  | zero => exact (Int.mul_zero c).symm
  | succ n ih => simp only [sumTo, ih, Int.mul_add]

theorem sumTo_zero (n : Nat) (f : Nat → Int) (h : ∀ r, r < n → f r = 0) : sumTo n f = 0 := by
  induction n with
  | zero => rfl
  | succ n ih =>
    simp only [sumTo]
    rw [ih (fun r hr => h r (Nat.lt_succ_of_lt hr)), h n (Nat.lt_succ_self n)]; rfl

/-- Two functions that agree off `j` have sums that differ by the change at `j`. -/
theorem sumTo_point (n j : Nat) (hj : j < n) (f g : Nat → Int)
    (h : ∀ r, r < n → r ≠ j → f r = g r) : sumTo n f = sumTo n g + (f j - g j) := by
  induction n with
  | zero => omega
  | succ n ih =>
    simp only [sumTo]
    by_cases e : j = n
    · subst e
      rw [sumTo_congr j f g (fun r hr => h r (by omega) (by omega))]; omega
    · rw [ih (by omega) (fun r hr hne => h r (by omega) hne), h n (by omega) (by omega)]; omega

/-- Two functions that agree off `p` and `s`. -/
theorem sumTo_point2 (n p s : Nat) (hp : p < n) (hs : s < n) (hne : p ≠ s) (f g : Nat → Int)
    (h : ∀ r, r < n → r ≠ p → r ≠ s → f r = g r) :
    sumTo n f = sumTo n g + (f p - g p) + (f s - g s) := by
  have a := sumTo_point n p hp f (fun r => if r = p then g r else f r)
    (fun r _ hr => (ite_eq_right hr).symm)
  have b := sumTo_point n s hs (fun r => if r = p then g r else f r) g (fun r hr hr' => by
    by_cases e : r = p
    · exact ite_eq_left e
    · rw [ite_eq_right e]; exact h r hr e hr')
  rw [a, b, ite_eq_left rfl, ite_eq_right (fun e => hne e.symm)]; omega

theorem sumTo_nonneg (n : Nat) (f : Nat → Int) (h : ∀ r, r < n → 0 ≤ f r) : 0 ≤ sumTo n f := by
  induction n with
  | zero => exact Int.le_refl 0
  | succ n ih =>
    have := ih (fun r hr => h r (by omega))
    have := h n (by omega)
    simp only [sumTo]; omega

theorem sumTo_pos (n j : Nat) (hj : j < n) (f : Nat → Int) (h : ∀ r, r < n → 0 ≤ f r)
    (hp : 0 < f j) : 0 < sumTo n f := by
  have a := sumTo_point n j hj f (fun r => if r = j then 0 else f r) (fun r _ hr => (ite_eq_right hr).symm)
  have b := sumTo_nonneg n (fun r => if r = j then 0 else f r) (fun r hr => by
    by_cases e : r = j
    · rw [ite_eq_left e]; exact Int.le_refl 0
    · rw [ite_eq_right e]; exact h r hr)
  rw [ite_eq_left rfl] at a; omega

theorem mul_self_pos {x : Int} (h : x ≠ 0) : 0 < x * x := by
  rcases Int.lt_or_gt_of_ne h with a | a
  · exact Int.mul_pos_of_neg_of_neg a a
  · exact Int.mul_pos a a

theorem mul_self_nonneg (x : Int) : 0 ≤ x * x := by
  by_cases h : x = 0
  · rw [h]; exact Int.le_refl 0
  · exact Int.le_of_lt (mul_self_pos h)

theorem dot_self_pos {d : Nat} {a : Anchor} (h : NonzeroAnchor d a) : 0 < dot d a a := by
  rcases h with ⟨i, hi, hne⟩
  exact sumTo_pos d i hi _ (fun r _ => mul_self_nonneg (a r)) (mul_self_pos hne)

theorem dot_add (d : Nat) (u v a : Nat → Int) :
    dot d (fun i => u i + v i) a = dot d u a + dot d v a := by
  unfold dot
  rw [← sumTo_add]
  exact sumTo_congr d _ _ (fun _ _ => Int.add_mul _ _ _)

theorem dot_mul (d : Nat) (c : Int) (u a : Nat → Int) :
    dot d (fun i => c * u i) a = c * dot d u a := by
  unfold dot
  rw [← sumTo_mul]
  exact sumTo_congr d _ _ (fun _ _ => Int.mul_assoc _ _ _)

theorem dot_comm (d : Nat) (u v : Nat → Int) : dot d u v = dot d v u :=
  sumTo_congr d _ _ (fun _ _ => Int.mul_comm _ _)

/-- An edit moves the preactivation by `E r · a`. -/
theorem pre_eq (H : Host) (E : Edit) (a : Anchor) (r : Nat) :
    pre H E a r = base H a r + dot H.d (E r) a := by
  unfold base pre dot
  rw [← sumTo_add]
  apply sumTo_congr
  intro _ _
  simp only [noEdit, Int.add_zero, Int.add_mul]

theorem base_scale (H : Host) (q : Int) (a : Anchor) (r : Nat) :
    base (H.scale q) a r = q * base H a r := by
  unfold base pre
  rw [← sumTo_mul]
  apply sumTo_congr
  intro _ _
  simp only [Host.scale, noEdit, Int.add_zero, Int.mul_assoc]

theorem sublist_replicate {α : Type} {S : List α} {x : α} {k : Nat} (h : S.Sublist (List.replicate k x)) :
    S = List.replicate S.length x ∧ S.length ≤ k := by
  refine ⟨List.eq_replicate_iff.mpr ⟨rfl, fun y hy => List.eq_of_mem_replicate (h.subset hy)⟩, ?_⟩
  have := h.length_le
  rw [List.length_replicate] at this
  exact this

theorem sublist_cons_replicate {α : Type} {S : List α} {x y : α} {k : Nat}
    (h : S.Sublist (x :: List.replicate k y)) :
    (∃ i, i ≤ k ∧ S = List.replicate i y) ∨ (∃ i, i ≤ k ∧ S = x :: List.replicate i y) := by
  cases h with
  | cons _ h => exact Or.inl ⟨S.length, (sublist_replicate h).2, (sublist_replicate h).1⟩
  | cons_cons _ h =>
    rename_i T
    exact Or.inr ⟨T.length, (sublist_replicate h).2, congrArg (x :: ·) (sublist_replicate h).1⟩

theorem total_replicate (e : Edit) (k : Nat) (r i : Nat) :
    total (List.replicate k e) r i = k * e r i := by
  induction k with
  | zero => exact (Int.zero_mul _).symm
  | succ k ih =>
    simp only [List.replicate_succ, total, ih]
    rw [Int.natCast_add, Int.add_mul, Int.natCast_one, Int.one_mul]; omega

/-- A larger checking size is a weaker requirement. -/
theorem Suffices.mono {H : Host} {A : List Anchor} {k l : Nat} (hkl : k ≤ l) (h : Suffices H A k) :
    Suffices H A l :=
  fun F hF => h F (fun S hS hl => hF S hS (Nat.le_trans hl hkl))

theorem SufficesQ.mono {H : Host} {A : List Anchor} {k l : Nat} (hkl : k ≤ l) (h : SufficesQ H A k) :
    SufficesQ H A l :=
  fun q hq => (h q hq).mono hkl

/-- Scaling weights and edit by `q > 0` scales every output by `q`, so safety does not change. This
is why integer edits of `H.scale q` are the same thing as rational edits of `H`. -/
theorem out_scale (H : Host) (q : Int) (hq : 0 < q) (E : Edit) (a : Anchor) (j : Nat) :
    out (H.scale q) (fun r i => q * E r i) a j = q * out H E a j := by
  unfold out
  rw [← sumTo_mul]
  apply sumTo_congr
  intro r _
  rw [pre_eq, pre_eq, base_scale]
  show H.C j r * relu (q * base H a r + dot H.d (fun i => q * E r i) a) = _
  rw [dot_mul, ← Int.mul_add, relu_scale q _ hq, Int.mul_left_comm]

theorem total_scale (q : Int) (F : List Edit) :
    total (F.map (fun E r i => q * E r i)) = fun r i => q * total F r i := by
  induction F with
  | nil => funext r i; exact (Int.mul_zero q).symm
  | cons e F ih => funext r i; simp only [List.map_cons, total, ih, Int.mul_add]

theorem safe_scale (H : Host) (q : Int) (hq : 0 < q) (A : List Anchor) (F : List Edit) :
    Safe (H.scale q) A (F.map (fun E r i => q * E r i)) ↔ Safe H A F := by
  have z : noEdit = fun r i => q * noEdit r i := by funext r i; exact (Int.mul_zero q).symm
  have k : ∀ a j, out (H.scale q) noEdit a j = q * out H noEdit a j := by
    intro a j; rw [← out_scale H q hq noEdit a j, ← z]
  unfold Safe
  rw [total_scale]
  constructor
  · intro h a ha j hj
    have := h a ha j hj
    rw [out_scale H q hq, k] at this
    exact Int.eq_of_mul_eq_mul_left (by omega) this
  · intro h a ha j hj
    rw [out_scale H q hq, k, h a ha j hj]

end SpliceIndex

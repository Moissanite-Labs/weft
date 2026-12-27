import SpliceIndexSpectrum.Trichotomy
/-! Several anchors. Independent anchors decouple, so their index is the maximum of the
single-anchor values. The hosts at the end attain `1`, `2` and infinity. -/
namespace SpliceIndex

/-! ### Elimination over the integers -/

theorem comb_congr (A : List Anchor) (c c' : Nat → Int) (h : ∀ k, k < A.length → c k = c' k)
    (i : Nat) : comb A c i = comb A c' i := by
  induction A generalizing c c' with
  | nil => rfl
  | cons a A ih =>
    simp only [comb]
    rw [h 0 (Nat.succ_pos _), ih (fun k => c (k+1)) (fun k => c' (k+1))
      (fun k hk => h (k+1) (Nat.succ_lt_succ hk))]

theorem comb_append (A B : List Anchor) (c : Nat → Int) (i : Nat) :
    comb (A ++ B) c i = comb A c i + comb B (fun k => c (k + A.length)) i := by
  induction A generalizing c with
  | nil => exact (Int.zero_add _).symm
  | cons a A ih =>
    simp only [List.cons_append, comb, ih, List.length_cons]
    rw [Int.add_assoc]; rfl

theorem dot_comb_zero (d : Nat) (u : Nat → Int) (B : List Anchor) (hu : ∀ b ∈ B, dot d u b = 0)
    (c : Nat → Int) : dot d u (comb B c) = 0 := by
  induction B generalizing c with
  | nil => exact sumTo_zero _ _ (fun _ _ => Int.mul_zero _)
  | cons b B ih =>
    have := ih (fun x hx => hu x (List.Mem.tail _ hx)) (fun k => c (k+1))
    rw [dot_comm]
    show dot d (fun i => c 0 * b i + comb B (fun k => c (k+1)) i) u = 0
    rw [dot_add d (fun i => c 0 * b i), dot_mul, dot_comm d b, hu b (List.Mem.head _), Int.mul_zero,
      dot_comm, this]; rfl

/-- `a` is a rational combination of the members of `B`. -/
def InSpan (d : Nat) (B : List Anchor) (a : Anchor) : Prop :=
  ∃ D : Int, 0 < D ∧ ∃ c : Nat → Int, ∀ i, i < d → D * a i = comb B c i

theorem InSpan.dot_zero {d : Nat} {B : List Anchor} {a : Anchor} (h : InSpan d B a) (u : Nat → Int)
    (hu : ∀ b ∈ B, dot d u b = 0) : dot d u a = 0 := by
  rcases h with ⟨D, hD, c, e⟩
  have : D * dot d u a = 0 := by
    rw [dot_comm, ← dot_mul, ← dot_comb_zero d u B hu c, dot_comm d u]
    exact sumTo_congr d _ _ (fun i hi => by
      show D * a i * u i = _; rw [e i hi])
  rcases Int.mul_eq_zero.mp this with z | z
  · omega
  · exact z

/-- Either `a` lies in the span of `B`, or an integer functional separates it from `B`. -/
theorem span_or_separate (d : Nat) (B : List Anchor) : ∀ a : Anchor,
    InSpan d B a ∨ ∃ u : Nat → Int, (∀ b ∈ B, dot d u b = 0) ∧ 0 < dot d u a := by
  induction B with
  | nil =>
    intro a
    by_cases h : ∃ i, i < d ∧ a i ≠ 0
    · exact Or.inr ⟨a, fun b hb => absurd hb List.not_mem_nil, dot_self_pos h⟩
    · refine Or.inl ⟨1, by omega, fun _ => 0, fun i hi => ?_⟩
      by_cases z : a i = 0
      · rw [z]; rfl
      · exact absurd ⟨i, hi, z⟩ h
  | cons b B ih =>
    intro a
    rcases ih b with sb | ⟨e, he, eb⟩
    · rcases ih a with ⟨D, hD, c, h⟩ | ⟨u, hu, ua⟩
      · refine Or.inl ⟨D, hD, fun k => if k = 0 then 0 else c (k-1), fun i hi => ?_⟩
        simp only [comb]
        rw [ite_eq_left True.intro, Int.zero_mul, Int.zero_add, h i hi]
        exact comb_congr B _ _ (fun k _ => by
          rw [ite_eq_right (Nat.succ_ne_zero k), Nat.add_sub_cancel]) i
      · refine Or.inr ⟨u, fun x hx => ?_, ua⟩
        rcases List.mem_cons.mp hx with rfl | hx
        · exact sb.dot_zero u hu
        · exact hu x hx
    · rcases ih (fun i => dot d e b * a i + -(dot d e a) * b i) with ⟨D, hD, c, h⟩ | ⟨u, hu, ua⟩
      · refine Or.inl ⟨D * dot d e b, Int.mul_pos hD eb,
          fun k => if k = 0 then D * dot d e a else c (k-1), fun i hi => ?_⟩
        have := h i hi
        rw [Int.mul_add, Int.neg_mul, Int.mul_neg, ← Int.mul_assoc, ← Int.mul_assoc] at this
        simp only [comb]
        rw [ite_eq_left True.intro, comb_congr B (fun k => if k + 1 = 0 then D * dot d e a else c (k + 1 - 1)) c
          (fun k _ => by rw [ite_eq_right (Nat.succ_ne_zero k), Nat.add_sub_cancel]) i]
        omega
      · refine Or.inr ⟨fun i => dot d e b * u i + -(dot d u b) * e i, fun x hx => ?_, ?_⟩
        · rw [dot_add d (fun i => dot d e b * u i), dot_mul, dot_mul]
          rcases List.mem_cons.mp hx with rfl | hx
          · rw [Int.neg_mul, Int.mul_comm]; omega
          · rw [hu x hx, he x hx, Int.mul_zero, Int.mul_zero]; rfl
        · rw [dot_add d (fun i => dot d e b * u i), dot_mul, dot_mul]
          rw [dot_comm, dot_add d (fun i => dot d e b * a i), dot_mul, dot_mul, dot_comm d a,
            dot_comm d b, Int.neg_mul, Int.mul_comm (dot d e a)] at ua
          rw [Int.neg_mul]; exact ua

/-- Independent anchors have dual functionals. -/
theorem dual_functional (d : Nat) (A B : List Anchor) (a : Anchor)
    (h : Independent d (A ++ a :: B)) :
    ∃ u : Nat → Int, (∀ b ∈ A ++ B, dot d u b = 0) ∧ 0 < dot d u a := by
  rcases span_or_separate d (A ++ B) a with ⟨D, hD, c, e⟩ | s
  · exfalso
    have := h (fun k => if k < A.length then c k else if k = A.length then -D else c (k-1))
      (fun i hi => ?_) A.length (by rw [List.length_append, List.length_cons]; omega)
    · rw [ite_eq_right (Nat.lt_irrefl _), ite_eq_left rfl] at this; omega
    · have e := e i hi
      rw [comb_append] at e ⊢
      simp only [comb]
      rw [comb_congr A _ c (fun k hk => by rw [ite_eq_left hk]) i,
        comb_congr B _ (fun k => c (k + A.length)) (fun k _ => by
          rw [ite_eq_right (by omega), ite_eq_right (by omega)]; congr 1; omega) i,
        ite_eq_right (by omega), ite_eq_left (by omega), Int.neg_mul]
      omega
  · exact s

theorem Independent.nonzero {d : Nat} {A : List Anchor} (h : Independent d A) (a : Anchor)
    (ha : a ∈ A) : NonzeroAnchor d a := by
  rcases List.append_of_mem ha with ⟨s, t, rfl⟩
  rcases dual_functional d s t a h with ⟨u, _, p⟩
  by_cases z : ∃ i, i < d ∧ a i ≠ 0
  · exact z
  · have : dot d u a = 0 := sumTo_zero _ _ (fun i hi => by
      by_cases e : a i = 0
      · rw [e, Int.mul_zero]
      · exact absurd ⟨i, hi, e⟩ z)
    exact absurd p (by omega)

/-! ### Decoupling -/

theorem safe_iff_forall (H : Host) (A : List Anchor) (F : List Edit) :
    Safe H A F ↔ ∀ a ∈ A, Safe H [a] F :=
  ⟨fun h a ha b hb => by rw [List.mem_singleton.mp hb]; exact h a ha,
    fun h a ha => h a ha a (List.Mem.head _)⟩

/-- Certificates at single anchors combine, for any anchors. -/
theorem suffices_of_single (H : Host) (A : List Anchor) (k : Nat)
    (h : ∀ a ∈ A, SufficesQ H [a] k) : SufficesQ H A k := by
  intro q hq F hF S hS
  rw [safe_iff_forall]
  exact fun a ha => h a ha q hq F
    (fun T hT hl => (safe_iff_forall _ A T).mp (hF T hT hl) a ha) S hS

/-- With independent anchors, a failure at one anchor extends by zero to all the others. -/
theorem single_of_suffices (H : Host) (A : List Anchor) (hA : Independent H.d A) (k : Nat)
    (h : SufficesQ H A k) (a : Anchor) (ha : a ∈ A) : SufficesQ H [a] k := by
  rcases List.append_of_mem ha with ⟨s, t, rfl⟩
  rcases dual_functional H.d s t a hA with ⟨u, hu, p⟩
  intro q hq F hF S hS
  let g : Edit → Edit := fun E r i => dot H.d (E r) a * u i
  have dots : ∀ (T : List Edit) (b : Anchor) (r : Nat),
      dot H.d (total (T.map g) r) b = dot H.d (total T r) a * dot H.d u b := by
    intro T b r
    induction T with
    | nil => rw [List.map_nil, dot_total_nil, dot_total_nil, Int.zero_mul]
    | cons e T ih =>
      rw [List.map_cons, dot_total_cons, dot_total_cons, ih, Int.add_mul]
      congr 1
      exact dot_mul H.d _ u b
  have key : ∀ T : List Edit, Safe (H.scale (dot H.d u a * q)) (s ++ a :: t) (T.map g) ↔
      Safe (H.scale q) [a] T := by
    intro T
    have at_a : Safe (H.scale (dot H.d u a * q)) [a] (T.map g) ↔ Safe (H.scale q) [a] T := by
      rw [safe_iff_change, safe_iff_change]
      have e : ∀ r, activationChange H a (dot H.d u a * q) (fun r => dot H.d (total (T.map g) r) a) r
          = dot H.d u a * activationChange H a q (fun r => dot H.d (total T r) a) r := by
        intro r
        simp only [activationChange]
        rw [dots, Int.mul_assoc, Int.mul_comm (dot H.d (total T r) a), ← Int.mul_add,
          relu_scale _ _ p, relu_scale _ _ p, Int.mul_sub]
      exact ⟨fun h => (h.congr (fun r _ => e r)).cancel (by omega),
        fun h => (h.mul _).congr (fun r _ => (e r).symm)⟩
    constructor
    · exact fun h => at_a.mp ((safe_iff_forall _ _ _).mp h a ha)
    · intro h
      rw [safe_iff_forall]
      intro b hb
      have off : b ∈ s ++ t → Safe (H.scale (dot H.d u a * q)) [b] (T.map g) := by
        intro mem
        rw [safe_iff_change]
        intro j _
        refine sumTo_zero _ _ (fun r _ => ?_)
        simp only [activationChange]
        rw [dots, hu b mem, Int.mul_zero, Int.add_zero, Int.sub_self, Int.mul_zero]
      rcases List.mem_append.mp hb with m | m
      · exact off (List.mem_append.mpr (Or.inl m))
      · rcases List.mem_cons.mp m with m | m
        · rw [m]; exact at_a.mpr h
        · exact off (List.mem_append.mpr (Or.inr m))
  refine (key S).mp (h _ (Int.mul_pos p hq) (F.map g) ?_ _ (hS.map g))
  intro T hT hl
  rcases List.sublist_map_iff.mp hT with ⟨T', hT', rfl⟩
  rw [List.length_map] at hl
  exact (key T').mpr (hF T' hT' hl)

/-- **Decoupling.** For independent anchors a checking size works exactly when it works at every
single anchor, so the splice index is the maximum of the single-anchor values. -/
theorem independent_suffices_iff (H : Host) (A : List Anchor) (hA : Independent H.d A) (k : Nat) :
    SufficesQ H A k ↔ ∀ a ∈ A, SufficesQ H [a] k :=
  ⟨single_of_suffices H A hA k, suffices_of_single H A k⟩

section independent
variable (H : Host) (A : List Anchor) (hA : Independent H.d A) (hC : NoZeroColumns H)
include hA hC

/-- For independent anchors a finite index is at most two. -/
theorem independent_finite_at_most_two (k : Nat) (hk : 1 ≤ k) (h : SufficesQ H A k) :
    SufficesQ H A 2 :=
  suffices_of_single H A 2 (fun a ha => finite_index_at_most_two H a (hA.nonzero a ha) hC k hk
    (single_of_suffices H A hA k h a ha))

theorem independent_index_one_or_two (h : Nat) (hh : HasIndexQ H A h) : h = 1 ∨ h = 2 := by
  have two := independent_finite_at_most_two H A hA hC h hh.1 hh.2.1
  by_cases c : 2 < h
  · exact absurd two (hh.2.2 2 (Nat.le_succ 1) c)
  · have := hh.1; omega

theorem independent_index_infinite_iff :
    InfiniteIndexQ H A ↔ ¬ ∀ a ∈ A, NoObstruction H a := by
  constructor
  · intro h no
    exact h 2 (Nat.le_succ 1) (suffices_of_single H A 2 (fun a ha =>
      (suffices_two_iff H a (hA.nonzero a ha) hC).mpr (no a ha)))
  · intro no k hk h
    exact no (fun a ha => noObstruction_of_suffices H a (hA.nonzero a ha) hC k hk
      (single_of_suffices H A hA k h a ha))

end independent

/-! ### Hosts that attain the values -/

/-- One row with weights `w`, read out directly. -/
def hostOne (d : Nat) (w : Nat → Int) : Host :=
  { d := d, n := 1, m := 1, W := fun _ i => w i, C := fun _ _ => 1 }

/-- Rows `w` and `0`, readout `[1, -1]`. -/
def hostTwo (d : Nat) (w : Nat → Int) : Host :=
  { d := d, n := 2, m := 1, W := fun r i => if r = 0 then w i else 0,
    C := fun _ r => if r = 0 then 1 else -1 }

/-- Rows `w` and `2 w`, readout `[1, -1]`. -/
def hostInfinite (d : Nat) (w : Nat → Int) : Host :=
  { d := d, n := 2, m := 1, W := fun r i => if r = 0 then w i else 2 * w i,
    C := fun _ r => if r = 0 then 1 else -1 }

theorem hostOne_columns (d : Nat) (w : Nat → Int) : NoZeroColumns (hostOne d w) :=
  fun _ _ => ⟨0, Nat.zero_lt_one, Int.one_ne_zero⟩

theorem two_columns (H : Host) (hm : H.m = 1) (hC : H.C = fun _ r => if r = 0 then 1 else -1) :
    NoZeroColumns H := by
  intro r _
  refine ⟨0, by omega, ?_⟩
  rw [hC]
  by_cases e : r = 0
  · dsimp only; rw [ite_eq_left e]; exact Int.one_ne_zero
  · dsimp only; rw [ite_eq_right e]; decide

theorem base_eq_dot (H : Host) (a : Anchor) (r : Nat) : base H a r = dot H.d (H.W r) a :=
  sumTo_congr _ _ _ (fun i _ => by show (H.W r i + 0) * a i = _; rw [Int.add_zero])

/-- Every functional that vanishes on the anchors where `w` is positive vanishes on all anchors. -/
def PositiveSpanning (d : Nat) (w : Nat → Int) (A : List Anchor) : Prop :=
  ∀ a ∈ A, ∀ u : Nat → Int, (∀ b ∈ A, 0 < dot d w b → dot d u b = 0) → dot d u a = 0

theorem exists_positiveSpanning (d : Nat) (A : List Anchor) :
    ∃ w : Nat → Int, PositiveSpanning d w A := by
  induction A with
  | nil => exact ⟨fun _ => 0, fun a ha => absurd ha List.not_mem_nil⟩
  | cons a A ih =>
    rcases ih with ⟨w, hw⟩
    rcases span_or_separate d (A.filter (fun b => decide (0 < dot d w b))) a with s | ⟨u, hu, ua⟩
    · refine ⟨w, fun x hx v hv => ?_⟩
      have old : ∀ b ∈ A, 0 < dot d w b → dot d v b = 0 :=
        fun b hb p => hv b (List.Mem.tail _ hb) p
      rcases List.mem_cons.mp hx with rfl | hx
      · exact s.dot_zero v (fun b hb => old b (List.mem_filter.mp hb).1
          (of_decide_eq_true (List.mem_filter.mp hb).2))
      · exact hw x hx v old
    · refine ⟨fun i => w i + ((dot d w a).natAbs + 1 : Nat) * u i, fun x hx v hv => ?_⟩
      have old : ∀ b ∈ A, 0 < dot d w b → dot d v b = 0 := by
        intro b hb p
        refine hv b (List.Mem.tail _ hb) ?_
        rw [dot_add, dot_mul, hu b (List.mem_filter.mpr ⟨hb, decide_eq_true p⟩), Int.mul_zero]
        omega
      rcases List.mem_cons.mp hx with rfl | hx
      · refine hv x (List.Mem.head _) ?_
        rw [dot_add, dot_mul]
        have := Int.mul_le_mul_of_nonneg_left (show 1 ≤ dot d u x by omega)
          (show 0 ≤ (((dot d w x).natAbs + 1 : Nat) : Int) by omega)
        omega
      · exact hw x hx v old

/-- A single row that is positive on a spanning set of anchors has index one. -/
theorem hostOne_index (d : Nat) (w : Nat → Int) (A : List Anchor) (hw : PositiveSpanning d w A) :
    HasIndexQ (hostOne d w) A 1 := by
  refine ⟨Nat.le_refl 1, ?_, fun k h1 h2 => absurd h1 (by omega)⟩
  intro q hq F hF S hS
  have out1 : ∀ (E : Edit) (a : Anchor) (j : Nat), out ((hostOne d w).scale q) E a j =
      relu (q * dot d w a + dot d (E 0) a) := by
    intro E a j
    show 0 + 1 * relu (pre ((hostOne d w).scale q) E a 0) = _
    rw [pre_eq, base_scale, base_eq_dot, Int.one_mul, Int.zero_add]; rfl
  have zero : ∀ a, dot d (noEdit 0) a = 0 := fun a => sumTo_zero _ _ (fun _ _ => Int.zero_mul _)
  -- a safe edit is invisible at every anchor
  have single : ∀ e, [e].Sublist F → ∀ a ∈ A, dot d (e 0) a = 0 := by
    intro e he a ha
    refine hw a ha (e 0) (fun b hb p => ?_)
    have safe := hF [e] he (Nat.le_refl 1) b hb 0 Nat.zero_lt_one
    have t : dot d (total [e] 0) b = dot d (e 0) b := dot_total_single (hostOne d w) b e 0
    have pos := Int.mul_pos hq p
    rw [out1, out1, zero, Int.add_zero, t, relu_of_nonneg (x := q * dot d w b) (by omega)] at safe
    rcases relu_cases (q * dot d w b + dot d (e 0) b) with c | c <;> omega
  intro a ha j _
  have sum : dot d (total S 0) a = 0 := by
    have t := dot_total_sign (hostOne d w) a S 0
    have z : ∀ x ∈ S, dot d (x 0) a = 0 := fun x mx =>
      single x ((List.singleton_sublist.mpr mx).trans hS) a ha
    have t1 : 0 ≤ dot d (total S 0) a := t.1 (fun x mx => Int.le_of_eq (z x mx).symm)
    have t2 : dot d (total S 0) a ≤ 0 := t.2 (fun x mx => Int.le_of_eq (z x mx))
    omega
  rw [out1, out1, sum, zero]

/-- The host with rows `a₀` and `2 a₀` has infinite index on every anchor list containing `a₀`. -/
theorem hostInfinite_index (d : Nat) (a₀ : Anchor) (h₀ : NonzeroAnchor d a₀) (A : List Anchor)
    (mem : a₀ ∈ A) : InfiniteIndexQ (hostInfinite d a₀) A := by
  intro k hk h
  have p := dot_self_pos h₀
  have out2 : ∀ (i : Nat) (a : Anchor) (j : Nat), out ((hostInfinite d a₀).scale k)
      (total (List.replicate i (fun _ s => -1 * a₀ s))) a j =
      relu (((k:Int) - i) * dot d a₀ a) - relu ((2 * (k:Int) - i) * dot d a₀ a) := by
    intro i a j
    have e : ∀ r, dot d (total (List.replicate i (fun _ s => -1 * a₀ s)) r) a = -(i * dot d a₀ a) := by
      intro r
      rw [show total (List.replicate i (fun _ s => -1 * a₀ s)) r = fun s => (i * -1) * a₀ s by
        funext s; rw [total_replicate, Int.mul_assoc], dot_mul, Int.mul_neg, Int.mul_one, Int.neg_mul]
    have b0 : base (hostInfinite d a₀) a 0 = dot d a₀ a := base_eq_dot _ a 0
    have b1 : base (hostInfinite d a₀) a 1 = 2 * dot d a₀ a := by
      rw [base_eq_dot]; exact dot_mul d 2 a₀ a
    show 0 + 1 * relu (pre _ _ a 0) + -1 * relu (pre _ _ a 1) = _
    rw [pre_eq, pre_eq, base_scale, base_scale, b0, b1]
    show 0 + 1 * relu (_ + dot d _ a) + -1 * relu (_ + dot d _ a) = _
    rw [e, e, Int.sub_mul, Int.sub_mul, Int.mul_assoc 2, Int.mul_left_comm (k:Int) 2]
    simp only [← Int.sub_eq_add_neg]
    omega
  have base0 : ∀ (a : Anchor) (j : Nat), out ((hostInfinite d a₀).scale k) noEdit a j =
      -(k * relu (dot d a₀ a)) := by
    intro a j
    have := out2 0 a j
    rw [show total (List.replicate 0 _) = noEdit from rfl] at this
    rw [this, show ((0:Nat):Int) = 0 from rfl, Int.sub_zero, Int.sub_zero, relu_scale _ _ (by omega),
      relu_scale _ _ (by omega), Int.mul_assoc]; omega
  have bad := h k (by omega) (List.replicate (k+1) (fun _ s => -1 * a₀ s)) (fun S hS hl => by
    intro a _ j _
    rw [(sublist_replicate hS).1, out2, base0]
    generalize S.length = i at hl
    rcases relu_cases (dot d a₀ a) with ⟨n, e⟩ | ⟨n, e⟩
    · have m1 := Int.mul_nonneg (show 0 ≤ (k:Int) - i by omega) n
      have m2 := Int.mul_nonneg (show 0 ≤ 2 * (k:Int) - i by omega) n
      rw [relu_of_nonneg m1, relu_of_nonneg m2, e, Int.sub_mul, Int.sub_mul, Int.mul_assoc]; omega
    · have m1 := Int.mul_nonneg (show 0 ≤ (k:Int) - i by omega) (show 0 ≤ -dot d a₀ a by omega)
      have m2 := Int.mul_nonneg (show 0 ≤ 2 * (k:Int) - i by omega) (show 0 ≤ -dot d a₀ a by omega)
      rw [Int.mul_neg] at m1 m2
      rw [relu_of_nonpos (by omega), relu_of_nonpos (by omega), e, Int.mul_zero]; rfl)
    _ (List.Sublist.refl _) a₀ mem 0 Nat.zero_lt_one
  rw [out2, base0, relu_of_nonneg (x := dot d a₀ a₀) (by omega)] at bad
  have m1 := Int.mul_nonneg (show 0 ≤ 2 * (k:Int) - ((k+1:Nat):Int) by omega) (Int.le_of_lt p)
  rw [show (k:Int) - ((k+1:Nat):Int) = -1 by omega, relu_of_nonpos (by omega), relu_of_nonneg m1,
    show 2 * (k:Int) - ((k+1:Nat):Int) = k - 1 by omega, Int.sub_mul] at bad
  omega

theorem exists_positive (d : Nat) (A : List Anchor) (hA : Independent d A) :
    ∃ w : Nat → Int, ∀ a ∈ A, 0 < dot d w a := by
  induction A with
  | nil => exact ⟨fun _ => 0, fun a ha => absurd ha List.not_mem_nil⟩
  | cons a A ih =>
    have tail : Independent d A := by
      intro c hc k hk
      have := hA (fun k => if k = 0 then 0 else c (k-1)) (fun i hi => by
        simp only [comb]
        rw [ite_eq_left True.intro, Int.zero_mul, Int.zero_add, ← hc i hi]
        exact comb_congr A _ _ (fun k _ => by
          rw [ite_eq_right (Nat.succ_ne_zero k), Nat.add_sub_cancel]) i) (k+1) (Nat.succ_lt_succ hk)
      rw [ite_eq_right (Nat.succ_ne_zero k), Nat.add_sub_cancel] at this
      exact this
    rcases ih tail with ⟨w, hw⟩
    rcases dual_functional d [] A a hA with ⟨u, hu, ua⟩
    refine ⟨fun i => w i + ((dot d w a).natAbs + 1 : Nat) * u i, fun x hx => ?_⟩
    rw [dot_add, dot_mul]
    rcases List.mem_cons.mp hx with rfl | hx
    · have := Int.mul_le_mul_of_nonneg_left (show 1 ≤ dot d u x by omega)
        (show 0 ≤ (((dot d w x).natAbs + 1 : Nat) : Int) by omega)
      omega
    · rw [hu x hx, Int.mul_zero]; have := hw x hx; omega

/-- A positive row next to a zero row has index two. -/
theorem hostTwo_index (d : Nat) (w : Nat → Int) (A : List Anchor) (hA : Independent d A)
    (hne : A ≠ []) (hw : ∀ a ∈ A, 0 < dot d w a) : HasIndexQ (hostTwo d w) A 2 := by
  have hC : NoZeroColumns (hostTwo d w) := two_columns _ rfl rfl
  have b0 : ∀ a, base (hostTwo d w) a 0 = dot d w a := fun a => base_eq_dot _ a 0
  have b1 : ∀ a, base (hostTwo d w) a 1 = 0 := fun a => by
    rw [base_eq_dot]; exact sumTo_zero _ _ (fun _ _ => Int.zero_mul _)
  have ker : ∀ y, Ker (hostTwo d w) y → y 0 = y 1 := by
    intro y h
    have : 0 + 1 * y 0 + -1 * y 1 = 0 := h 0 Nat.zero_lt_one
    omega
  have rows : ∀ r, r < (hostTwo d w).n → r = 0 ∨ r = 1 := by
    intro r hr
    have : r < 2 := hr
    omega
  have single : ∀ a ∈ A, HasIndexQ (hostTwo d w) [a] 2 := by
    intro a ha
    have p := hw a ha
    refine (index_two_iff _ a (hA.nonzero a ha) hC).mpr ⟨⟨?_, ?_, ?_⟩, ?_⟩
    · intro r hr
      rcases rows r hr with rfl | rfl
      · rw [b0]; omega
      · rw [b1]; exact Int.le_refl 0
    · intro y hy r hr
      have e := ker y hy.1
      have n := hy.2 1 (Nat.lt_succ_self 1) (b1 a)
      rcases rows r hr with rfl | rfl <;> omega
    · intro y hy _ supp r hr
      have e := ker y hy
      have z := supp 0 (Nat.succ_pos 1) (by rw [b0]; omega)
      rcases rows r hr with rfl | rfl <;> omega
    · intro t
      have := t (fun _ => 1) ⟨fun j _ => rfl, fun _ _ _ => Int.le_of_lt Int.one_pos⟩ 0 (Nat.succ_pos 1)
      exact Int.one_ne_zero this
  refine ⟨Nat.le_succ 1, suffices_of_single _ A 2 (fun a ha => (single a ha).2.1), ?_⟩
  intro k h1 h2 suff
  cases A with
  | nil => exact hne rfl
  | cons a A =>
    exact (single a (List.Mem.head _)).2.2 k h1 h2
      (single_of_suffices (hostTwo d w) (a :: A) hA k suff a (List.Mem.head _))

/-- **Theorem 1.** For a nonempty independent list of anchors the splice indices that occur, over all
widths, output dimensions, weights and readouts without zero columns, are `1`, `2` and infinity. -/
theorem independent_spectrum (d : Nat) (A : List Anchor) (hA : Independent d A) (hne : A ≠ []) :
    (∀ H : Host, H.d = d → NoZeroColumns H →
      (∀ h, HasIndexQ H A h → h = 1 ∨ h = 2) ∧
      ((∀ h, ¬ HasIndexQ H A h) → InfiniteIndexQ H A)) ∧
    (∃ H : Host, H.d = d ∧ NoZeroColumns H ∧ HasIndexQ H A 1) ∧
    (∃ H : Host, H.d = d ∧ NoZeroColumns H ∧ HasIndexQ H A 2) ∧
    (∃ H : Host, H.d = d ∧ NoZeroColumns H ∧ InfiniteIndexQ H A) := by
  refine ⟨?_, ?_, ?_, ?_⟩
  · intro H hd hC
    subst hd
    refine ⟨independent_index_one_or_two H A hA hC, fun none k hk suff => ?_⟩
    have two := independent_finite_at_most_two H A hA hC k hk suff
    refine none 2 ⟨Nat.le_succ 1, two, fun l h1 h2 one => ?_⟩
    have e : l = 1 := by omega
    subst e
    exact none 1 ⟨Nat.le_refl 1, one, fun l h1 h2 => absurd h1 (by omega)⟩
  · rcases exists_positiveSpanning d A with ⟨w, hw⟩
    exact ⟨hostOne d w, rfl, hostOne_columns d w, hostOne_index d w A hw⟩
  · rcases exists_positive d A hA with ⟨w, hw⟩
    exact ⟨hostTwo d w, rfl, two_columns _ rfl rfl, hostTwo_index d w A hA hne hw⟩
  · cases A with
    | nil => exact absurd rfl hne
    | cons a A =>
      exact ⟨hostInfinite d a, rfl, two_columns _ rfl rfl,
        hostInfinite_index d a (hA.nonzero a (List.Mem.head _)) _ (List.Mem.head _)⟩

/-- The values one and infinity occur for every list of anchors with a nonzero member. -/
theorem one_and_infinity_occur (d : Nat) (A : List Anchor) (a : Anchor) (ha : a ∈ A)
    (hne : NonzeroAnchor d a) :
    (∃ H : Host, H.d = d ∧ NoZeroColumns H ∧ HasIndexQ H A 1) ∧
    (∃ H : Host, H.d = d ∧ NoZeroColumns H ∧ InfiniteIndexQ H A) := by
  rcases exists_positiveSpanning d A with ⟨w, hw⟩
  exact ⟨⟨hostOne d w, rfl, hostOne_columns d w, hostOne_index d w A hw⟩,
    ⟨hostInfinite d a, rfl, two_columns _ rfl rfl, hostInfinite_index d a hne A ha⟩⟩

end SpliceIndex

import SpliceIndexSpectrum.SingleAnchor
/-! The trichotomy: with independent anchors the splice index is `1`, `2` or infinite. -/
namespace SpliceIndex

/-- None of the three obstructions to a finite index at the anchor `a`:
no strictly negative preactivation, no feasible kernel vector with a negative entry, and no nonzero
nonnegative kernel vector supported where the preactivation is zero. -/
def NoObstruction (H : Host) (a : Anchor) : Prop :=
  (∀ r, r < H.n → 0 ≤ base H a r) ∧
  (∀ y, Feasible H (base H a) y → ∀ r, r < H.n → 0 ≤ y r) ∧
  (∀ y, Ker H y → (∀ r, r < H.n → 0 ≤ y r) → (∀ r, r < H.n → base H a r ≠ 0 → y r = 0) →
    ∀ r, r < H.n → y r = 0)

/-- The feasible kernel cone is zero. -/
def TrivialCone (H : Host) (a : Anchor) : Prop :=
  ∀ y, Feasible H (base H a) y → ∀ r, r < H.n → y r = 0

theorem noObstruction_of_suffices (H : Host) (a : Anchor) (ha : NonzeroAnchor H.d a)
    (hC : NoZeroColumns H) (k : Nat) (hk : 1 ≤ k) (h : SufficesQ H [a] k) : NoObstruction H a := by
  have z : ∀ r, r < H.n → 0 ≤ base H a r := fun r hr =>
    Int.not_lt.mp (fun n => dead_infinite H a ha hC r hr n k hk h)
  refine ⟨z, fun y hy r hr => ?_, fun y ker h0 supp r hr => ?_⟩
  · exact Int.not_lt.mp (fun n => descent_infinite H a ha hC z y hy ⟨r, hr, n⟩ k hk h)
  · by_cases e : y r = 0
    · exact e
    · exact absurd h (relation_infinite H a ha hC y ker h0 supp r hr e k hk)

section finite
variable (H : Host) (a : Anchor) (q : Int) (hq : 0 < q)

/-- Change of the hidden activation of row `r` at `a` caused by the preactivation change `x`. -/
def activationChange (H : Host) (a : Anchor) (q : Int) (x : Nat → Int) (r : Nat) : Int :=
  relu (q * base H a r + x r) - relu (q * base H a r)

theorem safe_iff_change (F : List Edit) : Safe (H.scale q) [a] F ↔
    Ker H (activationChange H a q (fun r => dot H.d (total F r) a)) := by
  rw [safe_one_iff, quiet_iff_ker]; rfl

theorem dot_total_single (e : Edit) (r : Nat) :
    dot H.d (total [e] r) a = dot H.d (e r) a := by
  apply sumTo_congr
  intro i _
  show (e r i + 0) * a i = _
  rw [Int.add_zero]

theorem dot_total_nil (r : Nat) : dot H.d (total [] r) a = 0 :=
  sumTo_zero _ _ (fun _ _ => Int.zero_mul _)

theorem dot_total_cons (e : Edit) (S : List Edit) (r : Nat) :
    dot H.d (total (e :: S) r) a = dot H.d (e r) a + dot H.d (total S r) a :=
  dot_add H.d (e r) (total S r) a

theorem dot_total_sign (S : List Edit) (r : Nat) :
    ((∀ x ∈ S, 0 ≤ dot H.d (x r) a) → 0 ≤ dot H.d (total S r) a) ∧
    ((∀ x ∈ S, dot H.d (x r) a ≤ 0) → dot H.d (total S r) a ≤ 0) := by
  induction S with
  | nil =>
    rw [dot_total_nil]; exact ⟨fun _ => Int.le_refl 0, fun _ => Int.le_refl 0⟩
  | cons e S ih =>
    rw [dot_total_cons]
    constructor
    · intro h
      have := h e (List.Mem.head _)
      have := ih.1 (fun x hx => h x (List.Mem.tail _ hx)); omega
    · intro h
      have := h e (List.Mem.head _)
      have := ih.2 (fun x hx => h x (List.Mem.tail _ hx)); omega

theorem change_feasible (x : Nat → Int)
    (h : Ker H (activationChange H a q x)) :
    Feasible H (base H a) (activationChange H a q x) := by
  refine ⟨h, fun r _ e => ?_⟩
  unfold activationChange
  rw [e, Int.mul_zero, relu_of_nonneg (Int.le_refl 0)]
  have := relu_nonneg (0 + x r); omega

include hq

/-- On a positive row a nonnegative activation change is the preactivation change itself. -/
theorem change_pos (r : Nat) (p : 0 < base H a r) (x : Nat → Int)
    (h : 0 ≤ activationChange H a q x r) : 0 ≤ x r := by
  unfold activationChange at h
  have := Int.mul_pos hq p
  rw [relu_of_nonneg (Int.le_of_lt this)] at h
  rcases relu_cases (q * base H a r + x r) with c | c <;> omega

/-- Without obstructions, checking pairs certifies every family. -/
theorem suffices_two (h : NoObstruction H a) : Suffices (H.scale q) [a] 2 := by
  intro F hF S
  have single : ∀ e, [e].Sublist F → ∀ r, r < H.n →
      0 ≤ activationChange H a q (fun r => dot H.d (e r) a) r := by
    intro e he
    have := (safe_iff_change H a q [e]).mp (hF [e] he (Nat.le_succ 1))
    exact h.2.1 _ (change_feasible H a q _ (by
      simpa only [dot_total_single] using this))
  have pos : ∀ e, [e].Sublist F → ∀ r, r < H.n → 0 < base H a r → 0 ≤ dot H.d (e r) a :=
    fun e he r hr p => change_pos H a q hq r p (fun r => dot H.d (e r) a) (single e he r hr)
  -- two members never have opposite signs on a zero row
  have pair : ∀ e x, [e, x].Sublist F → ∀ r, r < H.n → base H a r = 0 →
      relu (dot H.d (e r) a) + relu (dot H.d (x r) a) =
        relu (dot H.d (e r) a + dot H.d (x r) a) := by
    intro e x hex r hr z
    have he : [e].Sublist F := (List.Sublist.cons_cons e (List.nil_sublist [x])).trans hex
    have hx : [x].Sublist F := (List.sublist_cons_self e [x]).trans hex
    have k1 := (safe_iff_change H a q [e]).mp (hF [e] he (Nat.le_succ 1))
    have k2 := (safe_iff_change H a q [x]).mp (hF [x] hx (Nat.le_succ 1))
    have k3 := (safe_iff_change H a q [e, x]).mp (hF [e, x] hex (Nat.le_refl 2))
    simp only [dot_total_cons, dot_total_nil, Int.add_zero] at k1 k2 k3
    have w := h.2.2 _ ((k1.add k2).add (k3.mul (-1))) (fun s hs => ?_) (fun s hs hne => ?_) r hr
    · simp only [activationChange, z, Int.mul_zero, Int.zero_add] at w
      have : relu 0 = 0 := rfl
      omega
    · by_cases c : base H a s = 0
      · simp only [activationChange, c, Int.mul_zero, Int.zero_add]
        have : relu 0 = 0 := rfl
        rcases relu_cases (dot H.d (e s) a) with c1 | c1 <;>
        rcases relu_cases (dot H.d (x s) a) with c2 | c2 <;>
        rcases relu_cases (dot H.d (e s) a + dot H.d (x s) a) with c3 | c3 <;> omega
      · have p : 0 < base H a s := by have := h.1 s hs; omega
        have p1 := pos e he s hs p
        have p2 := pos x hx s hs p
        have p3 := Int.mul_pos hq p
        simp only [activationChange]
        rw [relu_of_nonneg (x := q * base H a s) (by omega), relu_of_nonneg (by omega),
          relu_of_nonneg (by omega), relu_of_nonneg (by omega)]
        omega
    · have p : 0 < base H a s := by have := h.1 s hs; omega
      have p1 := pos e he s hs p
      have p2 := pos x hx s hs p
      have p3 := Int.mul_pos hq p
      simp only [activationChange]
      rw [relu_of_nonneg (x := q * base H a s) (by omega), relu_of_nonneg (by omega),
        relu_of_nonneg (by omega), relu_of_nonneg (by omega)]
      omega
  induction S with
  | nil => intro hS; exact hF [] hS (Nat.zero_le 2)
  | cons e S ih =>
    intro hS
    have hS' : S.Sublist F := (List.sublist_cons_self e S).trans hS
    have he : [e].Sublist F := (List.Sublist.cons_cons e (List.nil_sublist S)).trans hS
    have k1 := (safe_iff_change H a q [e]).mp (hF [e] he (Nat.le_succ 1))
    have k2 := (safe_iff_change H a q S).mp (ih hS')
    rw [safe_iff_change]
    refine (k1.add k2).congr (fun r hr => ?_)
    have hx : ∀ x ∈ S, [e, x].Sublist F := fun x hx =>
      (List.Sublist.cons_cons e (List.singleton_sublist.mpr hx)).trans hS
    simp only [activationChange, dot_total_cons, dot_total_nil, Int.add_zero]
    by_cases c : base H a r = 0
    · rw [c, Int.mul_zero]
      simp only [Int.zero_add, show relu 0 = 0 from rfl]
      have signs : ∀ x ∈ S, (0 < dot H.d (e r) a → 0 ≤ dot H.d (x r) a) ∧
          (dot H.d (e r) a < 0 → dot H.d (x r) a ≤ 0) := by
        intro x mx
        have := pair e x (hx x mx) r hr c
        rcases relu_cases (dot H.d (e r) a) with c1 | c1 <;>
        rcases relu_cases (dot H.d (x r) a) with c2 | c2 <;>
        rcases relu_cases (dot H.d (e r) a + dot H.d (x r) a) with c3 | c3 <;>
        constructor <;> intro _ <;> omega
      have t := dot_total_sign H a S r
      by_cases p : 0 < dot H.d (e r) a
      · have := t.1 (fun x mx => (signs x mx).1 p)
        rw [relu_of_nonneg (x := dot H.d (e r) a) (by omega), relu_of_nonneg (by omega),
          relu_of_nonneg (by omega)]
        omega
      · by_cases n : dot H.d (e r) a < 0
        · have := t.2 (fun x mx => (signs x mx).2 n)
          rw [relu_of_nonpos (x := dot H.d (e r) a) (by omega), relu_of_nonpos (by omega),
            relu_of_nonpos (by omega)]
          omega
        · have e0 : dot H.d (e r) a = 0 := by omega
          rw [e0, Int.zero_add, show relu 0 = 0 from rfl]; omega
    · have p : 0 < base H a r := by have := h.1 r hr; omega
      have p1 := pos e he r hr p
      have p2 := (dot_total_sign H a S r).1 (fun x mx =>
        pos x ((List.singleton_sublist.mpr mx).trans hS') r hr p)
      have p3 := Int.mul_pos hq p
      rw [relu_of_nonneg (x := q * base H a r) (by omega), relu_of_nonneg (by omega),
        relu_of_nonneg (by omega), relu_of_nonneg (by omega)]
      omega

/-- With a trivial cone, individual checks certify every family. -/
theorem suffices_one (z : ∀ r, r < H.n → 0 ≤ base H a r) (h : TrivialCone H a) :
    Suffices (H.scale q) [a] 1 := by
  intro F hF S hS
  have single : ∀ e, [e].Sublist F → ∀ r, r < H.n →
      (0 < base H a r → dot H.d (e r) a = 0) ∧ dot H.d (e r) a ≤ 0 := by
    intro e he r hr
    have k := (safe_iff_change H a q [e]).mp (hF [e] he (Nat.le_refl 1))
    simp only [dot_total_single] at k
    have v := h _ (change_feasible H a q _ k) r hr
    simp only [activationChange] at v
    have g := Int.mul_nonneg (Int.le_of_lt hq) (z r hr)
    rw [relu_of_nonneg g] at v
    constructor
    · intro p
      have := Int.mul_pos hq p
      rcases relu_cases (q * base H a r + dot H.d (e r) a) with c | c <;> omega
    · rcases relu_cases (q * base H a r + dot H.d (e r) a) with c | c <;> omega
  have mem : ∀ x ∈ S, [x].Sublist F := fun x mx => (List.singleton_sublist.mpr mx).trans hS
  rw [safe_iff_change]
  intro j _
  refine sumTo_zero _ _ (fun r hr => ?_)
  have g := Int.mul_nonneg (Int.le_of_lt hq) (z r hr)
  have t := dot_total_sign H a S r
  have t2 := t.2 (fun x mx => (single x (mem x mx) r hr).2)
  have : activationChange H a q (fun r => dot H.d (total S r) a) r = 0 := by
    simp only [activationChange]
    by_cases p : 0 < base H a r
    · have t1 := t.1 (fun x mx => by rw [(single x (mem x mx) r hr).1 p]; exact Int.le_refl 0)
      rw [relu_of_nonneg g, relu_of_nonneg (by omega)]; omega
    · have e : base H a r = 0 := by have := z r hr; omega
      rw [e, Int.mul_zero, relu_of_nonpos (by omega), relu_of_nonpos (Int.le_refl 0)]; rfl
  rw [this, Int.mul_zero]

end finite

/-- If individual checks suffice, the feasible kernel cone is zero. -/
theorem trivialCone_of_suffices_one (H : Host) (a : Anchor) (ha : NonzeroAnchor H.d a)
    (hC : NoZeroColumns H) (h : SufficesQ H [a] 1) : TrivialCone H a := by
  have no := noObstruction_of_suffices H a ha hC 1 (Nat.le_refl 1) h
  intro y hy
  have y0 := no.2.1 y hy
  by_cases c : ∃ j, j < H.n ∧ base H a j = 0 ∧ y j ≠ 0
  · rcases c with ⟨j, hj, zj, hne⟩
    exfalso
    have yj : 0 < y j := by have := y0 j hj; omega
    have quiet1 : Quiet H (fun r => 1 * base H a r) y := by
      rw [quiet_iff_ker]
      refine hy.1.congr (fun r hr => ?_)
      have := no.1 r hr; have := y0 r hr
      rw [relu_of_nonneg (by omega), relu_of_nonneg (by omega)]; omega
    have quiet2 : Quiet H (fun r => 1 * base H a r) (fun r => if r = j then -y j else 0) := by
      rw [quiet_iff_ker]
      intro i _
      refine sumTo_zero _ _ (fun r _ => ?_)
      dsimp only
      by_cases e : r = j
      · subst e
        rw [ite_eq_left rfl, zj, relu_of_nonpos (by omega), relu_of_nonpos (by omega)]
        exact Int.mul_zero _
      · rw [ite_eq_right e, Int.add_zero, Int.sub_self, Int.mul_zero]
    refine not_suffices_of_changes H a ha 1 (by omega) 1 [y, fun r => if r = j then -y j else 0]
      ?_ ?_ h
    · intro S hS hl
      have one : ∀ x : Nat → Int, Quiet H (fun r => 1 * base H a r) x →
          Quiet H (fun r => 1 * base H a r) (vtotal [x]) :=
        fun x hx => hx.congr (fun r _ => (Int.add_zero _).symm)
      have nil : Quiet H (fun r => 1 * base H a r) (vtotal []) := by
        intro i _
        exact sumTo_congr _ _ _ (fun r _ => by rw [show vtotal [] r = 0 from rfl, Int.add_zero])
      match S, hS, hl with
      | [], _, _ => exact nil
      | [x], hS, _ =>
        rcases List.mem_cons.mp (List.singleton_sublist.mp hS) with e | e
        · subst e; exact one _ quiet1
        · rw [List.mem_singleton.mp e]; exact one _ quiet2
    · rw [quiet_iff_ker]
      intro k
      have k := (hy.1.mul (-1)).add k
      have := ker_single hC hj (fun r hr hne' => by
        show -1 * y r + (relu (1 * base H a r + (y r + ((if r = j then -y j else 0) + 0))) - _) = 0
        have := no.1 r hr; have := y0 r hr
        rw [ite_eq_right hne', relu_of_nonneg (by omega), relu_of_nonneg (by omega)]; omega) k
      simp only [vtotal, ite_eq_left, zj] at this
      rw [relu_of_nonneg (by omega), relu_of_nonneg (by omega)] at this
      omega
  · -- `y` vanishes on the zero rows, so `-y` is feasible too
    have z : ∀ r, r < H.n → base H a r = 0 → y r = 0 := by
      intro r hr e
      by_cases f : y r = 0
      · exact f
      · exact absurd ⟨r, hr, e, f⟩ c
    have neg := no.2.1 (fun r => -1 * y r) ⟨hy.1.mul (-1), fun r hr e => by
      show 0 ≤ -1 * y r
      rw [z r hr e]; exact Int.le_refl 0⟩
    intro r hr
    have := neg r hr; have := y0 r hr; omega

/-! ### The single-anchor theorem -/

section single
variable (H : Host) (a : Anchor) (ha : NonzeroAnchor H.d a) (hC : NoZeroColumns H)
include ha hC

theorem suffices_two_iff : SufficesQ H [a] 2 ↔ NoObstruction H a :=
  ⟨noObstruction_of_suffices H a ha hC 2 (Nat.le_succ 1), fun h q hq => suffices_two H a q hq h⟩

/-- The index is infinite exactly when one of the three obstructions is present. -/
theorem index_infinite_iff : InfiniteIndexQ H [a] ↔ ¬ NoObstruction H a :=
  ⟨fun h no => h 2 (Nat.le_succ 1) ((suffices_two_iff H a ha hC).mpr no),
    fun no k hk h => no (noObstruction_of_suffices H a ha hC k hk h)⟩

/-- The index is one exactly when no preactivation is negative and the feasible cone is zero. -/
theorem index_one_iff : HasIndexQ H [a] 1 ↔
    (∀ r, r < H.n → 0 ≤ base H a r) ∧ TrivialCone H a :=
  ⟨fun h => ⟨(noObstruction_of_suffices H a ha hC 1 (Nat.le_refl 1) h.2.1).1,
      trivialCone_of_suffices_one H a ha hC h.2.1⟩,
    fun h => ⟨Nat.le_refl 1, fun q hq => suffices_one H a q hq h.1 h.2,
      fun k h1 h2 => absurd h1 (by omega)⟩⟩

/-- The index is two exactly when no obstruction is present and the feasible cone is not zero. -/
theorem index_two_iff : HasIndexQ H [a] 2 ↔ NoObstruction H a ∧ ¬ TrivialCone H a := by
  constructor
  · intro h
    have no := (suffices_two_iff H a ha hC).mp h.2.1
    exact ⟨no, fun t => h.2.2 1 (Nat.le_refl 1) (Nat.lt_succ_self 1)
      (fun q hq => suffices_one H a q hq no.1 t)⟩
  · intro h
    refine ⟨Nat.le_succ 1, (suffices_two_iff H a ha hC).mpr h.1, fun k h1 h2 suff => h.2 ?_⟩
    have e : k = 1 := by omega
    subst e
    exact trivialCone_of_suffices_one H a ha hC suff

/-- A finite checking size, however large, already forces the checking size two. -/
theorem finite_index_at_most_two (k : Nat) (hk : 1 ≤ k) (h : SufficesQ H [a] k) :
    SufficesQ H [a] 2 :=
  (suffices_two_iff H a ha hC).mpr (noObstruction_of_suffices H a ha hC k hk h)

end single

end SpliceIndex

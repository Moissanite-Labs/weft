import SpliceIndexSpectrum.Basic
/-! One nonzero anchor. Safety only depends on the vector of preactivation changes. The three
obstructions below give failures of every length, and their absence bounds the index by two. -/
namespace SpliceIndex

/-- The change `y` of the preactivations `z` changes no output. -/
def Quiet (H : Host) (z y : Nat → Int) : Prop :=
  ∀ j, j < H.m → sumTo H.n (fun r => H.C j r * relu (z r + y r)) =
    sumTo H.n (fun r => H.C j r * relu (z r))

def vtotal : List (Nat → Int) → Nat → Int
  | [], _ => 0
  | y :: Y, r => y r + vtotal Y r

instance (H : Host) (y : Nat → Int) : Decidable (Ker H y) :=
  inferInstanceAs (Decidable (∀ j, j < H.m → sumTo H.n (fun r => H.C j r * y r) = 0))

theorem Ker.congr {H : Host} {x y : Nat → Int} (h : ∀ r, r < H.n → x r = y r) (hx : Ker H x) :
    Ker H y := by
  intro j hj
  rw [← hx j hj]
  exact sumTo_congr H.n _ _ (fun r hr => by rw [h r hr])

theorem Ker.mul {H : Host} {y : Nat → Int} (c : Int) (h : Ker H y) : Ker H (fun r => c * y r) := by
  intro j hj
  have : sumTo H.n (fun r => H.C j r * (c * y r)) = c * sumTo H.n (fun r => H.C j r * y r) := by
    rw [← sumTo_mul]; exact sumTo_congr H.n _ _ (fun r _ => Int.mul_left_comm _ _ _)
  rw [this, h j hj, Int.mul_zero]

theorem Ker.cancel {H : Host} {y : Nat → Int} {c : Int} (hc : c ≠ 0) (h : Ker H (fun r => c * y r)) :
    Ker H y := by
  intro j hj
  have : sumTo H.n (fun r => H.C j r * (c * y r)) = c * sumTo H.n (fun r => H.C j r * y r) := by
    rw [← sumTo_mul]; exact sumTo_congr H.n _ _ (fun r _ => Int.mul_left_comm _ _ _)
  rcases Int.mul_eq_zero.mp (this.symm.trans (h j hj)) with e | e
  · exact absurd e hc
  · exact e

theorem Ker.add {H : Host} {x y : Nat → Int} (hx : Ker H x) (hy : Ker H y) :
    Ker H (fun r => x r + y r) := by
  intro j hj
  have : sumTo H.n (fun r => H.C j r * (x r + y r)) =
      sumTo H.n (fun r => H.C j r * x r) + sumTo H.n (fun r => H.C j r * y r) := by
    rw [← sumTo_add]; exact sumTo_congr H.n _ _ (fun r _ => Int.mul_add _ _ _)
  rw [this, hx j hj, hy j hj]; rfl

theorem quiet_iff_ker (H : Host) (z y : Nat → Int) :
    Quiet H z y ↔ Ker H (fun r => relu (z r + y r) - relu (z r)) := by
  have key : ∀ j, sumTo H.n (fun r => H.C j r * relu (z r + y r)) =
      sumTo H.n (fun r => H.C j r * (relu (z r + y r) - relu (z r))) +
        sumTo H.n (fun r => H.C j r * relu (z r)) := by
    intro j
    rw [← sumTo_add]
    exact sumTo_congr H.n _ _ (fun r _ => by rw [← Int.mul_add, Int.sub_add_cancel])
  constructor
  · intro h j hj
    have a := h j hj
    rw [key j] at a
    show sumTo H.n (fun r => H.C j r * (relu (z r + y r) - relu (z r))) = 0
    omega
  · intro h j hj
    rw [key j, h j hj]; exact Int.zero_add _

/-- `Quiet` only looks at rows below `n`. -/
theorem Quiet.congr {H : Host} {z y y' : Nat → Int} (h : ∀ r, r < H.n → y r = y' r)
    (hy : Quiet H z y) : Quiet H z y' := by
  rw [quiet_iff_ker] at hy ⊢
  exact hy.congr (fun r hr => by rw [h r hr])

/-- A single nonzero coordinate is visible, because no column of the readout is zero. -/
theorem ker_single {H : Host} (hC : NoZeroColumns H) {v : Nat → Int} {j : Nat} (hj : j < H.n)
    (hv : ∀ r, r < H.n → r ≠ j → v r = 0) (h : Ker H v) : v j = 0 := by
  rcases hC j hj with ⟨i, hi, hne⟩
  have a := h i hi
  have b := sumTo_point H.n j hj (fun r => H.C i r * v r) (fun _ => 0)
    (fun r hr hr' => by rw [hv r hr hr', Int.mul_zero])
  rw [sumTo_zero H.n (fun _ => 0) (fun _ _ => rfl), a] at b
  rcases Int.mul_eq_zero.mp (show H.C i j * v j = 0 by omega) with c | c
  · exact absurd c hne
  · exact c

/-! ### Reduction to vectors of preactivation changes -/

theorem safe_one_iff (H : Host) (q : Int) (a : Anchor) (F : List Edit) :
    Safe (H.scale q) [a] F ↔
      Quiet H (fun r => q * base H a r) (fun r => dot H.d (total F r) a) := by
  have k : ∀ (E : Edit) (j : Nat), out (H.scale q) E a j =
      sumTo H.n (fun r => H.C j r * relu (q * base H a r + dot H.d (E r) a)) := by
    intro E j
    apply sumTo_congr
    intro r _
    rw [pre_eq, base_scale]; rfl
  have z : ∀ r, dot H.d (noEdit r) a = 0 := fun r => sumTo_zero _ _ (fun _ _ => Int.zero_mul _)
  constructor
  · intro h j hj
    have := h a (List.Mem.head _) j hj
    rw [k, k] at this
    simp only [z, Int.add_zero] at this
    exact this
  · intro h b hb j hj
    rcases List.mem_singleton.mp hb with rfl
    rw [k, k]
    simp only [z, Int.add_zero]
    exact h j hj

/-- The edit whose effect at `a` is `(a · a) y`. -/
def lift (a : Anchor) (y : Nat → Int) : Edit := fun r i => y r * a i

theorem dot_total_lift (d : Nat) (a : Anchor) (Y : List (Nat → Int)) (r : Nat) :
    dot d (total (Y.map (lift a)) r) a = dot d a a * vtotal Y r := by
  induction Y with
  | nil => rw [show vtotal [] r = 0 from rfl, Int.mul_zero]; exact sumTo_zero _ _ (fun _ _ => Int.zero_mul _)
  | cons y Y ih =>
    show dot d (fun i => lift a y r i + total (Y.map (lift a)) r i) a = _
    rw [dot_add, ih]
    show dot d (fun i => y r * a i) a + _ = dot d a a * (y r + vtotal Y r)
    rw [dot_mul, Int.mul_add, Int.mul_comm (y r)]

/-- A failing family of preactivation changes lifts to a failing family of edits. -/
theorem not_suffices_of_changes (H : Host) (a : Anchor) (ha : NonzeroAnchor H.d a) (q : Int)
    (hq : 0 < q) (k : Nat) (Y : List (Nat → Int))
    (small : ∀ S : List (Nat → Int), S.Sublist Y → S.length ≤ k →
      Quiet H (fun r => q * base H a r) (vtotal S))
    (big : ¬ Quiet H (fun r => q * base H a r) (vtotal Y)) : ¬ SufficesQ H [a] k := by
  have s := dot_self_pos ha
  have key : ∀ S : List (Nat → Int), Safe (H.scale (dot H.d a a * q)) [a] (S.map (lift a)) ↔
      Quiet H (fun r => q * base H a r) (vtotal S) := by
    intro S
    rw [safe_one_iff, quiet_iff_ker, quiet_iff_ker]
    have e : ∀ r, relu (dot H.d a a * q * base H a r + dot H.d (total (S.map (lift a)) r) a) -
        relu (dot H.d a a * q * base H a r) =
        dot H.d a a * (relu (q * base H a r + vtotal S r) - relu (q * base H a r)) := by
      intro r
      rw [dot_total_lift, Int.mul_assoc, ← Int.mul_add, relu_scale _ _ s, relu_scale _ _ s,
        Int.mul_sub]
    constructor
    · intro h
      exact (h.congr (fun r _ => e r)).cancel (by omega)
    · intro h
      exact (h.mul (dot H.d a a)).congr (fun r _ => (e r).symm)
  intro h
  refine big ((key Y).mp (h _ (Int.mul_pos s hq) (Y.map (lift a)) ?_ _ (List.Sublist.refl _)))
  intro S hS hl
  rcases List.sublist_map_iff.mp hS with ⟨T, hT, rfl⟩
  rw [List.length_map] at hl
  exact (key T).mpr (small T hT hl)

theorem vtotal_replicate (y : Nat → Int) (k r : Nat) :
    vtotal (List.replicate k y) r = k * y r := by
  induction k with
  | zero => exact (Int.zero_mul _).symm
  | succ k ih =>
    simp only [List.replicate_succ, vtotal, ih]
    rw [Int.natCast_add, Int.add_mul, Int.natCast_one, Int.one_mul]; omega

/-! ### First obstruction: a strictly negative preactivation -/

theorem dead_infinite (H : Host) (a : Anchor) (ha : NonzeroAnchor H.d a) (hC : NoZeroColumns H)
    (j : Nat) (hj : j < H.n) (hz : base H a j < 0) : InfiniteIndexQ H [a] := by
  intro k hk
  refine not_suffices_of_changes H a ha k (by omega) k
    (List.replicate (k+1) (fun r => if r = j then -base H a j else 0)) ?_ ?_
  · intro S hS hl
    rw [(sublist_replicate hS).1, quiet_iff_ker]
    refine Ker.congr (x := fun _ => 0) (fun r _ => ?_)
      (fun i _ => sumTo_zero _ _ (fun _ _ => Int.mul_zero _))
    rw [vtotal_replicate]
    by_cases e : r = j
    · subst e
      rw [ite_eq_left rfl]
      have := Int.mul_le_mul_of_nonneg_right (show (S.length : Int) ≤ k by omega)
        (show 0 ≤ -base H a r by omega)
      have h1 := Int.mul_neg (k : Int) (base H a r)
      have h2 := Int.mul_nonneg (show 0 ≤ (k : Int) by omega) (show 0 ≤ -base H a r by omega)
      rw [relu_of_nonpos (by omega), relu_of_nonpos (by omega)]; rfl
    · rw [ite_eq_right e, Int.mul_zero, Int.add_zero, Int.sub_self]
  · rw [quiet_iff_ker]
    intro h
    have v := ker_single hC hj (fun r _ hr => by
      show relu (_ + vtotal _ r) - _ = 0
      rw [vtotal_replicate, ite_eq_right hr, Int.mul_zero, Int.add_zero, Int.sub_self]) h
    simp only [vtotal_replicate, ite_eq_left] at v
    have h1 := Int.mul_neg (k : Int) (base H a j)
    have h2 := Int.mul_nonneg (show 0 ≤ (k : Int) by omega) (show 0 ≤ -base H a j by omega)
    rw [Int.natCast_add, Int.add_mul, Int.natCast_one, Int.one_mul, relu_of_nonneg (by omega),
      relu_of_nonpos (by omega)] at v
    omega

/-! ### Second obstruction: a positive relation proportional to the preactivations -/

/-- `ρ ≥ 0` is a nonzero kernel vector and the preactivations on its support are a common multiple
of it. One exceptional edit switches the support off, and `k` ordinary steps switch exactly one
coordinate back on. -/
theorem balanced_infinite (H : Host) (a : Anchor) (ha : NonzeroAnchor H.d a) (hC : NoZeroColumns H)
    (ρ : Nat → Int) (hρ : ∀ r, r < H.n → 0 ≤ ρ r) (ker : Ker H ρ) (j : Nat) (hj : j < H.n)
    (pos : 0 < ρ j) (q M : Int) (hq : 0 < q) (hM : 0 ≤ M)
    (hz : ∀ r, r < H.n → 0 < ρ r → q * base H a r = M * ρ r) : InfiniteIndexQ H [a] := by
  intro k hk
  -- the change of `relu` after the exceptional edit and `i` ordinary steps
  have step : ∀ i, i ≤ k → ∀ r, r < H.n →
      relu (q * base H a r + ((if r = j then -(M + 2*k - 1) * ρ r else -(M + 2*k + 2) * ρ r)
        + i * (2 * ρ r))) - relu (q * base H a r) =
      -M * ρ r + (if r = j then (if i = k then ρ j else 0) else 0) := by
    intro i hi r hr
    by_cases p : 0 < ρ r
    · rw [hz r hr p]
      have m0 := Int.mul_nonneg hM (Int.le_of_lt p)
      rw [relu_of_nonneg m0]
      have t1 : (i:Int) * (2 * ρ r) = 2 * (i * ρ r) := Int.mul_left_comm _ _ _
      have t2 : -M * ρ r = -(M * ρ r) := Int.neg_mul _ _
      by_cases e : r = j
      · rw [ite_eq_left e, ite_eq_left e]
        have t3 : -(M + 2*k - 1) * ρ r = -(M * ρ r) - 2 * (k * ρ r) + ρ r := by
          rw [Int.neg_mul, Int.sub_mul, Int.add_mul, Int.one_mul, Int.mul_assoc]; omega
        by_cases c : i = k
        · rw [ite_eq_left c, ← e, t3, t1, t2, c, relu_of_nonneg (by omega)]; omega
        · have := Int.mul_le_mul_of_nonneg_right (show (i:Int) + 1 ≤ k by omega) (Int.le_of_lt p)
          rw [Int.add_mul, Int.one_mul] at this
          rw [ite_eq_right c, t3, t1, t2, relu_of_nonpos (by omega)]; omega
      · rw [ite_eq_right e, ite_eq_right e]
        have t3 : -(M + 2*k + 2) * ρ r = -(M * ρ r) - 2 * (k * ρ r) - 2 * ρ r := by
          rw [Int.neg_mul, Int.add_mul, Int.add_mul, Int.mul_assoc]; omega
        have := Int.mul_le_mul_of_nonneg_right (show (i:Int) ≤ k by omega) (Int.le_of_lt p)
        rw [t3, t1, t2, relu_of_nonpos (by omega)]; omega
    · have z : ρ r = 0 := by have := hρ r hr; omega
      have e : r ≠ j := by intro e; subst e; exact p pos
      rw [ite_eq_right e, ite_eq_right e, z]
      simp only [Int.mul_zero, Int.add_zero, Int.sub_self]
  have quietX : ∀ i, i ≤ k → ∀ Z : Nat → Int,
      (∀ r, r < H.n → Z r = (if r = j then -(M + 2*k - 1) * ρ r else -(M + 2*k + 2) * ρ r)
        + i * (2 * ρ r)) →
      (Quiet H (fun r => q * base H a r) Z ↔
        Ker H (fun r => -M * ρ r + (if r = j then (if i = k then ρ j else 0) else 0))) := by
    intro i hi Z hZ
    rw [quiet_iff_ker]
    exact ⟨fun h => h.congr (fun r hr => by rw [hZ r hr, step i hi r hr]),
      fun h => h.congr (fun r hr => by rw [hZ r hr, step i hi r hr])⟩
  refine not_suffices_of_changes H a ha q hq k
    ((fun r => if r = j then -(M + 2*k - 1) * ρ r else -(M + 2*k + 2) * ρ r) ::
      List.replicate k (fun r => 2 * ρ r)) ?_ ?_
  · intro S hS hl
    rcases sublist_cons_replicate hS with ⟨i, _, e⟩ | ⟨i, hi, e⟩
    · subst e
      rw [quiet_iff_ker]
      refine (ker.mul (i * 2)).congr (fun r hr => ?_)
      rw [vtotal_replicate, ← Int.mul_assoc]
      have t := Int.mul_nonneg (show 0 ≤ (i:Int) * 2 by omega) (hρ r hr)
      by_cases p : 0 < ρ r
      · have m0 := Int.mul_nonneg hM (Int.le_of_lt p)
        rw [hz r hr p, relu_of_nonneg (by omega), relu_of_nonneg m0]; omega
      · have z : ρ r = 0 := by have := hρ r hr; omega
        rw [z, Int.mul_zero, Int.add_zero, Int.sub_self]
    · subst e
      rw [List.length_cons, List.length_replicate] at hl
      refine (quietX i hi _ (fun r _ => by simp only [vtotal, vtotal_replicate])).mpr ?_
      refine (ker.mul (-M)).congr (fun r _ => ?_)
      rw [ite_eq_right (show i ≠ k by omega)]
      split <;> omega
  · intro h
    have h := (quietX k (Nat.le_refl k) _ (fun r _ => by simp only [vtotal, vtotal_replicate])).mp h
    have h := (ker.mul M).add h
    have := ker_single hC hj (fun r _ hr => by
      show M * ρ r + (-M * ρ r + _) = 0
      rw [ite_eq_right hr, Int.neg_mul]; omega) h
    simp only [ite_eq_left] at this
    rw [Int.neg_mul] at this
    omega

/-- A nonzero nonnegative kernel vector supported where the preactivation is zero. -/
theorem relation_infinite (H : Host) (a : Anchor) (ha : NonzeroAnchor H.d a) (hC : NoZeroColumns H)
    (y : Nat → Int) (ker : Ker H y) (h0 : ∀ r, r < H.n → 0 ≤ y r)
    (supp : ∀ r, r < H.n → base H a r ≠ 0 → y r = 0) (j : Nat) (hj : j < H.n) (hne : y j ≠ 0) :
    InfiniteIndexQ H [a] :=
  balanced_infinite H a ha hC y h0 ker j hj (by have := h0 j hj; omega) 1 0 (by omega) (by omega)
    (fun r hr p => by
      by_cases z : base H a r = 0
      · rw [z, Int.zero_mul]; rfl
      · have := supp r hr z; omega)

/-! ### Third obstruction: a feasible direction that lowers a positive preactivation -/

/-- The first breakpoint along `y`: a row minimizing `z r / (-y r)` over the rows with `y r < 0`. -/
theorem exists_first_break (z y : Nat → Int) (n : Nat) (h : ∃ r, r < n ∧ y r < 0) :
    ∃ s, s < n ∧ y s < 0 ∧ ∀ r, r < n → y r < 0 → z s * (-y r) ≤ z r * (-y s) := by
  induction n with
  | zero => rcases h with ⟨r, hr, _⟩; exact absurd hr (Nat.not_lt_zero r)
  | succ n ih =>
    by_cases old : ∃ r, r < n ∧ y r < 0
    · rcases ih old with ⟨s, hs, ns, best⟩
      clear old h ih
      by_cases c : y n < 0 ∧ z n * (-y s) < z s * (-y n)
      · refine ⟨n, by omega, c.1, ?_⟩
        intro r hr nr
        by_cases e : r = n
        · subst e; exact Int.le_refl _
        · have b := best r (by omega) nr
          have p1 := Int.mul_le_mul_of_nonneg_right b (show 0 ≤ -y n by omega)
          have p2 := Int.mul_le_mul_of_nonneg_right (Int.le_of_lt c.2) (show 0 ≤ -y r by omega)
          refine Int.le_of_mul_le_mul_right (a := -y s) ?_ (by omega)
          rw [Int.mul_right_comm (z n), Int.mul_right_comm (z r)]
          rw [Int.mul_right_comm (z s)] at p2
          exact Int.le_trans p2 p1
      · refine ⟨s, Nat.lt_succ_of_lt hs, ns, ?_⟩
        intro r hr nr
        by_cases e : r = n
        · subst e
          exact Int.not_lt.mp (fun l => c ⟨nr, l⟩)
        · exact best r (Nat.lt_of_le_of_ne (Nat.le_of_lt_succ hr) e) nr
    · rcases h with ⟨r, hr, nr⟩
      have e : r = n := by
        rcases Nat.lt_or_ge r n with l | l
        · exact absurd ⟨r, l, nr⟩ old
        · exact Nat.le_antisymm (Nat.le_of_lt_succ hr) l
      subst e
      refine ⟨r, hr, nr, ?_⟩
      intro r' hr' nr'
      by_cases e : r' = r
      · subst e; exact Int.le_refl _
      · exact absurd ⟨r', Nat.lt_of_le_of_ne (Nat.le_of_lt_succ hr') e, nr'⟩ old

theorem exists_bound (y : Nat → Int) (n : Nat) : ∃ B : Nat, ∀ r, r < n → -(B:Int) ≤ y r := by
  induction n with
  | zero => exact ⟨0, fun r hr => by omega⟩
  | succ n ih =>
    rcases ih with ⟨B, h⟩
    refine ⟨B + (y n).natAbs, fun r hr => ?_⟩
    by_cases e : r = n
    · subst e; omega
    · have := h r (by omega); omega

theorem descent_infinite (H : Host) (a : Anchor) (ha : NonzeroAnchor H.d a) (hC : NoZeroColumns H)
    (hz : ∀ r, r < H.n → 0 ≤ base H a r) (y : Nat → Int) (hy : Feasible H (base H a) y)
    (hneg : ∃ r, r < H.n ∧ y r < 0) : InfiniteIndexQ H [a] := by
  rcases exists_first_break (base H a) y H.n hneg with ⟨s, hs, ns, first⟩
  clear hneg
  have ms : 0 < base H a s := by
    have h1 := hz s hs
    have h2 := hy.2 s hs
    by_cases e : base H a s = 0
    · have := h2 e; omega
    · omega
  generalize hu : -y s = u at first
  generalize hm : base H a s = m at first ms
  have u0 : 0 < u := by omega
  -- distance to the first breakpoint, nonnegative on every row
  have gap : ∀ r, r < H.n → 0 ≤ u * base H a r + m * y r := by
    intro r hr
    by_cases n : y r < 0
    · have := first r hr n
      rw [Int.mul_neg, Int.mul_comm (base H a r)] at this; omega
    · have := Int.mul_nonneg (Int.le_of_lt u0) (hz r hr)
      have := Int.mul_nonneg (Int.le_of_lt ms) (show 0 ≤ y r by omega)
      omega
  by_cases rel : Ker H (fun r => if u * base H a r + m * y r = 0 then -y r else 0)
  · refine balanced_infinite H a ha hC _ (fun r hr => ?_) rel s hs ?_ u m u0 (Int.le_of_lt ms)
      (fun r _ p => ?_)
    · split
      · rename_i e
        by_cases n : y r ≤ 0
        · omega
        · have := Int.mul_nonneg (Int.le_of_lt u0) (hz r hr)
          have := Int.mul_pos ms (show 0 < y r by omega)
          omega
      · exact Int.le_refl 0
    · have e : u * base H a s + m * y s = 0 := by
        rw [hm, ← hu, Int.neg_mul, Int.mul_comm (y s)]; omega
      rw [ite_eq_left e]; omega
    · split at p
      · rename_i e
        rw [ite_eq_left e, Int.mul_neg]; omega
      · omega
  · intro k hk
    rcases exists_bound (fun r => m * y r) H.n with ⟨B, hB⟩
    have scale : ∀ (K : Int) r, u * K * base H a r = K * (u * base H a r) := by
      intro K r; rw [Int.mul_assoc, Int.mul_left_comm]
    refine fun suff => not_suffices_of_changes H a ha (u * ((k + B : Nat) : Int))
      (Int.mul_pos u0 (by omega)) (k + B) (List.replicate (k + B + 1) (fun r => m * y r)) ?_ ?_
      (suff.mono (by omega))
    · intro S hS hl
      rw [(sublist_replicate hS).1, quiet_iff_ker]
      refine (hy.1.mul (S.length * m)).congr (fun r hr => ?_)
      rw [vtotal_replicate, Int.mul_assoc, scale]
      have g := Int.mul_nonneg (show 0 ≤ (S.length:Int) by omega) (gap r hr)
      rw [Int.mul_add] at g
      have w := Int.mul_nonneg (Int.le_of_lt u0) (hz r hr)
      have w' := Int.mul_le_mul_of_nonneg_right (show (S.length:Int) ≤ ((k+B:Nat):Int) by omega) w
      have w'' := Int.mul_nonneg (show 0 ≤ (S.length:Int) by omega) w
      rw [relu_of_nonneg (by omega), relu_of_nonneg (by omega)]; omega
    · rw [quiet_iff_ker]
      intro h
      apply rel
      have h := h.add (hy.1.mul (-(((k + B + 1 : Nat) : Int) * m)))
      refine Ker.cancel (c := m) (by omega) (h.congr (fun r hr => ?_))
      rw [vtotal_replicate, Int.neg_mul, Int.mul_assoc _ m, scale]
      have g := gap r hr
      have w := Int.mul_nonneg (Int.le_of_lt u0) (hz r hr)
      have w' := Int.mul_nonneg (show 0 ≤ ((k+B:Nat):Int) by omega) w
      have b := hB r hr
      have split1 : ((k + B + 1 : Nat) : Int) * (m * y r) = ((k+B:Nat):Int) * (m * y r) + m * y r := by
        rw [Int.natCast_add (k+B) 1, Int.add_mul, Int.natCast_one, Int.one_mul]
      have sum : ((k+B:Nat):Int) * (u * base H a r + m * y r) =
        ((k+B:Nat):Int) * (u * base H a r) + ((k+B:Nat):Int) * (m * y r) := Int.mul_add _ _ _
      rw [split1, relu_of_nonneg w']
      by_cases e : u * base H a r + m * y r = 0
      · rw [ite_eq_left e, Int.mul_neg]
        rw [e, Int.mul_zero] at sum
        rw [relu_of_nonpos (by omega)]; omega
      · rw [ite_eq_right e, Int.mul_zero]
        have := Int.mul_le_mul_of_nonneg_left (show 1 ≤ u * base H a r + m * y r by omega)
          (show 0 ≤ ((k+B:Nat):Int) by omega)
        rw [Int.mul_one] at this
        rw [relu_of_nonneg (by omega)]; omega

end SpliceIndex

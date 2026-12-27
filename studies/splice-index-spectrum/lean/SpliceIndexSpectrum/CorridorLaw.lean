import SpliceIndexSpectrum.AntipodalSpectrum
/-!
Families in which every hidden row is changed by at most `b` members. Finite differences of order
`b + 1` vanish on every row, so checking `b` members suffices on every host. On a host whose index
`h` is witnessed by copies of one edit, the exact checking order is `min b h`.
-/
namespace SpliceIndex

def plus (e E : Edit) : Edit := fun r i => e r i + E r i

theorem plus_comm (x y E : Edit) : plus x (plus y E) = plus y (plus x E) := by
  funext r i; exact Int.add_left_comm _ _ _

theorem plus_total (e : Edit) (S : List Edit) (E : Edit) :
    plus (total (e :: S)) E = plus (total S) (plus e E) := by
  funext r i
  show e r i + total S r i + E r i = total S r i + (e r i + E r i)
  omega

theorem plus_noEdit (E : Edit) : plus E noEdit = E := by
  funext r i; exact Int.add_zero _

/-- Iterated finite difference of `f` along the members of a list. -/
def diff (f : Edit → Int) : List Edit → Edit → Int
  | [], E => f E
  | e :: S, E => diff f S (plus e E) - diff f S E

theorem diff_zero (f : Edit → Int) (S : List Edit) : ∀ E : Edit,
    (∀ T : List Edit, T.Sublist S → f (plus (total T) E) = 0) → diff f S E = 0 := by
  induction S with
  | nil =>
    intro E h
    have := h [] (List.Sublist.refl _)
    rw [show plus (total []) E = E by funext r i; exact Int.zero_add _] at this
    exact this
  | cons e S ih =>
    intro E h
    simp only [diff]
    rw [ih (plus e E) (fun T hT => by rw [← plus_total]; exact h _ (hT.cons_cons e)),
      ih E (fun T hT => h T (hT.cons e))]
    rfl

/-- If `f` vanishes on all proper subfamilies, the full difference is the value on the family. -/
theorem diff_top (f : Edit → Int) (S : List Edit) : ∀ E : Edit,
    (∀ T : List Edit, T.Sublist S → T.length < S.length → f (plus (total T) E) = 0) →
      diff f S E = f (plus (total S) E) := by
  induction S with
  | nil => intro E _; rw [show plus (total []) E = E by funext r i; exact Int.zero_add _]; rfl
  | cons e S ih =>
    intro E h
    simp only [diff]
    rw [ih (plus e E) (fun T hT hl => by
        rw [← plus_total]; exact h _ (hT.cons_cons e) (Nat.succ_lt_succ hl)),
      diff_zero f S E (fun T hT => h T (hT.cons e) (Nat.lt_succ_of_le hT.length_le)), plus_total]
    exact Int.sub_zero _

theorem diff_sum (n : Nat) (c : Nat → Int) (f : Nat → Edit → Int) (S : List Edit) : ∀ E : Edit,
    diff (fun E => sumTo n (fun r => c r * f r E)) S E =
      sumTo n (fun r => c r * diff (f r) S E) := by
  induction S with
  | nil => intro E; rfl
  | cons e S ih =>
    intro E
    simp only [diff]
    rw [ih, ih, show ∀ x y : Int, x - y = x + -1 * y from fun x y => by omega, ← sumTo_mul,
      ← sumTo_add]
    exact sumTo_congr _ _ _ (fun r _ => by rw [Int.mul_sub]; omega)

theorem diff_shift (f : Edit → Int) (e : Edit) (h : ∀ E, f (plus e E) = f E) (S : List Edit) :
    ∀ E : Edit, diff f S (plus e E) = diff f S E := by
  induction S with
  | nil => exact h
  | cons x S ih => intro E; simp only [diff]; rw [plus_comm, ih, ih]

/-- A member that does not change `f` kills the whole difference. -/
theorem diff_untouched (f : Edit → Int) (e : Edit) (h : ∀ E, f (plus e E) = f E) (S : List Edit)
    (he : e ∈ S) : ∀ E : Edit, diff f S E = 0 := by
  induction S with
  | nil => exact absurd he List.not_mem_nil
  | cons x S ih =>
    intro E
    simp only [diff]
    rcases List.mem_cons.mp he with rfl | m
    · rw [diff_shift f e h]; exact Int.sub_self _
    · rw [ih m, ih m]; rfl

theorem exists_untouched (t : Edit → Bool) (S : List Edit) (h : (S.filter t).length < S.length) :
    ∃ e, e ∈ S ∧ t e = false := by
  induction S with
  | nil => exact absurd h (Nat.lt_irrefl 0)
  | cons x S ih =>
    cases c : t x with
    | false => exact ⟨x, List.Mem.head _, c⟩
    | true =>
      rw [List.filter_cons_of_pos c, List.length_cons, List.length_cons] at h
      rcases ih (Nat.lt_of_succ_lt_succ h) with ⟨e, he, k⟩
      exact ⟨e, List.Mem.tail _ he, k⟩

theorem dot_untouched (H : Host) (e : Edit) (r : Nat) (h : rowTouched H e r = false) (a : Anchor) :
    dot H.d (e r) a = 0 := by
  refine sumTo_zero _ _ (fun i hi => ?_)
  by_cases z : e r i = 0
  · rw [z, Int.zero_mul]
  · exact absurd ⟨i, hi, z⟩ (of_decide_eq_false h)

/-- **Overlap bound.** If every hidden row is changed by at most `b` members, then safety of all
subfamilies with at most `b` members implies safety of every subfamily, on every host. -/
theorem overlap_suffices (H : Host) (A : List Anchor) (b : Nat) : RestrictedSuffices H A b b := by
  intro F hb hF
  have key : ∀ n, ∀ S : List Edit, S.length ≤ n → S.Sublist F → Safe H A S := by
    intro n
    induction n with
    | zero => intro S hl hS; exact hF S hS (Nat.le_trans hl (Nat.zero_le b))
    | succ n ih =>
      intro S hl hS
      by_cases small : S.length ≤ b
      · exact hF S hS small
      · intro a ha j hj
        -- drift of output `j`, written as a sum over hidden rows
        let f : Nat → Edit → Int := fun r E => relu (pre H E a r) - relu (pre H noEdit a r)
        have drift : ∀ E : Edit, sumTo H.n (fun r => H.C j r * f r E) =
            out H E a j - out H noEdit a j := by
          intro E
          unfold out
          rw [show ∀ x y : Int, x - y = x + -1 * y from fun x y => by omega, ← sumTo_mul, ← sumTo_add]
          exact sumTo_congr _ _ _ (fun r _ => by
            show H.C j r * (relu (pre H E a r) - relu (pre H noEdit a r)) = _
            rw [Int.mul_sub]; omega)
        have top := diff_top (fun E => sumTo H.n (fun r => H.C j r * f r E)) S noEdit
          (fun T hT lt => by
            have := ih T (by omega) (hT.trans hS) a ha j hj
            show sumTo H.n _ = 0
            rw [plus_noEdit, drift, this]; exact Int.sub_self _)
        rw [diff_sum] at top
        rw [sumTo_zero H.n _ (fun r hr => ?_)] at top
        · simp only [plus_noEdit, drift] at top
          omega
        · have few : (S.filter (fun E => rowTouched H E r)).length < S.length :=
            Nat.lt_of_le_of_lt (Nat.le_trans (hS.filter _).length_le (hb r hr))
              (Nat.not_le.mp small)
          rcases exists_untouched _ S few with ⟨e, he, un⟩
          rw [diff_untouched (f r) e (fun E => ?_) S he, Int.mul_zero]
          show relu (pre H (plus e E) a r) - _ = relu (pre H E a r) - _
          rw [pre_eq, pre_eq H E]
          have : dot H.d (plus e E r) a = dot H.d (e r) a + dot H.d (E r) a :=
            dot_add H.d (e r) (E r) a
          rw [this, dot_untouched H e r un a, Int.zero_add]
  exact fun S hS => key S.length S (Nat.le_refl _) hS

/-- **Row-disjoint placement.** If no hidden row is shared, individual checks certify every
subfamily, on every host. -/
theorem disjoint_rows_suffice (H : Host) (A : List Anchor) : RestrictedSuffices H A 1 1 :=
  overlap_suffices H A 1

theorem disjoint_rows_index (H : Host) (A : List Anchor) : HasRestrictedIndex H A 1 1 :=
  ⟨Nat.le_refl 1, disjoint_rows_suffice H A, fun _ h1 h2 => absurd h1 (Nat.not_le.mpr h2)⟩

/-- **Corridor law.** Suppose the index `N + 1` is witnessed by copies of one edit `D`. With at most
`b` members per hidden row, the exact checking order is `min b (N + 1)`. -/
theorem corridor_of_copies (H : Host) (A : List Anchor) (D : Edit) (N : Nat)
    (upper : Suffices H A (N + 1)) (good : ∀ t, t ≤ N → Safe H A (List.replicate t D))
    (bad : ¬ Safe H A (List.replicate (N + 1) D)) (b : Nat) (hb : 1 ≤ b) :
    HasRestrictedIndex H A b (min b (N + 1)) := by
  refine ⟨Nat.le_min.mpr ⟨hb, Nat.succ_le_succ (Nat.zero_le N)⟩, ?_, ?_⟩
  · by_cases c : b ≤ N + 1
    · rw [Nat.min_eq_left c]; exact overlap_suffices H A b
    · rw [Nat.min_eq_right (Nat.le_of_not_le c)]; exact fun F _ hF => upper F hF
  · intro k _ hk suff
    have kb : k < b := Nat.lt_of_lt_of_le hk (Nat.min_le_left _ _)
    have kN : k ≤ N := Nat.le_of_lt_succ (Nat.lt_of_lt_of_le hk (Nat.min_le_right _ _))
    -- one bundle of `N + 1 - k` copies and `k` single copies
    have bundle : ∀ i, total (total (List.replicate (N + 1 - k) D) :: List.replicate i D) =
        total (List.replicate (N + 1 - k + i) D) := by
      intro i
      funext r s
      show total (List.replicate (N + 1 - k) D) r s + total (List.replicate i D) r s = _
      rw [total_replicate, total_replicate, total_replicate, Int.natCast_add, Int.add_mul]
    have move : ∀ (S T : List Edit), total S = total T → (Safe H A S ↔ Safe H A T) := by
      intro S T e; unfold Safe; rw [e]
    refine bad ((move _ _ ?_).mp (suff (total (List.replicate (N + 1 - k) D) :: List.replicate k D)
      ?_ ?_ _ (List.Sublist.refl _)))
    · rw [bundle, Nat.sub_add_cancel (Nat.le_succ_of_le kN)]
    · intro r _
      refine Nat.le_trans (List.length_filter_le _ _) ?_
      rw [List.length_cons, List.length_replicate]; exact kb
    · intro S hS hl
      rcases sublist_cons_replicate hS with ⟨i, hi, e⟩ | ⟨i, _, e⟩
      · subst e; exact good i (Nat.le_trans hi kN)
      · subst e
        rw [List.length_cons, List.length_replicate] at hl
        exact (move _ _ (bundle i)).mpr (good _ (by omega))

/-- **Theorem 5 on the antipodal hosts.** The restricted checking order is exactly `min b (N + 1)`. -/
theorem corridor (N b : Nat) (q : Int) (hb : 1 ≤ b) (hq : 0 < q) :
    HasRestrictedIndex (host N q) pair b (min b (N + 1)) :=
  corridor_of_copies (host N q) pair (plasmid N q) N (suffices_all N q hq)
    (fun t ht => (copies_safe_iff N q hq t).mpr ht)
    (fun h => absurd ((copies_safe_iff N q hq (N+1)).mp h) (Nat.not_succ_le_self N)) b hb

end SpliceIndex

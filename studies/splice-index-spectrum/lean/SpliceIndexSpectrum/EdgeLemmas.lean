import SpliceIndexSpectrum.Basic
/-! Scalar steps of the biased construction, and the counting lemma that turns a bounded additive
integer tag into an upper bound on the splice index.

The scalar lemmas use the biased triple `0, 1, 2`. At the midpoint they record twice the activation,
so every number is an integer. -/
namespace SpliceIndex

/-! ### One switch: the response is affine on each time interval -/

/-- One sample of a switching row. `p` is the response of the up-switch and `p - u` the response of
the down-switch. When both are positive, the forced extension constant `m` equals `u`. -/
def sample (p u m : Int) : Prop :=
  0 ≤ p ∧ 0 ≤ p - u ∧ (0 < p → 0 < p - u → m = u)

theorem dich (p u m : Int) (h : sample p u m) : p = 0 ∨ p = u ∨ m = u := by
  rcases Int.lt_or_eq_of_le h.1 with a | a
  · rcases Int.lt_or_eq_of_le h.2.1 with b | b
    · exact Or.inr (Or.inr (h.2.2 a b))
    · exact Or.inr (Or.inl (by omega))
  · exact Or.inl a.symm

/-- Among four equally spaced samples at most one is exceptional, so two of three given ones fall
in the same regular case. This is the selection step of `switch`. -/
theorem two_regular (p d u s : Int) (i j k : Int) (hij : i ≠ j) (hik : i ≠ k)
    (hjk : j ≠ k) (a : p + i * d = 0 ∨ p + i * d = u - i * s)
    (b : p + j * d = 0 ∨ p + j * d = u - j * s) (c : p + k * d = 0 ∨ p + k * d = u - k * s) :
    (p = 0 ∧ d = 0) ∨ (p = u ∧ d = -s) := by
  have zero : ∀ x y : Int, x ≠ y → p + x * d = 0 → p + y * d = 0 → p = 0 ∧ d = 0 := by
    intro x y hne h1 h2
    have e : (x - y) * d = 0 := by rw [Int.sub_mul]; omega
    rcases Int.mul_eq_zero.mp e with z | z
    · exact absurd (by omega) hne
    · rw [z, Int.mul_zero] at h1; exact ⟨by omega, z⟩
  have line : ∀ x y : Int, x ≠ y → p + x * d = u - x * s → p + y * d = u - y * s →
      p = u ∧ d = -s := by
    intro x y hne h1 h2
    have e : (x - y) * (d + s) = 0 := by rw [Int.sub_mul, Int.mul_add, Int.mul_add]; omega
    rcases Int.mul_eq_zero.mp e with z | z
    · exact absurd (by omega) hne
    · have hd : d = -s := by omega
      rw [hd, Int.mul_neg] at h1; exact ⟨by omega, hd⟩
  rcases a with a | a <;> rcases b with b | b
  · exact Or.inl (zero i j hij a b)
  · rcases c with c | c
    · exact Or.inl (zero i k hik a c)
    · exact Or.inr (line j k hjk b c)
  · rcases c with c | c
    · exact Or.inl (zero j k hjk b c)
    · exact Or.inr (line i k hik a c)
  · exact Or.inr (line i j hij a b)

/-- Four equally spaced samples force one affine piece: slope zero at height zero, or slope `-s`. -/
theorem switch (p d u m s : Int) (pos : 0 < s) (a : sample p u m) (b : sample (p + d) (u - s) m)
    (c : sample (p + 2 * d) (u - 2 * s) m) (e : sample (p + 3 * d) (u - 3 * s) m) :
    (p = 0 ∧ d = 0) ∨ (p = u ∧ d = -s) := by
  have ha : p + 0 * d = 0 ∨ p + 0 * d = u - 0 * s ∨ m = u := by
    rcases dich _ _ _ a with h | h | h
    · exact Or.inl (by omega)
    · exact Or.inr (Or.inl (by omega))
    · exact Or.inr (Or.inr h)
  have hb : p + 1 * d = 0 ∨ p + 1 * d = u - 1 * s ∨ m = u - s := by
    rcases dich _ _ _ b with h | h | h
    · exact Or.inl (by omega)
    · exact Or.inr (Or.inl (by omega))
    · exact Or.inr (Or.inr h)
  have hc := dich _ _ _ c
  have he := dich _ _ _ e
  -- at most one of the four samples is exceptional
  have drop : ∀ {A B C : Prop}, A ∨ B ∨ C → ¬ C → A ∨ B := by
    intro A B C h n
    rcases h with h | h | h
    · exact Or.inl h
    · exact Or.inr h
    · exact absurd h n
  by_cases x : m = u
  · exact two_regular p d u s 1 2 3 (by decide) (by decide) (by decide)
      (drop hb (by omega)) (drop hc (by omega)) (drop he (by omega))
  · by_cases y : m = u - s
    · exact two_regular p d u s 0 2 3 (by decide) (by decide) (by decide)
        (drop ha x) (drop hc (by omega)) (drop he (by omega))
    · by_cases z : m = u - 2 * s
      · exact two_regular p d u s 0 1 3 (by decide) (by decide) (by decide)
          (drop ha x) (drop hb y) (drop he (by omega))
      · exact two_regular p d u s 0 1 2 (by decide) (by decide) (by decide)
          (drop ha x) (drop hb y) (drop hc z)

/-! ### A populated edge -/

/-- Rows E1 to E3. Row E1 makes the endpoint `b` of E2 positive. Row E2 has endpoints `eta`, `b` and
doubled midpoint `k` with deficit `z + gap`. Row E3 has doubled midpoint `k0`. -/
theorem firstInterval (b eta k k0 z gap : Int) (e1 : 0 < b) (nonneg : 0 ≤ eta) (base : 0 < z)
    (e2 : k = eta + b - z - gap) (realize : 0 < eta → 0 < b → k = eta + b)
    (e3 : k0 = eta - gap) (mid : 0 ≤ k0) : gap ≤ 0 := by
  by_cases h : 0 < eta
  · have := realize h e1; omega
  · omega

/-- `value` is the activation of the preactivation `x`. -/
def gate (x value : Int) : Prop :=
  (0 < x ∧ value = x) ∨ (x ≤ 0 ∧ value = 0)

theorem gate_iff (x value : Int) : gate x value ↔ value = relu x := by
  unfold gate
  rcases relu_cases x with h | h
  · refine ⟨fun g => by omega, fun g => ?_⟩
    rcases Int.lt_or_eq_of_le h.1 with p | p
    · exact Or.inl ⟨p, by omega⟩
    · exact Or.inr ⟨by omega, by omega⟩
  · exact ⟨fun g => by omega, fun g => Or.inr ⟨by omega, by omega⟩⟩

theorem interpolate (a b c : Int) (ha : 0 < a) (hc : 0 ≤ c) (line : 2 * b = a + c) : 0 < b := by
  omega

/-- Row K2. The first endpoint and the doubled midpoint are positive, so their preactivations are
known. The second endpoint starts at `-eps` and has predicted activation `g`, which must vanish. -/
theorem kill (x y k a g b eps : Int) (pos : 0 < eps) (xx : 0 < a) (mm : 0 < b) (i : gate x a)
    (j : gate y g) (mid : gate k b) (aff : k = x + y) (row : b = a + g - eps) : g = 0 := by
  have hx : x = a := by unfold gate at i; omega
  have hk : k = b := by unfold gate at mid; omega
  unfold gate at j; omega

/-! ### Counting with an additive tag -/

/-- The edit changes no output at any anchor. -/
def SafeEdit (H : Host) (A : List Anchor) (E : Edit) : Prop :=
  ∀ a ∈ A, ∀ j, j < H.m → out H E a j = out H noEdit a j

/-- The edit changes no preactivation at any anchor. -/
def Invisible (H : Host) (A : List Anchor) (E : Edit) : Prop :=
  ∀ a ∈ A, ∀ r, r < H.n → dot H.d (E r) a = 0

theorem dot_total (H : Host) (e : Edit) (S : List Edit) (a : Anchor) (r : Nat) :
    dot H.d (total (e :: S) r) a = dot H.d (e r) a + dot H.d (total S r) a :=
  dot_add H.d (e r) (total S r) a

/-- Edits with equal preactivations give equal outputs. -/
theorem out_congr (H : Host) (E E' : Edit) (a : Anchor)
    (h : ∀ r, r < H.n → dot H.d (E r) a = dot H.d (E' r) a) (j : Nat) : out H E a j = out H E' a j :=
  sumTo_congr _ _ _ (fun r hr => by rw [pre_eq, pre_eq, h r hr])

/-- **Counting lemma.** Let `tag` be additive with values in `{0, c, ..., N c}` on safe edits, and let
tag zero force a safe edit to be invisible at the anchors. Then checking `N + 1` members suffices. -/
theorem suffices_of_tag (H : Host) (A : List Anchor) (N : Nat) (c : Int) (hc : 0 < c)
    (tag : Edit → Int) (tag_zero : tag noEdit = 0)
    (tag_add : ∀ e E : Edit, tag (fun r i => e r i + E r i) = tag e + tag E)
    (tag_values : ∀ E, SafeEdit H A E → ∃ t : Nat, t ≤ N ∧ tag E = c * t)
    (rigid : ∀ E, SafeEdit H A E → tag E = 0 → Invisible H A E) : Suffices H A (N + 1) := by
  intro F hF S
  have cons_nil : ∀ e : Edit, total [e] = e := by
    intro e; funext r i; exact Int.add_zero _
  induction S with
  | nil => intro h; exact hF [] h (Nat.zero_le _)
  | cons e S ih =>
    intro h
    have hS : S.Sublist F := (List.sublist_cons_self e S).trans h
    have single : ∀ x ∈ S, SafeEdit H A x := fun x hx => by
      have := hF [x] ((List.singleton_sublist.mpr hx).trans hS) (Nat.succ_le_succ (Nat.zero_le _))
      unfold Safe at this; rw [cons_nil] at this; exact this
    -- dropping the members with tag zero changes neither the preactivations nor the tag
    have active : ∀ T : List Edit, (∀ x ∈ T, SafeEdit H A x) → ∃ T' : List Edit, T'.Sublist T ∧
        (∀ a ∈ A, ∀ r, r < H.n → dot H.d (total T' r) a = dot H.d (total T r) a) ∧
        c * T'.length ≤ tag (total T) := by
      intro T
      induction T with
      | nil =>
        intro _
        refine ⟨[], List.Sublist.refl _, fun _ _ _ _ => rfl, ?_⟩
        show c * ((0:Nat):Int) ≤ tag noEdit
        rw [tag_zero]; exact Int.le_of_eq (Int.mul_zero c)
      | cons x T ihT =>
        intro hT
        rcases ihT (fun y hy => hT y (List.Mem.tail _ hy)) with ⟨T', sub, same, len⟩
        have sx := hT x (List.Mem.head _)
        have add : tag (total (x :: T)) = tag x + tag (total T) := tag_add x (total T)
        by_cases z : tag x = 0
        · refine ⟨T', sub.cons x, fun a ha r hr => ?_, by omega⟩
          rw [dot_total, rigid x sx z a ha r hr, same a ha r hr, Int.zero_add]
        · refine ⟨x :: T', sub.cons_cons x, fun a ha r hr => ?_, ?_⟩
          · rw [dot_total, dot_total, same a ha r hr]
          · rcases tag_values x sx with ⟨t, _, e⟩
            have t1 : 1 ≤ t := by
              rcases Nat.eq_zero_or_pos t with z' | p
              · rw [z', show ((0:Nat):Int) = 0 from rfl, Int.mul_zero] at e; exact absurd e z
              · exact p
            have := Int.mul_le_mul_of_nonneg_left (show (1:Int) ≤ t by omega) (Int.le_of_lt hc)
            rw [List.length_cons, Int.natCast_add, Int.mul_add, Int.natCast_one, add, e]; omega
    rcases active S single with ⟨S', sub, same, len⟩
    rcases tag_values (total S) (ih hS) with ⟨t, ht, te⟩
    rw [te] at len
    have short := Int.le_of_mul_le_mul_left len hc
    have ok := hF (e :: S') ((sub.cons_cons e).trans h) (by rw [List.length_cons]; omega)
    intro a ha j hj
    rw [← ok a ha j hj]
    exact out_congr H _ _ a (fun r hr => by rw [dot_total, dot_total, same a ha r hr]) j

/-- `N` copies of an edit are safe and `N + 1` copies are not, so checking `N` members is too few. -/
theorem not_suffices_of_copies (H : Host) (A : List Anchor) (D : Edit) (N : Nat)
    (good : ∀ t, t ≤ N → Safe H A (List.replicate t D)) (bad : ¬ Safe H A (List.replicate (N + 1) D)) :
    ∀ k, k < N + 1 → ¬ Suffices H A k := by
  intro k hk suff
  refine bad (suff (List.replicate (N + 1) D) (fun S hS hl => ?_) _ (List.Sublist.refl _))
  rw [(sublist_replicate hS).1]
  exact good _ (by omega)

end SpliceIndex

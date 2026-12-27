import SpliceIndexSpectrum.Certificate
/-! Soundness of the certificate checker. -/
namespace SpliceIndex

theorem sumTo_split (k m : Nat) (f : Nat → Int) :
    sumTo (k + m) f = sumTo k f + sumTo m (fun j => f (k + j)) := by
  induction m with
  | zero => exact (Int.add_zero _).symm
  | succ m ih =>
    show sumTo (k + m) f + f (k + m) = sumTo k f + (sumTo m (fun j => f (k + j)) + f (k + m))
    rw [ih, Int.add_assoc]

theorem sumTo_only (n j : Nat) (hj : j < n) (f : Nat → Int) (h : ∀ i, i < n → i ≠ j → f i = 0) :
    sumTo n f = f j := by
  rw [sumTo_point n j hj f (fun _ => 0) h, sumTo_zero n (fun _ => 0) (fun _ _ => rfl)]; omega

theorem evl_only (w : List Int) (i b : Nat) (y : Nat → Int)
    (h : ∀ a, a < w.length → a ≠ b → lat w a * y (i + a) = 0) : evl w i y = lat w b * y (i + b) := by
  induction w generalizing i b with
  | nil => exact (Int.zero_mul _).symm
  | cons c w ih =>
    simp only [evl]
    cases b with
    | zero =>
      have rest : evl w (i+1) y = 0 := by
        rw [ih (i+1) w.length (fun a ha _ => by
          have := h (a+1) (Nat.succ_lt_succ ha) (Nat.succ_ne_zero a)
          rw [Nat.add_right_comm]; exact this)]
        have out : ∀ (v : List Int), lat v v.length = 0 := by
          intro v; induction v with
          | nil => rfl
          | cons _ v e => exact e
        rw [out, Int.zero_mul]
      rw [rest]; exact Int.add_zero _
    | succ b =>
      have first : c * y i = 0 := h 0 (Nat.succ_pos _) (fun e => Nat.succ_ne_zero b e.symm)
      rw [first, Int.zero_add, ih (i+1) b (fun a ha hne => by
        have := h (a+1) (Nat.succ_lt_succ ha) (fun e => hne (Nat.succ.inj e))
        rw [Nat.add_right_comm]; exact this)]
      rw [Nat.add_right_comm]; rfl

theorem decide_and {p : Prop} [Decidable p] {b : Bool} (h : (decide p && b) = true) : p ∧ b = true :=
  ⟨of_decide_eq_true (and_left h), and_right h⟩

namespace Cert
variable (c : Cert) (q : Int) (E : Edit)

/-- Preactivation and activation after the edit, by row and anchor index. -/
def u (r a : Nat) : Int := sumTo c.d (fun i => (q * mat c.W r i + E r i) * mat c.A a i)
def R (r a : Nat) : Int := relu (c.u q E r a)

/-- The unknowns of the certificate. -/
def env (i : Nat) : Int := if i = c.k * c.s then q else c.R q E (i / c.s) (i % c.s)

theorem u_eq (r a : Nat) :
    c.u q E r a = q * dot c.d (mat c.W r) (mat c.A a) + dot c.d (E r) (mat c.A a) := by
  unfold u
  exact (dot_add c.d (fun i => q * mat c.W r i) (E r) (mat c.A a)).trans (by rw [dot_mul])

theorem act_zero (r a : Nat) : c.act 0 r a = relu (dot c.d (mat c.W r) (mat c.A a)) := by
  unfold act dot
  congr 1
  exact sumTo_congr _ _ _ (fun i _ => by rw [Int.natCast_zero, Int.zero_mul, Int.add_zero])

theorem R_base (hq : 0 < q) (r a : Nat) : c.R q noEdit r a = q * c.act 0 r a := by
  have z : dot c.d (noEdit r) (mat c.A a) = 0 := sumTo_zero _ _ (fun _ _ => Int.zero_mul _)
  rw [act_zero, ← relu_scale q _ hq, R, u_eq, z, Int.add_zero]

theorem mem_anchors (a : Nat) (ha : a < c.s) : c.anchor a ∈ c.anchors :=
  List.mem_map.mpr ⟨a, List.mem_range.mpr ha, rfl⟩

structure Shape : Prop where
  rows : c.n = c.k + c.m
  free : c.r0 < c.k
  tagged : c.a0 < c.s
  pivot : ∀ j, j < c.m → 0 < mat c.C j (c.k + j)
  other : ∀ j, j < c.m → ∀ i, i < c.m → i ≠ j → mat c.C j (c.k + i) = 0

theorem shape_of_check (h : c.checkShape = true) : c.Shape := by
  unfold checkShape at h
  have h1 := of_decide_eq_true (and_left (and_left (and_left h)))
  have h2 := of_decide_eq_true (and_right (and_left (and_left h)))
  have h3 := of_decide_eq_true (and_right (and_left h))
  have h4 := allLt_spec (and_right h)
  refine ⟨h1, h2, h3, fun j hj => of_decide_eq_true (and_left (h4 j hj)), fun j hj i hi hne => ?_⟩
  rcases or_cases (allLt_spec (and_right (h4 j hj)) i hi) with e | e
  · exact absurd (Nat.eq_of_beq_eq_true e) hne
  · exact of_decide_eq_true e

/-- One readout equation, solved for its pivot row. -/
theorem row_eq (S : c.Shape) (hq : 0 < q) (safe : SafeEdit (c.host.scale q) c.anchors E)
    (j a : Nat) (hj : j < c.m) (ha : a < c.s) :
    mat c.C j (c.k + j) * c.R q E (c.k + j) a =
      q * sumTo c.n (fun f => mat c.C j f * c.act 0 f a) -
        sumTo c.k (fun f => mat c.C j f * c.R q E f a) := by
  have h := safe _ (c.mem_anchors a ha) j hj
  have l : out (c.host.scale q) E (c.anchor a) j = sumTo c.n (fun f => mat c.C j f * c.R q E f a) := rfl
  have r : out (c.host.scale q) noEdit (c.anchor a) j =
      sumTo c.n (fun f => mat c.C j f * c.R q noEdit f a) := rfl
  have r2 : sumTo c.n (fun f => mat c.C j f * c.R q noEdit f a) =
      q * sumTo c.n (fun f => mat c.C j f * c.act 0 f a) := by
    rw [← sumTo_mul]
    exact sumTo_congr _ _ _ (fun f _ => by rw [R_base c q hq, Int.mul_left_comm])
  rw [l, r, r2, S.rows, sumTo_split, sumTo_only c.m j hj _ (fun i hi hne => by
    rw [S.other j hj i hi hne, Int.zero_mul])] at h
  rw [S.rows]; omega

theorem env_nonneg (hq : 0 < q) (i : Nat) : 0 ≤ c.env q E i := by
  unfold env; split
  · exact Int.le_of_lt hq
  · exact relu_nonneg _

theorem env_scale : c.env q E (c.k * c.s) = q := ite_eq_left rfl

theorem env_unit (r a : Nat) (hr : r < c.k) (ha : a < c.s) :
    c.env q E (r * c.s + a) = c.R q E r a := by
  have lt : r * c.s + a < c.k * c.s := by
    have : (r + 1) * c.s ≤ c.k * c.s := Nat.mul_le_mul_right _ hr
    rw [Nat.add_mul, Nat.one_mul] at this; omega
  have pos : 0 < c.s := by omega
  unfold env
  rw [ite_eq_right (Nat.ne_of_lt lt), Nat.add_comm, Nat.add_mul_div_right _ _ pos,
    Nat.div_eq_of_lt ha, Nat.zero_add, Nat.add_mul_mod_self_right, Nat.mod_eq_of_lt ha]

theorem factor_pos (S : c.Shape) (r : Nat) (hr : r < c.n) : 0 < c.factor r := by
  unfold factor; split
  · exact Int.one_pos
  · rename_i h
    have := S.pivot (r - c.k) (by have := S.rows; omega)
    rw [show c.k + (r - c.k) = r by omega] at this; exact this

theorem form_eq (S : c.Shape) (hq : 0 < q) (safe : SafeEdit (c.host.scale q) c.anchors E)
    (r a : Nat) (hr : r < c.n) (ha : a < c.s) :
    evl (c.form r a) 0 (c.env q E) = c.factor r * c.R q E r a := by
  unfold form factor
  by_cases h : r < c.k
  · rw [ite_eq_left h, ite_eq_left h, evl_unit, Nat.zero_add, env_unit c q E r a h ha, Int.one_mul]
  · rw [ite_eq_right h, ite_eq_right h, evl_add, evl_sum, evl_mul, evl_unit, Nat.zero_add, env_scale]
    have hj : r - c.k < c.m := by have := S.rows; omega
    have e := row_eq c q E S hq safe (r - c.k) a hj ha
    rw [show c.k + (r - c.k) = r by omega] at e
    rw [e, sumTo_congr c.k _ (fun f => -1 * (mat c.C (r - c.k) f * c.R q E f a)) (fun f hf => by
      rw [evl_mul, evl_unit, Nat.zero_add, env_unit c q E f a hf ha, Int.neg_mul, Int.neg_mul,
        Int.one_mul]), sumTo_mul, Int.mul_comm q]
    omega

theorem wform_eq (S : c.Shape) (hq : 0 < q) (safe : SafeEdit (c.host.scale q) c.anchors E)
    (r : Nat) (hr : r < c.n) (w : List Int) (i : Nat) (hi : i + w.length ≤ c.s) :
    evl (c.wform r w i) 0 (c.env q E) = c.factor r * evl w i (c.R q E r) := by
  induction w generalizing i with
  | nil => exact (Int.mul_zero _).symm
  | cons x w ih =>
    rw [List.length_cons] at hi
    simp only [wform, evl, evl_add, evl_mul]
    rw [ih (i+1) (by omega), form_eq c q E S hq safe r i hr (by omega), Int.mul_add, Int.mul_left_comm]

theorem relation_eq (w : List Int) (h : c.isRelation w = true) (e : Nat → Int) :
    evl w 0 (fun a => sumTo c.d (fun i => e i * mat c.A a i)) = 0 := by
  rw [evl_swap]
  exact sumTo_zero _ _ (fun i hi => by
    rw [of_decide_eq_true (allLt_spec (and_right h) i hi), Int.mul_zero])

/-- What the marks along a branch say. -/
def Marks (z p : Nat → Nat → Bool) : Prop :=
  (∀ r a, z r a = true → c.R q E r a = 0) ∧ (∀ r a, p r a = true → 0 < c.R q E r a)

theorem valid_sound (z p : Nat → Nat → Bool) (M : c.Marks q E z p) (r : Nat) (w : List Int)
    (h : c.valid z p r w = true) : w.length ≤ c.s ∧ 0 ≤ evl w 0 (c.R q E r) := by
  unfold valid at h
  refine ⟨of_decide_eq_true (and_left h), ?_⟩
  rcases or_cases (and_right h) with a | a
  · exact evl_zeros (z r) w 0 _ (fun _ => relu_nonneg _) (M.1 r) a
  · have rel : evl w 0 (c.u q E r) = 0 := relation_eq c w (and_left a) _
    rcases or_cases (and_right a) with b | b
    · rcases evl_oneNeg w 0 (c.u q E r) b with e | e
      · exact e
      · rw [rel] at e; exact e
    · have e := evl_positives (p r) w 0 (c.u q E r) (M.2 r) b
      rw [rel] at e; exact e

theorem addFacts_sound (S : c.Shape) (hq : 0 < q) (safe : SafeEdit (c.host.scale q) c.anchors E)
    (z p : Nat → Nat → Bool) (M : c.Marks q E z p) (fs : List Fact) (T : List Int)
    (h : c.addFacts z p fs = some T) : 0 ≤ evl T 0 (c.env q E) := by
  induction fs generalizing T with
  | nil => cases h; exact Int.le_refl 0
  | cons f fs ih =>
    rcases f with ⟨x, r, w⟩
    simp only [addFacts] at h
    split at h
    · rename_i T' h1 h2
      cases h
      have v := valid_sound c q E z p M r _ (and_right h1)
      have hr := of_decide_eq_true (and_left h1)
      rw [evl_add, evl_mul, wform_eq c q E S hq safe r hr _ 0 (by rw [Nat.zero_add]; exact v.1)]
      have := ih T' h2
      have := Int.mul_nonneg (Int.natCast_nonneg x)
        (Int.mul_nonneg (Int.le_of_lt (factor_pos c S r hr)) v.2)
      omega
    · cases h

theorem bound_sound (S : c.Shape) (hq : 0 < q) (safe : SafeEdit (c.host.scale q) c.anchors E)
    (z p : Nat → Nat → Bool) (M : c.Marks q E z p) (cert : Nat × List Fact) (i : Nat) (sign v : Int)
    (h : c.bound z p cert i sign v = true) : 0 ≤ sign * (c.env q E i - v * q) := by
  unfold bound at h
  split at h
  · cases h
  · rename_i T e
    have hT := addFacts_sound c q E S hq safe z p M _ T e
    have hg : (0 : Int) < cert.1 := Int.natCast_pos.mpr (of_decide_eq_true (and_left h))
    have := evl_nonpos _ 0 _ (env_nonneg c q E hq) (and_right h)
    rw [evl_add, evl_mul, evl_add, evl_mul, evl_unit, evl_unit, Nat.zero_add, Nat.zero_add, env_scale,
      Int.neg_mul, Int.neg_mul, Int.mul_assoc, ← Int.sub_eq_add_neg, ← Int.sub_eq_add_neg] at this
    refine Int.not_lt.mp (fun neg => ?_)
    have := Int.mul_neg_of_pos_of_neg hg neg
    omega

theorem pin_sound (S : c.Shape) (hq : 0 < q) (safe : SafeEdit (c.host.scale q) c.anchors E)
    (z p : Nat → Nat → Bool) (M : c.Marks q E z p) (t r a : Nat) (lo hi : Nat × List Fact)
    (hr : r < c.k) (ha : a < c.s) (h : c.pin z p t r a lo hi = true) :
    c.R q E r a = c.act t r a * q := by
  have h1 := bound_sound c q E S hq safe z p M _ _ _ _ (and_left h)
  have h2 := bound_sound c q E S hq safe z p M _ _ _ _ (and_right h)
  rw [env_unit c q E r a hr ha] at h1 h2
  omega

theorem mark_true {z : Nat → Nat → Bool} {r a r' a' : Nat} (h : mark z r a r' a' = true) :
    (r' = r ∧ a' = a) ∨ z r' a' = true := by
  rcases or_cases h with e | e
  · exact Or.inl ⟨Nat.eq_of_beq_eq_true (and_left e), Nat.eq_of_beq_eq_true (and_right e)⟩
  · exact Or.inr e

/-- The activations of a safe edit are those of some point of the path, as far as the tag sees, and
exactly the base activations if that point is the start. -/
def Outcome : Prop :=
  (∃ t : Nat, 1 ≤ t ∧ t ≤ c.N ∧ c.R q E c.r0 c.a0 = c.act t c.r0 c.a0 * q) ∨
  (∀ r a, r < c.k → a < c.s → c.R q E r a = c.act 0 r a * q)

theorem tree_sound (S : c.Shape) (hq : 0 < q) (safe : SafeEdit (c.host.scale q) c.anchors E)
    (T : Tree) : ∀ z p, c.Marks q E z p → c.checkTree T z p = true → c.Outcome q E := by
  induction T with
  | dead fs =>
    intro z p M h
    simp only [checkTree] at h
    split at h
    · cases h
    · rename_i T e
      have nonneg := addFacts_sound c q E S hq safe z p M _ T e
      exact absurd nonneg (Int.not_le.mpr (evl_neg T 0 (c.k * c.s) _ (env_nonneg c q E hq) (and_left h)
        (of_decide_eq_true (and_right h)) (by rw [Nat.zero_add, env_scale]; exact hq)))
  | clash r w =>
    intro z p M h
    simp only [checkTree] at h
    have rel : evl (c.weight w) 0 (c.u q E r) = 0 :=
      relation_eq c _ (and_left (and_left (and_left h))) _
    have flagged := and_right (and_left (and_left h))
    have np := and_right (and_left h)
    have some_neg := and_right h
    -- all weights are nonpositive, and strictly negative ones sit at positive activations
    have key : ∀ (v : List Int) (i : Nat), negIn (p r) v i = true → allNonpos v = true →
        negIn (fun _ => false) v 0 = false → evl v i (c.u q E r) < 0 := by
      have weak : ∀ (v : List Int) (i : Nat), negIn (p r) v i = true → allNonpos v = true →
          evl v i (c.u q E r) ≤ 0 := by
        intro v i h1 h2
        exact Int.le_trans (evl_positives (p r) v i _ (M.2 r) h1)
          (evl_nonpos v i _ (fun _ => relu_nonneg _) h2)
      intro v
      induction v with
      | nil => intro i _ _ h; cases h
      | cons x v ih =>
        intro i h1 h2 h3
        simp only [negIn, Bool.or_false] at h1 h3
        rw [negIn_false v 1 0] at h3
        simp only [evl]
        have hx : x ≤ 0 := of_decide_eq_true (and_left h2)
        by_cases h0 : 0 ≤ x
        · have e : x = 0 := Int.le_antisymm hx h0
          subst e
          rw [Int.zero_mul, Int.zero_add]
          exact ih (i+1) (and_right h1) (and_right h2) h3
        · have rest := weak v (i+1) (and_right h1) (and_right h2)
          have pos : 0 < c.R q E r i := by
            rcases or_cases (and_left h1) with e | e
            · exact absurd (of_decide_eq_true e) h0
            · exact M.2 r i e
          have : 0 < c.u q E r i := by
            unfold R at pos; rcases relu_cases (c.u q E r i) with b | b <;> omega
          have := Int.mul_neg_of_neg_of_pos (Int.not_le.mp h0) this
          omega
    have strict := key _ 0 flagged np (by
      cases e : negIn (fun _ => false) (c.weight w) 0
      · rfl
      · rw [e] at some_neg; cases some_neg)
    rw [rel] at strict
    exact absurd strict (Int.lt_irrefl 0)
  | solved t cs =>
    intro z p M h
    cases t with
    | zero =>
      simp only [checkTree] at h
      exact Or.inr (fun r a hr ha =>
        pin_sound c q E S hq safe z p M 0 r a _ _ hr ha (allLt_spec (allLt_spec h r hr) a ha))
    | succ t =>
      simp only [checkTree] at h
      exact Or.inl ⟨t+1, Nat.succ_le_succ (Nat.zero_le t), of_decide_eq_true (and_left h),
        pin_sound c q E S hq safe z p M (t+1) _ _ _ _ S.free S.tagged (and_right h)⟩
  | split r a zero positive ih0 ih1 =>
    intro z p M h
    simp only [checkTree] at h
    have nn : 0 ≤ c.R q E r a := relu_nonneg _
    by_cases e : c.R q E r a = 0
    · refine ih0 _ _ ⟨fun r' a' h' => ?_, M.2⟩ (and_right (and_left h))
      rcases mark_true h' with ⟨e1, e2⟩ | h'
      · rw [e1, e2]; exact e
      · exact M.1 r' a' h'
    · refine ih1 _ _ ⟨M.1, fun r' a' h' => ?_⟩ (and_right h)
      rcases mark_true h' with ⟨e1, e2⟩ | h'
      · rw [e1, e2]; omega
      · exact M.2 r' a' h'

/-! ### From the outcome to the index -/

def tag (c : Cert) (E : Edit) : Int := dot c.d (E c.r0) (mat c.A c.a0)

theorem tag_value (q : Int) (hq : 0 < q) (E : Edit) (h : c.checkTag = true) (t : Nat) (ht : t ≤ c.N)
    (e : c.R q E c.r0 c.a0 = c.act t c.r0 c.a0 * q) : c.tag E = c.step * q * t := by
  have ht := allLt_spec (and_right h) t (Nat.lt_succ_of_le ht)
  have h1 := of_decide_eq_true (and_left ht)
  have h2 := of_decide_eq_true (and_right ht)
  have pos : 0 < c.R q E c.r0 c.a0 := by rw [e]; exact Int.mul_pos h2 hq
  have ue : c.R q E c.r0 c.a0 = c.u q E c.r0 c.a0 := by
    unfold R at pos ⊢; rcases relu_cases (c.u q E c.r0 c.a0) with b | b <;> omega
  rw [ue, u_eq, h1, Int.add_mul] at e
  have a1 : q * dot c.d (mat c.W c.r0) (mat c.A c.a0) =
      sumTo c.d (fun i => mat c.W c.r0 i * mat c.A c.a0 i) * q := Int.mul_comm _ _
  have a2 : (t : Int) * c.step * q = c.step * q * t := by rw [Int.mul_assoc, Int.mul_comm]
  unfold tag; omega

theorem spans_sound (r b : Nat) (y : Nat → Int) (e : Nat → Int)
    (hy : ∀ a, y a = sumTo c.d (fun i => e i * mat c.A a i))
    (h0 : ∀ a, a < c.s → 0 < c.act 0 r a → y a = 0) (L : List (List Int))
    (h : c.spans r b L = true) : y b = 0 := by
  induction L with
  | nil => cases h
  | cons w L ih =>
    simp only [spans] at h
    rcases or_cases h with g | g
    · have rel := and_left (and_left g)
      have nz := of_decide_eq_true (and_right (and_left g))
      have rest := allLt_spec (and_right g)
      have len : w.length ≤ c.s := of_decide_eq_true (and_left rel)
      have z := relation_eq c w rel e
      rw [show (fun a => sumTo c.d (fun i => e i * mat c.A a i)) = y from (funext hy).symm,
        evl_only w 0 b y (fun a ha hne => by
          rw [Nat.zero_add]
          rcases or_cases (rest a (Nat.lt_of_lt_of_le ha len)) with f | f
          · rcases or_cases f with f | f
            · exact absurd (Nat.eq_of_beq_eq_true f) hne
            · rw [of_decide_eq_true f, Int.zero_mul]
          · rw [h0 a (Nat.lt_of_lt_of_le ha len) (of_decide_eq_true f), Int.mul_zero]),
        Nat.zero_add] at z
      exact (Int.mul_eq_zero.mp z).resolve_left nz
    · exact ih g

theorem invisible_of_base (S : c.Shape) (hq : 0 < q)
    (safe : SafeEdit (c.host.scale q) c.anchors E) (h : c.checkSpan = true)
    (e : ∀ r a, r < c.k → a < c.s → c.R q E r a = c.act 0 r a * q) :
    Invisible (c.host.scale q) c.anchors E := by
  have all : ∀ r a, r < c.n → a < c.s → c.R q E r a = c.act 0 r a * q := by
    intro r a hr ha
    by_cases hk : r < c.k
    · exact e r a hk ha
    · have hj : r - c.k < c.m := by have := S.rows; omega
      have e1 := row_eq c q E S hq safe (r - c.k) a hj ha
      have e2 := row_eq c q noEdit S hq (fun _ _ _ _ => rfl) (r - c.k) a hj ha
      rw [show c.k + (r - c.k) = r by omega] at e1 e2
      have same : sumTo c.k (fun f => mat c.C (r - c.k) f * c.R q E f a) =
          sumTo c.k (fun f => mat c.C (r - c.k) f * c.R q noEdit f a) :=
        sumTo_congr _ _ _ (fun f hf => by rw [e f a hf ha, R_base c q hq, Int.mul_comm q])
      rw [same, ← e2, R_base c q hq] at e1
      have p := factor_pos c S r hr
      unfold factor at p
      rw [ite_eq_right hk] at p
      rw [Int.mul_comm (c.act 0 r a)]
      exact Int.eq_of_mul_eq_mul_left (Int.ne_of_gt p) e1
  intro x hx r hr
  rcases List.mem_map.mp hx with ⟨b, hb, rfl⟩
  have hb := List.mem_range.mp hb
  have pos : ∀ a, a < c.s → 0 < c.act 0 r a → dot c.d (E r) (mat c.A a) = 0 := by
    intro a ha h0
    have g := all r a hr ha
    have g0 : 0 < c.R q E r a := by rw [g]; exact Int.mul_pos h0 hq
    have ue : c.R q E r a = c.u q E r a := by
      unfold R at g0 ⊢; rcases relu_cases (c.u q E r a) with b | b <;> omega
    rw [act_zero] at h0 g
    have be : relu (dot c.d (mat c.W r) (mat c.A a)) = dot c.d (mat c.W r) (mat c.A a) := by
      rcases relu_cases (dot c.d (mat c.W r) (mat c.A a)) with b | b <;> omega
    rw [ue, u_eq, be, Int.mul_comm q] at g; omega
  rcases or_cases (allLt_spec (allLt_spec h r hr) b hb) with g | g
  · exact pos b hb (of_decide_eq_true g)
  · exact spans_sound c r b (fun a => dot c.d (E r) (mat c.A a)) (E r) (fun _ => rfl) pos c.ws g

theorem upper (T : Tree) (h : c.check T = true) (q : Int) (hq : 0 < q) :
    Suffices (c.host.scale q) c.anchors (c.N + 1) := by
  have S := shape_of_check c (and_left (and_left (and_left (and_left h))))
  have hT := and_right (and_left (and_left (and_left h)))
  have hs := and_right (and_left (and_left h))
  have step : 0 < c.step := of_decide_eq_true (and_left hT)
  have outcome : ∀ E, SafeEdit (c.host.scale q) c.anchors E → c.Outcome q E := fun E safe =>
    tree_sound c q E S hq safe T _ _ ⟨fun _ _ e => Bool.noConfusion e, fun _ _ e => Bool.noConfusion e⟩
      (and_right h)
  refine suffices_of_tag _ _ c.N (c.step * q) (Int.mul_pos step hq) c.tag ?_ ?_ ?_ ?_
  · exact sumTo_zero _ _ (fun _ _ => Int.zero_mul _)
  · intro e E; exact dot_add _ _ _ _
  · intro E safe
    rcases outcome E safe with ⟨t, _, ht, e⟩ | e
    · exact ⟨t, ht, tag_value c q hq E hT t ht e⟩
    · exact ⟨0, Nat.zero_le _, tag_value c q hq E hT 0 (Nat.zero_le _) (e _ _ S.free S.tagged)⟩
  · intro E safe zero
    rcases outcome E safe with ⟨t, h1, ht, e⟩ | e
    · have v := tag_value c q hq E hT t ht e
      rw [zero] at v
      have pos := Int.mul_pos (Int.mul_pos step hq) (Int.natCast_pos.mpr h1)
      rw [← v] at pos
      exact absurd pos (Int.lt_irrefl 0)
    · exact invisible_of_base c q E S hq safe hs e

theorem out_copies (t j a : Nat) :
    out c.host (total (List.replicate t c.edit)) (c.anchor a) j - out c.host noEdit (c.anchor a) j =
      c.drift t j a := by
  have e1 : ∀ r, pre c.host (total (List.replicate t c.edit)) (c.anchor a) r =
      sumTo c.d (fun i => (mat c.W r i + t * mat c.D r i) * mat c.A a i) := fun r =>
    sumTo_congr _ _ _ (fun i _ => by rw [total_replicate]; rfl)
  have e0 : ∀ r, relu (pre c.host noEdit (c.anchor a) r) = c.act 0 r a := fun r => by
    rw [act_zero]; congr 1
    exact sumTo_congr _ _ _ (fun i _ => by simp only [noEdit, Int.add_zero]; rfl)
  unfold out drift
  rw [show ∀ x y : Int, x - y = x + -1 * y from fun x y => by omega, ← sumTo_mul, ← sumTo_add]
  refine sumTo_congr _ _ _ (fun r _ => ?_)
  rw [e1, e0, Int.mul_sub]
  show mat c.C j r * c.act t r a + _ = _
  have : c.host.C j r = mat c.C j r := rfl
  rw [this]; omega

theorem copies_safe (h : c.checkPath = true) (t : Nat) (ht : t ≤ c.N) :
    Safe c.host c.anchors (List.replicate t c.edit) := by
  intro x hx j hj
  rcases List.mem_map.mp hx with ⟨a, ha, rfl⟩
  have := of_decide_eq_true (allLt_spec (allLt_spec (allLt_spec (and_left h) t (Nat.lt_succ_of_le ht))
    j hj) a (List.mem_range.mp ha))
  have := out_copies c t j a
  omega

theorem allLt_intro {n : Nat} {p : Nat → Bool} (h : ∀ i, i < n → p i = true) : allLt n p = true := by
  induction n with
  | zero => rfl
  | succ n ih =>
    simp only [allLt]
    rw [ih (fun i hi => h i (Nat.lt_succ_of_lt hi)), h n (Nat.lt_succ_self n)]; rfl

theorem copies_fail (h : c.checkPath = true) :
    ¬ Safe c.host c.anchors (List.replicate (c.N + 1) c.edit) := by
  intro safe
  have bad := and_right h
  rw [allLt_intro (fun j hj => allLt_intro (fun a ha => decide_eq_true (by
    rw [← out_copies, safe _ (c.mem_anchors a ha) j hj]; exact Int.sub_self _)))] at bad
  cases bad

/-- Copies of the edit at scale `q`. -/
theorem scaled_copies (q : Int) (hq : 0 < q) (t : Nat) :
    Safe (c.host.scale q) c.anchors (List.replicate t (fun r i => q * c.edit r i)) ↔
      Safe c.host c.anchors (List.replicate t c.edit) := by
  rw [← safe_scale c.host q hq, List.map_replicate]

/-- **A checked certificate proves the exact index** at every scale, so against all rational edits. -/
theorem index (T : Tree) (h : c.check T = true) (q : Int) (hq : 0 < q) :
    HasIndex (c.host.scale q) c.anchors (c.N + 1) := by
  have hp := and_right (and_left h)
  refine ⟨Nat.succ_le_succ (Nat.zero_le _), upper c T h q hq, fun k _ hk => ?_⟩
  exact not_suffices_of_copies _ _ (fun r i => q * c.edit r i) c.N
    (fun t ht => (scaled_copies c q hq t).mpr (copies_safe c hp t ht))
    (fun s => copies_fail c hp ((scaled_copies c q hq _).mp s)) k hk

theorem index_rational (T : Tree) (h : c.check T = true) :
    HasIndexQ c.host c.anchors (c.N + 1) :=
  ⟨Nat.succ_le_succ (Nat.zero_le _), fun q hq => upper c T h q hq,
    fun k h1 hk s => (index c T h 1 Int.one_pos).2.2 k h1 hk (s 1 Int.one_pos)⟩

/-- **Corridor law for a checked host.** -/
theorem corridor (T : Tree) (h : c.check T = true) (q : Int) (hq : 0 < q) (b : Nat) (hb : 1 ≤ b) :
    HasRestrictedIndex (c.host.scale q) c.anchors b (min b (c.N + 1)) := by
  have hp := and_right (and_left h)
  exact corridor_of_copies _ _ (fun r i => q * c.edit r i) c.N (upper c T h q hq)
    (fun t ht => (scaled_copies c q hq t).mpr (copies_safe c hp t ht))
    (fun s => copies_fail c hp ((scaled_copies c q hq _).mp s)) b hb

end Cert
end SpliceIndex

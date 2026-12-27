import SpliceIndexSpectrum.CorridorLaw
import SpliceIndexSpectrum.SingleAnchor
/-!
Four scope boundaries. Each one removes a hypothesis, or a tempting reading of the proof, and shows
what goes wrong: positive tolerance, joint edits of readout and weights, positive anchors that do
not span, and weights that are not unique along the path.
-/
namespace SpliceIndex

/-! ### 1. Positive tolerance destroys every finite checking size -/

/-- Every output moves by at most `eps`. -/
def SafeWithin (H : Host) (A : List Anchor) (eps : Int) (F : List Edit) : Prop :=
  ∀ a ∈ A, ∀ j, j < H.m →
    -eps ≤ out H (total F) a j - out H noEdit a j ∧ out H (total F) a j - out H noEdit a j ≤ eps

def SufficesWithin (H : Host) (A : List Anchor) (eps : Int) (k : Nat) : Prop :=
  ∀ F : List Edit, (∀ S : List Edit, S.Sublist F → S.length ≤ k → SafeWithin H A eps S) →
    ∀ S : List Edit, S.Sublist F → SafeWithin H A eps S

/-- One active neuron with weight `1` and readout `1`. -/
def unitHost : Host := { d := 1, n := 1, m := 1, W := fun _ _ => 1, C := fun _ _ => 1 }
def unitAnchor : Anchor := fun _ => 1
def smallStep (eps : Int) : Edit := fun _ _ => eps

theorem unit_out (q : Int) (E : Edit) :
    out (unitHost.scale q) E unitAnchor 0 = relu (q + E 0 0) := by
  show 0 + 1 * relu (0 + (q * 1 + E 0 0) * 1) = _
  rw [Int.zero_add, Int.one_mul, Int.zero_add, Int.mul_one, Int.mul_one]

theorem unit_drift (q eps : Int) (hq : 0 < q) (he : 0 ≤ eps) (t : Nat) :
    out (unitHost.scale q) (total (List.replicate t (smallStep eps))) unitAnchor 0 -
      out (unitHost.scale q) noEdit unitAnchor 0 = t * eps := by
  have h := Int.mul_nonneg (Int.natCast_nonneg t) he
  rw [unit_out, unit_out, total_replicate]
  show relu (q + t * eps) - relu (q + 0) = _
  rw [relu_of_nonneg (by omega), relu_of_nonneg (by omega)]; omega

/-- **Exact equality is essential.** For every tolerance `eps > 0` and every `k`, the unit host at
scale `k` with tolerance `k * eps` has a family of `k + 1` equal steps whose subfamilies of size at
most `k` all pass while the whole family fails. -/
theorem tolerance_destroys_finite_order (eps : Int) (he : 0 < eps) (k : Nat) (hk : 1 ≤ k) :
    ¬ SufficesWithin (unitHost.scale k) [unitAnchor] (k * eps) k := by
  have hq : (0 : Int) < k := Int.natCast_pos.mpr hk
  intro h
  have bad := h (List.replicate (k+1) (smallStep eps)) (fun S hS hl => ?_) _ (List.Sublist.refl _)
    unitAnchor (List.mem_singleton.mpr rfl) 0 Nat.one_pos
  · rw [unit_drift _ _ hq (Int.le_of_lt he), Int.natCast_add, Int.add_mul] at bad
    have := bad.2
    rw [Int.natCast_one, Int.one_mul] at this; omega
  · rw [(sublist_replicate hS).1]
    intro a ha j hj
    rw [List.mem_singleton.mp ha, show j = 0 from Nat.lt_one_iff.mp hj,
      unit_drift _ _ hq (Int.le_of_lt he)]
    have h1 := Int.mul_nonneg (Int.natCast_nonneg S.length) (Int.le_of_lt he)
    have h2 := Int.mul_le_mul_of_nonneg_right (Int.ofNat_le.mpr hl) (Int.le_of_lt he)
    have h3 : ((S.length : Nat) : Int) * eps ≤ (k : Int) * eps := h2
    exact ⟨by omega, h3⟩

/-- The same host under exact equality needs only single checks. -/
theorem unit_host_exact_index : HasIndexQ unitHost [unitAnchor] 1 := by
  refine ⟨Nat.le_refl 1, fun q hq => ?_, fun k h1 h2 => absurd h1 (Nat.not_le.mpr h2)⟩
  refine suffices_of_tag _ _ 0 1 Int.one_pos (fun _ => 0) rfl (fun _ _ => rfl)
    (fun _ _ => ⟨0, Nat.le_refl 0, rfl⟩) (fun E safe _ => ?_)
  intro a ha r hr
  have h := safe unitAnchor (List.mem_singleton.mpr rfl) 0 Nat.one_pos
  rw [unit_out, unit_out, relu_of_nonneg (x := q + noEdit 0 0) (by simp only [noEdit]; omega)] at h
  simp only [noEdit, Int.add_zero] at h
  rw [List.mem_singleton.mp ha, show r = 0 from Nat.lt_one_iff.mp hr]
  show 0 + E 0 0 * 1 = 0
  rcases relu_cases (q + E 0 0) with b | b <;> omega

/-! ### 2. Editing the readout together with the weights -/

structure JointEdit where
  readout : Edit
  weights : Edit

/-- Output after a family of joint edits. -/
def jointOut (H : Host) (F : List JointEdit) (a : Anchor) (j : Nat) : Int :=
  sumTo H.n (fun r => (H.C j r + total (F.map JointEdit.readout) j r) *
    relu (pre H (total (F.map JointEdit.weights)) a r))

def JointSafe (H : Host) (A : List Anchor) (F : List JointEdit) : Prop :=
  ∀ a ∈ A, ∀ j, j < H.m → jointOut H F a j = jointOut H [] a j

def JointSuffices (H : Host) (A : List Anchor) (k : Nat) : Prop :=
  ∀ F : List JointEdit, (∀ S : List JointEdit, S.Sublist F → S.length ≤ k → JointSafe H A S) →
    ∀ S : List JointEdit, S.Sublist F → JointSafe H A S

/-- Readout scaled by `p` and weights scaled by `q`: rational joint edits become integer ones. -/
def Host.scaleBoth (H : Host) (p q : Int) : Host :=
  { d := H.d, n := H.n, m := H.m, W := fun r i => q * H.W r i, C := fun j r => p * H.C j r }

/-- No finite checking size works for rational joint edits. -/
def JointInfinite (H : Host) (A : List Anchor) : Prop :=
  ∀ k, 1 ≤ k → ¬ ∀ p q : Int, 0 < p → 0 < q → JointSuffices (H.scaleBoth p q) A k

/-- Weight-only edits are joint edits, so an infinite order survives. -/
theorem joint_of_weights (H : Host) (A : List Anchor) (h : InfiniteIndexQ H A) : JointInfinite H A := by
  intro k hk all
  refine h k hk (fun q hq F hF S hS => ?_)
  have quiet : ∀ T : List Edit, total ((T.map (JointEdit.mk noEdit)).map JointEdit.readout) = noEdit := by
    intro T
    induction T with
    | nil => rfl
    | cons e T ih =>
      funext r i
      show 0 + total ((T.map (JointEdit.mk noEdit)).map JointEdit.readout) r i = 0
      rw [ih]; rfl
  have weights : ∀ T : List Edit, (T.map (JointEdit.mk noEdit)).map JointEdit.weights = T := by
    intro T
    induction T with
    | nil => rfl
    | cons e T ih => simp only [List.map_cons, ih]
  have same : ∀ (T : List Edit) (a : Anchor) (j : Nat),
      jointOut (H.scaleBoth 1 q) (T.map (JointEdit.mk noEdit)) a j = out (H.scale q) (total T) a j := by
    intro T a j
    unfold jointOut
    rw [quiet, weights]
    exact sumTo_congr _ _ _ (fun r _ => by
      show (1 * H.C j r + 0) * _ = H.C j r * _
      rw [Int.one_mul, Int.add_zero]; rfl)
  have iff : ∀ T : List Edit, JointSafe (H.scaleBoth 1 q) A (T.map (JointEdit.mk noEdit)) ↔
      Safe (H.scale q) A T := by
    intro T
    have base : ∀ a j, jointOut (H.scaleBoth 1 q) [] a j = out (H.scale q) noEdit a j :=
      fun a j => same [] a j
    unfold JointSafe Safe
    constructor
    · intro s a ha j hj; rw [← same, s a ha j hj, base]
    · intro s a ha j hj; rw [same, base]; exact s a ha j hj
  refine (iff S).mp (all 1 q Int.one_pos hq (F.map (JointEdit.mk noEdit)) (fun T hT hl => ?_) _ (hS.map _))
  rcases List.sublist_map_iff.mp hT with ⟨T', hT', e⟩
  subst e
  rw [List.length_map] at hl
  exact (iff T').mpr (hF T' hT' hl)

/-- The row functional that moves one or two preactivations along the anchor. -/
def rowPair (p s : Nat) (x y : Int) (a : Anchor) : Edit :=
  fun r i => (if r = p then x else if r = s then y else 0) * a i

def colPair (p s : Nat) (x y : Nat → Int) : Edit :=
  fun j r => if r = p then x j else if r = s then y j else 0

theorem rowPair_dot (d p s : Nat) (x y : Int) (a : Anchor) (r : Nat) :
    dot d (rowPair p s x y a r) a = (if r = p then x else if r = s then y else 0) * dot d a a :=
  dot_mul d _ a a

theorem pre_copies (H : Host) (e : Edit) (t : Nat) (a : Anchor) (r : Nat) :
    pre H (total (List.replicate t e)) a r = base H a r + t * dot H.d (e r) a := by
  rw [pre_eq, ← dot_mul]
  congr 2
  funext i; exact total_replicate e t r i

/-- An output in which only rows `p` and `s` differ from the start. -/
theorem jointOut_two (H : Host) (F : List JointEdit) (a : Anchor) (j p s : Nat) (hp : p < H.n)
    (hs : s < H.n) (hne : p ≠ s)
    (quiet : ∀ r, r < H.n → r ≠ p → r ≠ s → total (F.map JointEdit.readout) j r = 0 ∧
      dot H.d (total (F.map JointEdit.weights) r) a = 0) :
    jointOut H F a j = jointOut H [] a j +
      ((H.C j p + total (F.map JointEdit.readout) j p) *
        relu (pre H (total (F.map JointEdit.weights)) a p) - H.C j p * relu (base H a p)) +
      ((H.C j s + total (F.map JointEdit.readout) j s) *
        relu (pre H (total (F.map JointEdit.weights)) a s) - H.C j s * relu (base H a s)) := by
  have zero : ∀ r, (H.C j r + total (([] : List JointEdit).map JointEdit.readout) j r) *
      relu (pre H (total (([] : List JointEdit).map JointEdit.weights)) a r) =
      H.C j r * relu (base H a r) := by
    intro r
    show (H.C j r + 0) * relu (base H a r) = _
    rw [Int.add_zero]
  unfold jointOut
  rw [sumTo_point2 H.n p s hp hs hne _ (fun r => (H.C j r +
      total (([] : List JointEdit).map JointEdit.readout) j r) *
      relu (pre H (total (([] : List JointEdit).map JointEdit.weights)) a r)) (fun r hr h1 h2 => ?_)]
  · rw [zero p, zero s]
  · have := quiet r hr h1 h2
    rw [zero r, this.1, Int.add_zero, pre_eq, this.2, Int.add_zero]

/-- All base preactivations are zero: one exceptional edit and `k` helpers. -/
theorem joint_infinite_of_zero (H : Host) (a : Anchor) (hn : 2 ≤ H.n) (hm : 1 ≤ H.m)
    (ha : NonzeroAnchor H.d a) (hz : ∀ r, r < H.n → base H a r = 0) (k : Nat) :
    ¬ JointSuffices H [a] k := by
  let L := dot H.d a a
  have hL : 0 < L := dot_self_pos ha
  let X : JointEdit := ⟨colPair 0 1 (fun j => -1 - H.C j 0) (fun j => (2*k-1) - H.C j 1),
    rowPair 0 1 (2*k-1) 1 a⟩
  let Y : JointEdit := ⟨colPair 0 1 (fun _ => 0) (fun _ => -2), rowPair 0 1 (-2) 0 a⟩
  -- readout and preactivation of helpers alone and of helpers with the exceptional edit
  have col : ∀ (i j r : Nat), total ((List.replicate i Y).map JointEdit.readout) j r =
      i * (if r = 0 then 0 else if r = 1 then -2 else 0) := by
    intro i j r; rw [List.map_replicate, total_replicate]; rfl
  have row : ∀ (i r : Nat), dot H.d (total ((List.replicate i Y).map JointEdit.weights) r) a =
      i * ((if r = 0 then -2 else if r = 1 then 0 else 0) * L) := by
    intro i r
    rw [List.map_replicate, ← rowPair_dot, ← dot_mul]
    congr 1
    funext s; exact total_replicate _ i r s
  have colX : ∀ (i j r : Nat), total ((X :: List.replicate i Y).map JointEdit.readout) j r =
      X.readout j r + total ((List.replicate i Y).map JointEdit.readout) j r := fun _ _ _ => rfl
  have rowX : ∀ (i r : Nat), dot H.d (total ((X :: List.replicate i Y).map JointEdit.weights) r) a =
      (if r = 0 then (2*k-1 : Int) else if r = 1 then 1 else 0) * L +
        dot H.d (total ((List.replicate i Y).map JointEdit.weights) r) a := by
    intro i r
    rw [← rowPair_dot]
    exact dot_add H.d _ _ a
  have start : ∀ j, jointOut H [] a j = 0 := by
    intro j
    exact sumTo_zero _ _ (fun r hr => by
      show _ * relu (base H a r) = 0
      rw [hz r hr]; exact Int.mul_zero _)
  have z0 := hz 0 (by omega)
  have z1 := hz 1 (by omega)
  have off : ∀ r, r ≠ 0 → r ≠ 1 → ∀ x y : Int, (if r = 0 then x else if r = 1 then y else 0) = 0 :=
    fun r h0 h1 x y => by rw [ite_eq_right h0, ite_eq_right h1]
  have helpers : ∀ i j, jointOut H (List.replicate i Y) a j = 0 := by
    intro i j
    rw [jointOut_two H _ a j 0 1 (by omega) (by omega) (by decide) (fun r _ h0 h1 => by
      rw [col, row, off r h0 h1, off r h0 h1, Int.zero_mul, Int.mul_zero]; exact ⟨rfl, rfl⟩),
      start, pre_eq, pre_eq, row, row, z0, z1, ite_eq_left rfl, ite_eq_right (by decide),
      ite_eq_left rfl]
    have : (i : Int) * (-2 * L) ≤ 0 :=
      Int.mul_nonpos_of_nonneg_of_nonpos (Int.natCast_nonneg i) (by omega)
    rw [relu_of_nonpos (x := 0 + (i : Int) * (-2 * L)) (by omega), Int.zero_mul, Int.mul_zero,
      Int.mul_zero, Int.add_zero, relu_of_nonpos (Int.le_refl 0)]
    simp only [Int.mul_zero, Int.sub_self, Int.add_zero]
  have mixed : ∀ i j, jointOut H (X :: List.replicate i Y) a j =
      -relu ((2*k-1-2*i) * L) + (2*k-1-2*i) * L := by
    intro i j
    rw [jointOut_two H _ a j 0 1 (by omega) (by omega) (by decide) (fun r _ h0 h1 => by
      rw [colX, rowX, col, row, off r h0 h1, off r h0 h1, off r h0 h1, Int.zero_mul, Int.mul_zero]
      refine ⟨?_, rfl⟩
      rw [Int.add_zero]; exact off r h0 h1 _ _),
      start, pre_eq, pre_eq, rowX, rowX, row, row, colX, colX, col, col, z0, z1]
    show 0 + ((H.C j 0 + (-1 - H.C j 0 + i * 0)) * relu (0 + ((2*k-1) * L + i * (-2 * L))) -
      H.C j 0 * relu 0) + ((H.C j 1 + ((2*k-1) - H.C j 1 + i * -2)) *
        relu (0 + (1 * L + i * (0 * L))) - H.C j 1 * relu 0) = _
    rw [relu_of_nonpos (Int.le_refl 0), Int.mul_zero, Int.mul_zero, Int.zero_mul, Int.mul_zero,
      Int.mul_zero, Int.one_mul, Int.add_zero, Int.add_zero, Int.zero_add L, relu_of_nonneg (Int.le_of_lt hL)]
    have e1 : (0 : Int) + ((2*k-1) * L + i * (-2 * L)) = (2*k-1-2*i) * L := by
      rw [Int.zero_add, Int.sub_mul (2 * (k : Int) - 1), Int.neg_mul, Int.mul_neg, Int.mul_assoc 2 (i : Int) L,
        Int.mul_left_comm (i : Int) 2 L]; rfl
    have e2 : H.C j 0 + (-1 - H.C j 0) = -1 := by omega
    have e3 : H.C j 1 + ((2*k-1) - H.C j 1 + i * -2) = 2*k-1-2*i := by omega
    rw [e1, e2, e3, Int.neg_mul, Int.one_mul]; omega
  intro suff
  have full := suff (X :: List.replicate k Y) (fun S hS hl => ?_) _ (List.Sublist.refl _) a
    (List.mem_singleton.mpr rfl) 0 hm
  · rw [mixed, start] at full
    have neg : (2*(k:Int)-1-2*k) * L < 0 := Int.mul_neg_of_neg_of_pos (by omega) hL
    rw [relu_of_nonpos (Int.le_of_lt neg)] at full; omega
  · intro x hx j _
    rw [List.mem_singleton.mp hx, start]
    rcases sublist_cons_replicate hS with ⟨i, _, e⟩ | ⟨i, _, e⟩
    · rw [e]; exact helpers i j
    · subst e
      rw [List.length_cons, List.length_replicate] at hl
      rw [mixed, relu_of_nonneg (Int.mul_nonneg (by omega) (Int.le_of_lt hL))]; omega

/-- Along the exchange the two outputs balance as long as the falling row stays active. -/
theorem exchange_before (q τ w zp zs cp cs g L : Int) (hq : q = τ + w) (hc : cp = cs + g) :
    (q * (zp + zs) * cp + τ * (g * zp)) * (w * (zp * L)) +
      (q * (zp + zs) * cs + τ * (g * zp)) * (q * (zs * L) + τ * (zp * L)) =
    q * (zp + zs) * cp * (q * (zp * L)) + q * (zp + zs) * cs * (q * (zs * L)) := by
  subst hq; subst hc
  simp only [Int.mul_add, Int.add_mul]
  ac_rfl

theorem exchange_after (q τ v zp zs cp cs g L : Int) (hq : τ = q + v) (hc : cp = cs + g) :
    (q * (zp + zs) * cs + τ * (g * zp)) * (q * (zs * L) + τ * (zp * L)) =
    q * (zp + zs) * cp * (q * (zp * L)) + q * (zp + zs) * cs * (q * (zs * L)) +
      (q * (zp + zs) * cp + τ * (g * zp)) * (v * (zp * L)) := by
  subst hq; subst hc
  simp only [Int.mul_add, Int.add_mul]
  ac_rfl

/-- Row `p` is active, row `s` is not negative. Equal steps move weight from `p` to `s` while both
columns move by the same amount. The step size `e / q` is chosen so that only the last copy passes
the break. -/
theorem joint_exchange (H : Host) (a : Anchor) (p s : Nat) (hp : p < H.n) (hs : s < H.n) (hne : p ≠ s)
    (ha : NonzeroAnchor H.d a) (zp : 0 < base H a p) (zs : 0 ≤ base H a s) (j0 : Nat) (hj0 : j0 < H.m)
    (k q e : Nat) (h1 : k * e ≤ q) (h2 : q < (k+1) * e)
    (nz : (q : Int) * (base H a p + base H a s) * H.C j0 p +
      ((k+1) * e : Nat) * ((H.C j0 p - H.C j0 s) * base H a p) ≠ 0) :
    ¬ JointSuffices (H.scaleBoth (q * (base H a p + base H a s)) (q * dot H.d a a)) [a] k := by
  let L := dot H.d a a
  have hL : 0 < L := dot_self_pos ha
  let G := H.scaleBoth (q * (base H a p + base H a s)) (q * L)
  let X : JointEdit := ⟨colPair p s (fun j => e * ((H.C j p - H.C j s) * base H a p))
    (fun j => e * ((H.C j p - H.C j s) * base H a p)),
    rowPair p s (-(e * base H a p)) (e * base H a p) a⟩
  have hsp : s ≠ p := fun h => hne h.symm
  have baseG : ∀ r, base G a r = q * (base H a r * L) := by
    intro r
    have : base G a r = (q * L) * base H a r := base_scale H (q * L) a r
    rw [this, Int.mul_assoc, Int.mul_comm L]
  have col : ∀ (t j r : Nat), total ((List.replicate t X).map JointEdit.readout) j r =
      t * X.readout j r := by
    intro t j r; rw [List.map_replicate, total_replicate]
  have row : ∀ (t r : Nat), dot H.d (total ((List.replicate t X).map JointEdit.weights) r) a =
      t * ((if r = p then -(e * base H a p) else if r = s then e * base H a p else 0) * L) := by
    intro t r
    rw [List.map_replicate, ← rowPair_dot, ← dot_mul]
    congr 1
    funext i; exact total_replicate _ t r i
  have te : ∀ (t : Nat) (x : Int), (t : Int) * (e * x) = ((t * e : Nat) : Int) * x := by
    intro t x; rw [Int.natCast_mul, Int.mul_assoc]
  -- the drift after `t` copies
  have drift : ∀ (t j : Nat), jointOut G (List.replicate t X) a j - jointOut G [] a j =
      (q * (base H a p + base H a s) * H.C j p +
        ((t * e : Nat) : Int) * ((H.C j p - H.C j s) * base H a p)) *
          relu (q * (base H a p * L) - ((t * e : Nat) : Int) * (base H a p * L)) +
      (q * (base H a p + base H a s) * H.C j s +
        ((t * e : Nat) : Int) * ((H.C j p - H.C j s) * base H a p)) *
          (q * (base H a s * L) + ((t * e : Nat) : Int) * (base H a p * L)) -
      (q * (base H a p + base H a s) * H.C j p * (q * (base H a p * L)) +
        q * (base H a p + base H a s) * H.C j s * (q * (base H a s * L))) := by
    intro t j
    have zpL := Int.mul_nonneg (Int.le_of_lt zp) (Int.le_of_lt hL)
    have zsL := Int.mul_nonneg zs (Int.le_of_lt hL)
    have b1 := Int.mul_nonneg (Int.natCast_nonneg q) zpL
    have b2 := Int.mul_nonneg (Int.natCast_nonneg q) zsL
    have b3 := Int.mul_nonneg (Int.natCast_nonneg (t * e)) zpL
    have two := jointOut_two G (List.replicate t X) a j p s hp hs hne (fun r _ h0 h1 => by
      refine ⟨?_, ?_⟩
      · rw [col]
        show (t : Int) * (if r = p then _ else if r = s then _ else 0) = 0
        rw [ite_eq_right h0, ite_eq_right h1, Int.mul_zero]
      · refine (row t r).trans ?_
        rw [ite_eq_right h0, ite_eq_right h1, Int.zero_mul, Int.mul_zero])
    have rp : pre G (total ((List.replicate t X).map JointEdit.weights)) a p =
        q * (base H a p * L) - ((t * e : Nat) : Int) * (base H a p * L) := by
      rw [pre_eq, baseG]
      refine congrArg _ ((row t p).trans ?_)
      rw [ite_eq_left rfl, Int.neg_mul, Int.mul_neg, Int.mul_assoc, te]
    have rs : pre G (total ((List.replicate t X).map JointEdit.weights)) a s =
        q * (base H a s * L) + ((t * e : Nat) : Int) * (base H a p * L) := by
      rw [pre_eq, baseG]
      refine congrArg _ ((row t s).trans ?_)
      rw [ite_eq_right hsp, ite_eq_left rfl, Int.mul_assoc, te]
    have cp : total ((List.replicate t X).map JointEdit.readout) j p =
        ((t * e : Nat) : Int) * ((H.C j p - H.C j s) * base H a p) := by
      rw [col]
      show (t : Int) * (if p = p then _ else _) = _
      rw [ite_eq_left rfl, te]
    have cs : total ((List.replicate t X).map JointEdit.readout) j s =
        ((t * e : Nat) : Int) * ((H.C j p - H.C j s) * base H a p) := by
      rw [col]
      show (t : Int) * (if s = p then _ else if s = s then _ else _) = _
      rw [ite_eq_right hsp, ite_eq_left rfl, te]
    have gp : G.C j p = q * (base H a p + base H a s) * H.C j p := rfl
    have gs : G.C j s = q * (base H a p + base H a s) * H.C j s := rfl
    rw [two, rp, rs, cp, cs, gp, gs, baseG, baseG, relu_of_nonneg b1, relu_of_nonneg b2,
      relu_of_nonneg (Int.add_nonneg b2 b3)]
    omega
  have hc : ∀ j, H.C j p = H.C j s + (H.C j p - H.C j s) := fun j => by omega
  have small : ∀ t j, t ≤ k → jointOut G (List.replicate t X) a j = jointOut G [] a j := by
    intro t j ht
    have le : t * e ≤ q := Nat.le_trans (Nat.mul_le_mul_right e ht) h1
    have d := drift t j
    rw [← Int.sub_mul, relu_of_nonneg (Int.mul_nonneg (by omega)
      (Int.mul_nonneg (Int.le_of_lt zp) (Int.le_of_lt hL))),
      exchange_before q ((t * e : Nat) : Int) (q - ((t * e : Nat) : Int)) (base H a p) (base H a s)
        (H.C j p) (H.C j s) (H.C j p - H.C j s) L (by omega) (hc j)] at d
    omega
  intro suff
  have full := suff (List.replicate (k+1) X) (fun S hS hl => ?_) _ (List.Sublist.refl _) a
    (List.mem_singleton.mpr rfl) j0 hj0
  · have d := drift (k+1) j0
    have v : (0 : Int) < ((k+1) * e : Nat) - q := by omega
    have pos := Int.mul_pos v (Int.mul_pos zp hL)
    rw [← Int.sub_mul, relu_of_nonpos (Int.mul_nonpos_of_nonpos_of_nonneg (by omega)
      (Int.mul_nonneg (Int.le_of_lt zp) (Int.le_of_lt hL))), Int.mul_zero, Int.zero_add,
      exchange_after q (((k+1) * e : Nat) : Int) (((k+1) * e : Nat) - q) (base H a p) (base H a s)
        (H.C j0 p) (H.C j0 s) (H.C j0 p - H.C j0 s) L (by omega) (hc j0)] at d
    have full : jointOut G (List.replicate (k+1) X) a j0 = jointOut G [] a j0 := full
    refine (Int.mul_ne_zero nz (Int.ne_of_gt pos)) ?_
    show _ * (_ * (_ * L)) = _
    omega
  · intro x hx j _
    rw [List.mem_singleton.mp hx, (sublist_replicate hS).1]
    exact small _ j hl

/-- **The readout must stay frozen.** At one nonzero anchor, every host with at least two hidden rows
and no zero readout column has infinite order against joint edits of readout and weights. -/
theorem joint_edits_infinite (H : Host) (a : Anchor) (hn : 2 ≤ H.n) (hC : NoZeroColumns H)
    (ha : NonzeroAnchor H.d a) : JointInfinite H [a] := by
  by_cases neg : ∃ r, r < H.n ∧ base H a r < 0
  · rcases neg with ⟨r, hr, z⟩
    exact joint_of_weights H [a] (dead_infinite H a ha hC r hr z)
  have nn : ∀ r, r < H.n → 0 ≤ base H a r := fun r hr =>
    Int.not_lt.mp (fun z => neg ⟨r, hr, z⟩)
  clear neg
  intro k hk all
  by_cases pos : ∃ r, r < H.n ∧ 0 < base H a r
  · rcases pos with ⟨p, hp, zp⟩
    rcases hC p hp with ⟨j, hj, c⟩
    have other : ∃ s, s < H.n ∧ p ≠ s := by
      by_cases h0 : p = 0
      · exact ⟨1, hn, by omega⟩
      · exact ⟨0, by omega, h0⟩
    rcases other with ⟨s, hs, hne⟩
    have zs := nn s hs
    have hL : 0 < dot H.d a a := dot_self_pos ha
    have Z : 0 < base H a p + base H a s := by omega
    have use : ∀ q e : Nat, 0 < q → k * e ≤ q → q < (k+1) * e →
        (q : Int) * (base H a p + base H a s) * H.C j p +
          ((k+1) * e : Nat) * ((H.C j p - H.C j s) * base H a p) = 0 := by
      intro q e hq h1 h2
      refine Decidable.not_not.mp (fun nz => ?_)
      exact joint_exchange H a p s hp hs hne ha zp zs j hj k q e h1 h2 nz
        (all _ _ (Int.mul_pos (Int.natCast_pos.mpr hq) Z) (Int.mul_pos (Int.natCast_pos.mpr hq) hL))
    have e1 := use k 1 hk (by omega) (by omega)
    have e2 := use (2*k+1) 2 (by omega) (by omega) (by omega)
    have nonzero := Int.mul_ne_zero (Int.ne_of_gt Z) c
    rw [Int.mul_assoc] at e1 e2
    have c1 : (((2*k+1 : Nat)) : Int) = 2 * k + 1 := by omega
    have c2 : (((k+1) * 2 : Nat) : Int) = 2 * k + 2 := by omega
    have c3 : (((k+1) * 1 : Nat) : Int) = k + 1 := by omega
    rw [c1, c2] at e2
    rw [c3] at e1
    generalize (base H a p + base H a s) * H.C j p = x at e1 e2 nonzero
    generalize (H.C j p - H.C j s) * base H a p = y at e1 e2
    rw [Int.add_mul, Int.add_mul, Int.mul_assoc, Int.mul_assoc, Int.one_mul] at e2
    rw [Int.add_mul, Int.one_mul] at e1
    omega
  · have hz : ∀ r, r < H.n → base (H.scaleBoth 1 1) a r = 0 := by
      intro r hr
      have b : base (H.scaleBoth 1 1) a r = 1 * base H a r := base_scale H 1 a r
      have h1 := nn r hr
      have h2 : ¬ 0 < base H a r := fun z => pos ⟨r, hr, z⟩
      rw [b]; omega
    rcases hC 0 (by omega) with ⟨j, hj, _⟩
    exact joint_infinite_of_zero (H.scaleBoth 1 1) a hn (Nat.lt_of_le_of_lt (Nat.zero_le j) hj) ha hz k
      (all 1 1 Int.one_pos Int.one_pos)

/-! ### 3. Positive anchors that do not span need not force an infinite index -/

/-- The planar point `(x, y)` with the bias coordinate `1`. -/
def planePoint (x y : Int) : Anchor
  | 0 => x
  | 1 => y
  | 2 => 1
  | _ => 0

/-- One row whose preactivation is the first coordinate. -/
def fivePointHost : Host :=
  { d := 3, n := 1, m := 1, W := fun _ i => if i = 0 then 1 else 0, C := fun _ _ => 1 }

def fivePoints : List Anchor :=
  [planePoint 1 0, planePoint 2 0, planePoint 0 1, planePoint 0 (-1), planePoint (-1) 0]

theorem five_out (q : Int) (E : Edit) (x y : Int) :
    out (fivePointHost.scale q) E (planePoint x y) 0 =
      relu ((q + E 0 0) * x + E 0 1 * y + E 0 2) := by
  show 0 + 1 * relu (0 + (q * 1 + E 0 0) * x + (q * 0 + E 0 1) * y + (q * 0 + E 0 2) * 1) = _
  congr 1
  rw [Int.zero_add, Int.one_mul, Int.zero_add, Int.mul_one, Int.mul_zero, Int.zero_add, Int.zero_add,
    Int.mul_one]

/-- Only the first two anchors are positive at the start, and a nonzero functional vanishes on both,
so the positive anchors do not span. -/
theorem five_points_do_not_span :
    (∀ a ∈ fivePoints, 0 < base fivePointHost a 0 → a 1 = 0) ∧ (planePoint 0 1) ∈ fivePoints ∧
      (planePoint 0 1) 1 ≠ 0 := by
  refine ⟨?_, List.mem_cons_of_mem _ (List.mem_cons_of_mem _ List.mem_cons_self), by decide⟩
  intro a ha
  simp only [fivePoints, List.mem_cons, List.not_mem_nil, or_false] at ha
  rcases ha with h | h | h | h | h <;> subst h <;> decide

/-- **Index one without spanning positive anchors.** The zero activations pin the row. -/
theorem five_points_index_one : HasIndexQ fivePointHost fivePoints 1 := by
  refine ⟨Nat.le_refl 1, fun q hq => ?_, fun k h1 h2 => absurd h1 (Nat.not_le.mpr h2)⟩
  refine suffices_of_tag _ _ 0 1 Int.one_pos (fun _ => 0) rfl (fun _ _ => rfl)
    (fun _ _ => ⟨0, Nat.le_refl 0, rfl⟩) (fun E safe _ => ?_)
  have s1 := safe _ List.mem_cons_self 0 Nat.one_pos
  have s2 := safe _ (List.mem_cons_of_mem _ List.mem_cons_self) 0 Nat.one_pos
  have s3 := safe _ (List.mem_cons_of_mem _ (List.mem_cons_of_mem _ List.mem_cons_self)) 0 Nat.one_pos
  have s4 := safe _ (List.mem_cons_of_mem _ (List.mem_cons_of_mem _ (List.mem_cons_of_mem _
    List.mem_cons_self))) 0 Nat.one_pos
  rw [five_out, five_out] at s1 s2 s3 s4
  simp only [noEdit, Int.add_zero, Int.mul_one, Int.mul_zero, Int.mul_neg, Int.zero_add] at s1 s2 s3 s4
  rw [relu_of_nonneg (x := q) (by omega)] at s1
  rw [relu_of_nonneg (x := q * 2) (by omega)] at s2
  rw [relu_of_nonneg (x := 0) (Int.le_refl 0)] at s3
  rw [relu_of_nonneg (x := -0) (by decide)] at s4
  have e : E 0 0 = 0 ∧ E 0 1 = 0 ∧ E 0 2 = 0 := by
    rcases relu_cases (q + E 0 0 + E 0 2) with b1 | b1 <;>
    rcases relu_cases ((q + E 0 0) * 2 + E 0 2) with b2 | b2 <;>
    rcases relu_cases (E 0 1 + E 0 2) with b3 | b3 <;>
    rcases relu_cases (-E 0 1 + E 0 2) with b4 | b4 <;>
    exact ⟨by omega, by omega, by omega⟩
  intro a _ r hr
  rw [show r = 0 from Nat.lt_one_iff.mp hr]
  show 0 + E 0 0 * a 0 + E 0 1 * a 1 + E 0 2 * a 2 = 0
  rw [e.1, e.2.1, e.2.2]
  simp only [Int.zero_mul, Int.add_zero]

/-! ### 4. Safe weights need not be unique along the path -/

def planeVector (x y : Int) : Anchor
  | 0 => x
  | 1 => y
  | _ => 0

/-- The positive triangle `e1, e2, -e1-e2`, no bias. -/
def triangleAnchors : List Anchor := [planeVector 1 0, planeVector 0 1, planeVector (-1) (-1)]

/-- One row with weights `(-3, -3)` and readout `1`. -/
def slackHost : Host := { d := 2, n := 1, m := 1, W := fun _ _ => -3, C := fun _ _ => 1 }

/-- The edit `(-1, 1)`, which leads to the weights `(-4, -2)`. -/
def slackEdit : Edit := fun _ i => if i = 0 then -1 else 1

/-- **Different weights, equal activations.** The preactivations `(-3, -3, 6)` and `(-4, -2, 6)`
differ and give the same activations `(0, 0, 6)`, so the edit is safe but not invisible. -/
theorem safe_weights_not_unique :
    triangleAnchors.map (fun a => pre slackHost noEdit a 0) = [-3, -3, 6] ∧
    triangleAnchors.map (fun a => pre slackHost slackEdit a 0) = [-4, -2, 6] ∧
    triangleAnchors.map (fun a => relu (pre slackHost slackEdit a 0)) = [0, 0, 6] ∧
    SafeEdit slackHost triangleAnchors slackEdit ∧ ¬ Invisible slackHost triangleAnchors slackEdit := by
  refine ⟨by decide, by decide, by decide, ?_, ?_⟩
  · intro a ha j hj
    rw [show j = 0 from Nat.lt_one_iff.mp hj]
    simp only [triangleAnchors, List.mem_cons, List.not_mem_nil, or_false] at ha
    rcases ha with h | h | h <;> subst h <;> decide
  · intro h
    exact absurd (h _ List.mem_cons_self 0 Nat.one_pos) (by decide)

end SpliceIndex

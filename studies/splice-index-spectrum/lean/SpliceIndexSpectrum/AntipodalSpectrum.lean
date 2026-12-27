import SpliceIndexSpectrum.EdgeLemmas
/-!
Anchors `+1` and `-1` without bias. For every `N` and every weight scale `q > 0` the explicit integer
host below has splice index exactly `N + 1`. It has `4 N + 10` hidden rows and `3 N + 7` outputs, and
no zero column and no zero row in its readout.
-/
namespace SpliceIndex

theorem sumTo_single (n i : Nat) (c : Int) (x : Nat → Int) (hi : i < n) :
    sumTo n (fun r => (if r = i then c else 0) * x r) = c * x i := by
  rw [sumTo_point n i hi _ (fun _ => 0) (fun r _ hr => by rw [ite_eq_right hr, Int.zero_mul]),
    sumTo_zero n (fun _ => 0) (fun _ _ => rfl), ite_eq_left rfl]
  omega

/-- Dense coefficient at `r` of a sparse row given as (index, coefficient) pairs. -/
def coef : List (Nat × Int) → Nat → Int
  | [], _ => 0
  | p :: l, r => (if r = p.1 then p.2 else 0) + coef l r

def ev : List (Nat × Int) → (Nat → Int) → Int
  | [], _ => 0
  | p :: l, x => p.2 * x p.1 + ev l x

theorem sum_coef (n : Nat) (l : List (Nat × Int)) (x : Nat → Int) (h : ∀ p ∈ l, p.1 < n) :
    sumTo n (fun r => coef l r * x r) = ev l x := by
  induction l with
  | nil => exact sumTo_zero n _ (fun r _ => Int.zero_mul _)
  | cons p l ih =>
    have e : sumTo n (fun r => coef (p :: l) r * x r)
        = sumTo n (fun r => (if r = p.1 then p.2 else 0) * x r + coef l r * x r) :=
      sumTo_congr n _ _ (fun r _ => Int.add_mul _ _ _)
    rw [e, sumTo_add, sumTo_single n p.1 p.2 x (h p (List.Mem.head _)),
      ih (fun q hq => h q (List.Mem.tail _ hq))]
    rfl

/-! ### The host. With `L = 2 N + 5`, row `j < L` has weight `2 - j` and row `L + j` has weight `j - 2`.
One plasmid adds `2` to each of the first `L` rows and `-2` to each of the others. -/

/-- Sparse readout rows. The first `2 N + 4` rows compare the pair `j, L + j` with the pair `2, L + 2`
and skip `j = 2`, where that comparison would be empty. -/
def rel (N j : Nat) : List (Nat × Int) :=
  if j < 2 then [(j,1),(2*N+5+j,-1),(2,-1),(2*N+5+2,1)]
  else if j < 2*N+4 then [(j+1,1),(2*N+5+(j+1),-1),(2,-1),(2*N+5+2,1)]
  else if j < 2*N+4+(N+2) then
    [(2*(j-(2*N+4)),1),(2*(j-(2*N+4))+1,-2),(2*(j-(2*N+4))+2,1)]
  else [(1,1),(2*N+5+(2*N+3),1)]

def wt (N r : Nat) : Int := if r < 2*N+5 then 2 - (r:Int) else (r:Int) - (2*N+5) - 2
def dir (N r : Nat) : Int := if r < 2*N+5 then 2 else -2

def host (N : Nat) (q : Int) : Host where
  d := 1
  n := 2*(2*N+5)
  m := 2*N+4+(N+2)+1
  W := fun r _ => q * wt N r
  C := fun j r => coef (rel N j) r

def plasmid (N : Nat) (q : Int) : Edit := fun r _ => q * dir N r

def pair : List Anchor := [fun _ => 1, fun _ => -1]

/-- Output index of the comparison row for the pair `j, L + j`. -/
def slot (j : Nat) : Nat := if j < 2 then j else j - 1

theorem rel_row (N j : Nat) (h : j < 2*N+5) (h2 : j ≠ 2) :
    slot j < 2*N+4 ∧ rel N (slot j) = [(j,1),(2*N+5+j,-1),(2,-1),(2*N+5+2,1)] := by
  unfold slot rel
  by_cases c : j < 2
  · rw [ite_eq_left c, ite_eq_left c]; exact ⟨by omega, rfl⟩
  · rw [ite_eq_right c, ite_eq_right (by omega), ite_eq_left (by omega), Nat.sub_add_cancel (by omega)]
    exact ⟨by omega, rfl⟩
theorem rel_slot (N j : Nat) (h : j < 2*N+4) : ∃ i, i < 2*N+5 ∧ i ≠ 2 ∧
    rel N j = [(i,1),(2*N+5+i,-1),(2,-1),(2*N+5+2,1)] := by
  unfold rel
  by_cases c : j < 2
  · exact ⟨j, by omega, by omega, by rw [ite_eq_left c]⟩
  · exact ⟨j+1, by omega, by omega, by rw [ite_eq_right c, ite_eq_left h]⟩
theorem rel_mid (N s : Nat) (h : s < N+2) :
    rel N (2*N+4+s) = [(2*s,1),(2*s+1,-2),(2*s+2,1)] := by
  unfold rel
  rw [ite_eq_right (by omega), ite_eq_right (by omega), ite_eq_left (by omega), Nat.add_sub_cancel_left]
theorem rel_end (N : Nat) : rel N (2*N+4+(N+2)) = [(1,1),(2*N+5+(2*N+3),1)] := by
  unfold rel
  rw [ite_eq_right (by omega), ite_eq_right (by omega), ite_eq_right (by omega)]

/-- The three kinds of readout rows. -/
theorem rel_cases (N j : Nat) (h : j < 2*N+4+(N+2)+1) :
    j < 2*N+4 ∨ (∃ s, s < N+2 ∧ j = 2*N+4+s) ∨ j = 2*N+4+(N+2) := by
  by_cases a : j < 2*N+4
  · exact Or.inl a
  · by_cases b : j < 2*N+4+(N+2)
    · exact Or.inr (Or.inl ⟨j-(2*N+4), by omega, by omega⟩)
    · exact Or.inr (Or.inr (by omega))

theorem rel_lt (N j : Nat) (hj : j < 2*N+4+(N+2)+1) : ∀ p ∈ rel N j, p.1 < 2*(2*N+5) := by
  intro p hp
  rcases rel_cases N j hj with h | ⟨s, hs, h⟩ | h
  · rcases rel_slot N j h with ⟨i, hi, _, e⟩
    rw [e] at hp
    simp only [List.mem_cons, List.not_mem_nil, or_false] at hp
    rcases hp with h|h|h|h <;> subst h <;> simp only <;> omega
  · rw [h, rel_mid N s hs] at hp
    simp only [List.mem_cons, List.not_mem_nil, or_false] at hp
    rcases hp with h|h|h <;> subst h <;> simp only <;> omega
  · rw [h, rel_end] at hp
    simp only [List.mem_cons, List.not_mem_nil, or_false] at hp
    rcases hp with h|h <;> subst h <;> simp only <;> omega

/-- New weight of row `r`. -/
def nw (N : Nat) (q : Int) (E : Edit) (r : Nat) : Int := q * wt N r + E r 0

theorem out_eq (N : Nat) (q : Int) (E : Edit) (s : Int) (j : Nat) (hj : j < 2*N+4+(N+2)+1) :
    out (host N q) E (fun _ => s) j = ev (rel N j) (fun r => relu (nw N q E r * s)) := by
  unfold out
  rw [← sum_coef (2*(2*N+5)) (rel N j) _ (rel_lt N j hj)]
  apply sumTo_congr
  intro r _
  simp only [host, pre, sumTo, nw, Int.zero_add]

/-- The equations of a safe edit, in terms of the new weights. -/
def Eqs (N : Nat) (q : Int) (v : Nat → Int) : Prop :=
  ∀ j, j < 2*N+4+(N+2)+1 →
    ev (rel N j) (fun r => relu (v r)) = ev (rel N j) (fun r => relu (q * wt N r)) ∧
    ev (rel N j) (fun r => relu (-v r)) = ev (rel N j) (fun r => relu (-(q * wt N r)))

theorem safeEdit_iff (N : Nat) (q : Int) (E : Edit) :
    SafeEdit (host N q) pair E ↔ Eqs N q (nw N q E) := by
  have key : ∀ (E : Edit) (j : Nat), j < 2*N+4+(N+2)+1 → out (host N q) E (fun _ => 1) j = ev (rel N j) (fun r => relu (nw N q E r)) ∧
      out (host N q) E (fun _ => -1) j = ev (rel N j) (fun r => relu (-nw N q E r)) := by
    intro E j hj
    rw [out_eq N q E _ j hj, out_eq N q E _ j hj]
    constructor <;> congr 1 <;> funext r <;> congr 1 <;> omega
  have z : ∀ r, nw N q noEdit r = q * wt N r := fun r => Int.add_zero _
  constructor
  · intro h j hj
    have h1 := h (fun _ => 1) (List.Mem.head _) j hj
    have h2 := h (fun _ => -1) (List.Mem.tail _ (List.Mem.head _)) j hj
    rw [(key _ j hj).1, (key _ j hj).1] at h1
    rw [(key _ j hj).2, (key _ j hj).2] at h2
    simp only [z] at h1 h2
    exact ⟨h1, h2⟩
  · intro h a ha j hj
    have := h j hj
    unfold pair at ha
    simp only [List.mem_cons, List.not_mem_nil, or_false] at ha
    rcases ha with e|e <;> subst e
    · rw [(key _ j hj).1, (key _ j hj).1]; simp only [z]; exact this.1
    · rw [(key _ j hj).2, (key _ j hj).2]; simp only [z]; exact this.2

/-! ### Rigidity: a safe edit is `t` copies of the plasmid for one integer `0 ≤ t ≤ N` -/

/-- Three equally spaced samples of two complementary nonnegative affine functions. One of the two
functions vanishes at all three samples. -/
theorem one_side (p0 p1 p2 n0 n1 n2 : Int) (hp0 : 0 ≤ p0) (hp2 : 0 ≤ p2) (hn0 : 0 ≤ n0)
    (hn2 : 0 ≤ n2) (c : p1 = 0 ∨ n1 = 0) (lp : p0 - 2 * p1 + p2 = 0) (ln : n0 - 2 * n1 + n2 = 0) :
    (p0 = 0 ∧ p1 = 0 ∧ p2 = 0) ∨ (n0 = 0 ∧ n1 = 0 ∧ n2 = 0) := by
  rcases c with c | c
  · exact Or.inl ⟨by omega, c, by omega⟩
  · exact Or.inr ⟨by omega, c, by omega⟩

/-- One unit interval of the time grid. `e` is its left end. Rows `x` and `y` are a row and its mirror. -/
theorem interval (q e M M' x0 x1 x2 y0 y1 y2 : Int) (hq : 0 < q)
    (a0 : relu x0 - relu y0 = M - e) (b0 : relu (-x0) - relu (-y0) = e - M')
    (a1 : relu x1 - relu y1 = M - (e+q)) (b1 : relu (-x1) - relu (-y1) = (e+q) - M')
    (a2 : relu x2 - relu y2 = M - (e+2*q)) (b2 : relu (-x2) - relu (-y2) = (e+2*q) - M')
    (l : relu x0 - 2 * relu x1 + relu x2 = 0) (l' : relu (-x0) - 2 * relu (-x1) + relu (-x2) = 0) :
    ((M ≤ e ∧ M' ≤ e) ∧ (x0 = M'-e ∧ x1 = M'-(e+q) ∧ x2 = M'-(e+2*q)) ∧
      y0 = e-M ∧ y1 = e+q-M ∧ y2 = e+2*q-M) ∨
    ((e+2*q ≤ M ∧ e+2*q ≤ M') ∧ (x0 = M-e ∧ x1 = M-(e+q) ∧ x2 = M-(e+2*q)) ∧
      y0 = e-M' ∧ y1 = e+q-M' ∧ y2 = e+2*q-M') := by
  have ⟨p0, n0, _, d0⟩ := relu_split x0
  have ⟨_, _, z1, d1⟩ := relu_split x1
  have ⟨p2, n2, _, d2⟩ := relu_split x2
  have ⟨r0, s0, _, c0⟩ := relu_split y0
  have ⟨_, _, w1, c1⟩ := relu_split y1
  have ⟨r2, s2, _, c2⟩ := relu_split y2
  have X := one_side _ _ _ _ _ _ p0 p2 n0 n2 z1 l l'
  have Y := one_side _ _ _ _ _ _ r0 r2 s0 s2 w1 (by omega) (by omega)
  clear z1 w1 l l'
  rcases X with ⟨u0, u1, u2⟩ | ⟨u0, u1, u2⟩ <;> rcases Y with ⟨v0, v1, v2⟩ | ⟨v0, v1, v2⟩
  · exact absurd hq (by omega)
  · exact Or.inl ⟨⟨by omega, by omega⟩, ⟨by omega, by omega, by omega⟩, by omega, by omega, by omega⟩
  · exact Or.inr ⟨⟨by omega, by omega⟩, ⟨by omega, by omega, by omega⟩, by omega, by omega, by omega⟩
  · exact absurd hq (by omega)

theorem wt_lo (N j : Nat) (h : j < 2*N+5) : wt N j = 2 - (j:Int) := by unfold wt; rw [ite_eq_left h]
theorem wt_hi (N j : Nat) : wt N (2*N+5+j) = (j:Int) - 2 := by
  unfold wt; rw [ite_eq_right (by omega)]; omega
theorem dir_lo (N j : Nat) (h : j < 2*N+5) : dir N j = 2 := by unfold dir; rw [ite_eq_left h]
theorem dir_hi (N j : Nat) : dir N (2*N+5+j) = -2 := by unfold dir; rw [ite_eq_right (by omega)]

section rigid
variable (N : Nat) (q : Int) (hq : 0 < q) (v : Nat → Int) (H : Eqs N q v)
include H

theorem row_eq (j : Nat) (h : j < 2*N+5) :
    relu (v j) - relu (v (2*N+5+j)) = (relu (v 2) - relu (v (2*N+5+2))) - (q*(j:Int) - 2*q) ∧
    relu (-v j) - relu (-v (2*N+5+j)) = (q*(j:Int) - 2*q) - (relu (-v (2*N+5+2)) - relu (-v 2)) := by
  by_cases h2 : j = 2
  · subst h2
    have e5 := Int.mul_comm q ((2:Nat):Int)
    constructor <;> omega
  have hh := H (slot j) (by have := (rel_row N j h h2).1; omega)
  rw [(rel_row N j h h2).2] at hh
  simp only [ev, wt_lo N j h, wt_hi, wt_lo N 2 (by omega)] at hh
  have e1 : q * (2 - (j:Int)) = 2*q - q*(j:Int) := by rw [Int.mul_sub, Int.mul_comm q 2]
  have e2 : q * ((j:Int) - 2) = q*(j:Int) - 2*q := by rw [Int.mul_sub, Int.mul_comm q 2]
  have e3 : q * (2 - ((2:Nat):Int)) = 0 := by
    rw [show (2 - ((2:Nat):Int)) = 0 from rfl, Int.mul_zero]
  have e4 : q * (((2:Nat):Int) - 2) = 0 := by
    rw [show (((2:Nat):Int) - 2) = 0 from rfl, Int.mul_zero]
  rw [e1, e2, e3, e4] at hh
  have t1 := relu_split (2*q - q*(j:Int))
  rw [show -(2*q - q*(j:Int)) = q*(j:Int) - 2*q by omega] at t1 hh
  rw [show -(q*(j:Int) - 2*q) = 2*q - q*(j:Int) by omega] at hh
  constructor <;> omega

include hq

theorem mid_eq (s : Nat) (h : s < N+2) :
    relu (v (2*s)) - 2 * relu (v (2*s+1)) + relu (v (2*s+2)) = 0 ∧
    relu (-v (2*s)) - 2 * relu (-v (2*s+1)) + relu (-v (2*s+2)) = 0 := by
  have hh := H (2*N+4+s) (by omega)
  rw [rel_mid N s h] at hh
  simp only [ev, wt_lo N (2*s) (by omega), wt_lo N (2*s+1) (by omega), wt_lo N (2*s+2) (by omega)] at hh
  simp only [← Int.mul_neg, relu_scale q _ hq] at hh
  have z : ∀ x y z : Int, x - 2*y + z = 0 → 1 * (q*x) + (-2 * (q*y) + (1 * (q*z) + 0)) = 0 := by
    intro x y z h
    have : q * (x - 2*y + z) = 0 := by rw [h, Int.mul_zero]
    rw [Int.mul_add, Int.mul_sub, Int.mul_left_comm] at this
    omega
  have a := relu_split (2 - ((2*s:Nat):Int))
  have b := relu_split (2 - ((2*s+1:Nat):Int))
  have c := relu_split (2 - ((2*s+2:Nat):Int))
  rw [z _ _ _ (by omega), z _ _ _ (by omega)] at hh
  constructor <;> omega

theorem end_eq : relu (-v 1) = 0 ∧ relu (-v (2*N+5+(2*N+3))) = 0 := by
  have hh := (H (2*N+4+(N+2)) (by omega)).2
  rw [rel_end N] at hh
  simp only [ev, wt_lo N 1 (by omega), wt_hi] at hh
  simp only [← Int.mul_neg, relu_scale q _ hq] at hh
  have a := relu_split (2 - ((1:Nat):Int))
  have b := relu_split (((2*N+3:Nat):Int) - 2)
  rw [show relu (-(2 - ((1:Nat):Int))) = 0 by omega,
    show relu (-(((2*N+3:Nat):Int) - 2)) = 0 by omega, Int.mul_zero] at hh
  have c := relu_split (v 1)
  have d := relu_split (v (2*N+5+(2*N+3)))
  constructor <;> omega

/-- Every safe edit is `t` copies of the plasmid on every row, `0 ≤ t ≤ N`. -/
theorem rigid : ∃ t : Nat, t ≤ N ∧ (∀ j, j < 2*N+5 →
    v j = q*(2*(t:Int)) + 2*q - q*(j:Int) ∧ v (2*N+5+j) = q*(j:Int) - 2*q - q*(2*(t:Int))) := by
  generalize hM : relu (v 2) - relu (v (2*N+5+2)) = M
  generalize hM' : relu (-v (2*N+5+2)) - relu (-v 2) = M'
  have I := fun (s : Nat) (h : s < N+2) => by
    have r0 := row_eq N q v H (2*s) (by omega)
    have r1 := row_eq N q v H (2*s+1) (by omega)
    have r2 := row_eq N q v H (2*s+2) (by omega)
    have m := mid_eq N q hq v H s h
    rw [hM, hM'] at r0 r1 r2
    have c1 : q*((2*s+1:Nat):Int) - 2*q = (q*((2*s:Nat):Int) - 2*q) + q := by
      rw [Int.natCast_add, Int.mul_add]; have := Int.mul_one q; omega
    have c2 : q*((2*s+2:Nat):Int) - 2*q = (q*((2*s:Nat):Int) - 2*q) + 2*q := by
      rw [Int.natCast_add, Int.mul_add]; have := Int.mul_comm q ((2:Nat):Int); omega
    rw [c1] at r1; rw [c2] at r2
    exact interval q (q*((2*s:Nat):Int) - 2*q) M M' _ _ _ _ _ _ hq r0.1 r0.2 r1.1 r1.2 r2.1 r2.2 m.1 m.2
  have E := end_eq N q hq v H
  have first : q*((2*0:Nat):Int) ≤ M ∧ q*((2*0:Nat):Int) ≤ M' := by
    have z : q*((2*0:Nat):Int) = 0 := Int.mul_zero q
    rcases I 0 (by omega) with ⟨a, b, _⟩ | ⟨a, _⟩
    · have := relu_split (v 1); have b := b.2.1; simp only [Nat.mul_zero, Nat.zero_add] at b z a; omega
    · exact ⟨by omega, by omega⟩
  have step : ∀ s, s < N+2 → (q*((2*s:Nat):Int) ≤ M ∧ q*((2*s:Nat):Int) ≤ M') ∨
      ∃ t, t < s ∧ M = q*((2*t:Nat):Int) ∧ M' = q*((2*t:Nat):Int) := by
    intro s
    induction s with
    | zero => intro _; exact Or.inl first
    | succ s ih =>
      intro h
      rcases ih (by omega) with a | ⟨t, ht, e⟩
      · have c2 : q*((2*(s+1):Nat):Int) = q*((2*s:Nat):Int) + 2*q := by
          rw [show 2*(s+1) = 2*s+2 from rfl, Int.natCast_add, Int.mul_add]
          have := Int.mul_comm q ((2:Nat):Int); omega
        rcases I (s+1) h with ⟨b, _⟩ | ⟨b, _⟩
        · exact Or.inr ⟨s, Nat.lt_succ_self s, by omega, by omega⟩
        · exact Or.inl ⟨by omega, by omega⟩
      · exact Or.inr ⟨t, by omega, e⟩
  have last : ∃ t, t < N+1 ∧ M = q*((2*t:Nat):Int) ∧ M' = q*((2*t:Nat):Int) := by
    rcases step (N+1) (by omega) with a | a
    · exfalso
      rcases I (N+1) (by omega) with ⟨b, _⟩ | ⟨b, _, _, c, _⟩
      · omega
      · have := relu_split (v (2*N+5+(2*N+3)))
        rw [show 2*(N+1)+1 = 2*N+3 by omega] at c
        omega
    · exact a
  rcases last with ⟨t, ht, e, e'⟩
  refine ⟨t, by omega, ?_⟩
  have fin : ∀ s, s < N+2 → ∀ j, (j = 2*s ∨ j = 2*s+1 ∨ j = 2*s+2) →
      v j = M + 2*q - q*(j:Int) ∧ v (2*N+5+j) = q*(j:Int) - 2*q - M := by
    intro s h j hj
    have c1 : q*((2*s+1:Nat):Int) = q*((2*s:Nat):Int) + q := by
      rw [Int.natCast_add, Int.mul_add]; have := Int.mul_one q; omega
    have c2 : q*((2*s+2:Nat):Int) = q*((2*s:Nat):Int) + 2*q := by
      rw [Int.natCast_add, Int.mul_add]; have := Int.mul_comm q ((2:Nat):Int); omega
    rcases I s h with ⟨_, b, c⟩ | ⟨_, b, c⟩ <;> rcases hj with hj | hj | hj <;> subst hj <;>
      constructor <;> omega
  intro j hj
  have g : v j = M + 2*q - q*(j:Int) ∧ v (2*N+5+j) = q*(j:Int) - 2*q - M := by
    by_cases h : j < 2*N+4
    · exact fin (j/2) (by omega) j (by
        rcases Nat.mod_two_eq_zero_or_one j with m | m
        · exact Or.inl (by omega)
        · exact Or.inr (Or.inl (by omega)))
    · exact fin (N+1) (by omega) j (Or.inr (Or.inr (by omega)))
  have : ((2*t:Nat):Int) = 2*(t:Int) := by omega
  rw [this] at e
  constructor <;> omega
end rigid

/-! ### The path is safe -/

theorem ev_congr (l : List (Nat × Int)) (x y : Nat → Int) (h : ∀ p ∈ l, x p.1 = y p.1) : ev l x = ev l y := by
  induction l with
  | nil => rfl
  | cons p l ih =>
    simp only [ev]
    rw [h p (List.Mem.head _), ih (fun p hp => h p (List.Mem.tail _ hp))]

theorem ev_scale (l : List (Nat × Int)) (q : Int) (x : Nat → Int) : ev l (fun r => q * x r) = q * ev l x := by
  induction l with
  | nil => exact (Int.mul_zero q).symm
  | cons p l ih => simp only [ev]; rw [ih, Int.mul_add, Int.mul_left_comm]

theorem path_unit (N t : Nat) (ht : t ≤ N) (j : Nat) (hj : j < 2*N+4+(N+2)+1) :
    ev (rel N j) (fun r => relu (wt N r + t * dir N r)) = ev (rel N j) (fun r => relu (wt N r)) ∧
    ev (rel N j) (fun r => relu (-(wt N r + t * dir N r))) = ev (rel N j) (fun r => relu (-wt N r)) := by
  rcases rel_cases N j hj with h | ⟨s, hs, e⟩ | e
  · rcases rel_slot N j h with ⟨i, h, _, e⟩
    rw [e]
    clear e hj
    generalize i = j at h
    simp only [ev, wt_lo N j h, wt_hi, wt_lo N 2 (by omega), dir_lo N j h, dir_hi, dir_lo N 2 (by omega)]
    have a := relu_split (2 - (j:Int) + t*2)
    have b := relu_split (2 - (j:Int))
    have c := relu_split (2 - ((2:Nat):Int) + t*2)
    have d := relu_split (2 - ((2:Nat):Int))
    rw [show (j:Int) - 2 + t * -2 = -(2 - (j:Int) + t*2) by omega,
      show ((2:Nat):Int) - 2 + t * -2 = -(2 - ((2:Nat):Int) + t*2) by omega,
      show (j:Int) - 2 = -(2 - (j:Int)) by omega,
      show ((2:Nat):Int) - 2 = -(2 - ((2:Nat):Int)) by omega]
    simp only [Int.neg_neg]
    constructor <;> omega
  · subst e
    rw [rel_mid N s hs]
    simp only [ev, wt_lo N (2*s) (by omega), wt_lo N (2*s+1) (by omega), wt_lo N (2*s+2) (by omega),
      dir_lo N (2*s) (by omega), dir_lo N (2*s+1) (by omega), dir_lo N (2*s+2) (by omega)]
    have a := relu_split (2 - ((2*s:Nat):Int) + t*2)
    have b := relu_split (2 - ((2*s+1:Nat):Int) + t*2)
    have c := relu_split (2 - ((2*s+2:Nat):Int) + t*2)
    have a' := relu_split (2 - ((2*s:Nat):Int))
    have b' := relu_split (2 - ((2*s+1:Nat):Int))
    have c' := relu_split (2 - ((2*s+2:Nat):Int))
    constructor <;> omega
  · subst e
    rw [rel_end N]
    simp only [ev, wt_lo N 1 (by omega), wt_hi, dir_lo N 1 (by omega), dir_hi]
    have a := relu_split (2 - ((1:Nat):Int) + t*2)
    have b := relu_split (((2*N+3:Nat):Int) - 2 + t * -2)
    have c := relu_split (2 - ((1:Nat):Int))
    have d := relu_split (((2*N+3:Nat):Int) - 2)
    constructor <;> omega

theorem path_safe (N t : Nat) (ht : t ≤ N) (q : Int) (hq : 0 < q) (v : Nat → Int)
    (hv : ∀ r, r < 2*(2*N+5) → v r = q * wt N r + t * (q * dir N r)) : Eqs N q v := by
  intro j hj
  have u := path_unit N t ht j hj
  have f : ∀ r, r < 2*(2*N+5) → v r = q * (wt N r + t * dir N r) := by
    intro r hr; rw [hv r hr, Int.mul_add, Int.mul_left_comm]
  constructor
  · rw [ev_congr _ _ (fun r => q * relu (wt N r + t * dir N r))
        (fun p hp => by rw [f _ (rel_lt N j hj p hp), relu_scale q _ hq]),
      ev_congr _ (fun r => relu (q * wt N r)) (fun r => q * relu (wt N r)) (fun p _ => relu_scale q _ hq),
      ev_scale, ev_scale, u.1]
  · rw [ev_congr _ _ (fun r => q * relu (-(wt N r + t * dir N r)))
        (fun p hp => by rw [f _ (rel_lt N j hj p hp), ← Int.mul_neg, relu_scale q _ hq]),
      ev_congr _ (fun r => relu (-(q * wt N r))) (fun r => q * relu (-wt N r))
        (fun p _ => by rw [← Int.mul_neg, relu_scale q _ hq]),
      ev_scale, ev_scale, u.2]

/-! ### The index -/

/-- An edit is safe exactly when it is `t` copies of the plasmid for some `t ≤ N`. -/
theorem safeEdit_iff_copies (N : Nat) (q : Int) (hq : 0 < q) (E : Edit) :
    SafeEdit (host N q) pair E ↔
      ∃ t : Nat, t ≤ N ∧ ∀ r, r < 2*(2*N+5) → E r 0 = t * (q * dir N r) := by
  rw [safeEdit_iff]
  constructor
  · intro h
    rcases rigid N q hq _ h with ⟨t, ht, g⟩
    refine ⟨t, ht, ?_⟩
    intro r hr
    have m1 : (t:Int) * (q*2) = q*(2*(t:Int)) := by rw [Int.mul_left_comm, Int.mul_comm (t:Int) 2]
    have m2 : (t:Int) * (q*(-2)) = -(q*(2*(t:Int))) := by rw [Int.mul_neg, Int.mul_neg, m1]
    by_cases c : r < 2*N+5
    · have := (g r c).1
      unfold nw at this
      rw [wt_lo N r c, Int.mul_sub, Int.mul_comm q 2] at this
      rw [dir_lo N r c, m1]; omega
    · have ⟨j, hj⟩ : ∃ j, r = 2*N+5+j := ⟨r-(2*N+5), by omega⟩
      subst hj
      have := (g j (by omega)).2
      unfold nw at this
      rw [wt_hi, Int.mul_sub, Int.mul_comm q 2] at this
      rw [dir_hi, m2]; omega
  · intro ⟨t, ht, g⟩
    exact path_safe N t ht q hq _ (fun r hr => by unfold nw; rw [g r hr])

/-- `l` copies of the plasmid are safe exactly when `l ≤ N`. -/
theorem copies_safe_iff (N : Nat) (q : Int) (hq : 0 < q) (l : Nat) :
    Safe (host N q) pair (List.replicate l (plasmid N q)) ↔ l ≤ N := by
  refine Iff.trans (safeEdit_iff_copies N q hq (total (List.replicate l (plasmid N q)))) ?_
  constructor
  · intro ⟨t, ht, g⟩
    have := g 0 (by omega)
    rw [total_replicate] at this
    unfold plasmid at this
    rw [dir_lo N 0 (by omega)] at this
    have := Int.eq_of_mul_eq_mul_right (show q*2 ≠ 0 by omega) this
    omega
  · intro h
    exact ⟨l, h, fun r _ => total_replicate _ l r 0⟩

theorem suffices_all (N : Nat) (q : Int) (hq : 0 < q) : Suffices (host N q) pair (N+1) := by
  refine suffices_of_tag (host N q) pair N (q*2) (by omega) (fun E => E 0 0) rfl (fun _ _ => rfl)
    (fun E h => ?_) (fun E h z a _ r hr => ?_)
  · rcases (safeEdit_iff_copies N q hq E).mp h with ⟨t, ht, g⟩
    exact ⟨t, ht, by rw [g 0 (by omega), dir_lo N 0 (by omega), Int.mul_comm]⟩
  · rcases (safeEdit_iff_copies N q hq E).mp h with ⟨t, _, g⟩
    have g0 : E 0 0 = t * (q * 2) := by rw [g 0 (by omega), dir_lo N 0 (by omega)]
    have t0 : (t:Int) = 0 := by
      rcases Int.mul_eq_zero.mp (g0.symm.trans z) with h | h
      · exact h
      · omega
    show 0 + E r 0 * a 0 = 0
    rw [g r hr, t0, Int.zero_mul, Int.zero_mul]; rfl

/-- **Theorem 3.** The host with `N = h - 1` has splice index exactly `h`, at every weight scale. -/
theorem spectrum (N : Nat) (q : Int) (hq : 0 < q) : HasIndex (host N q) pair (N+1) :=
  ⟨Nat.succ_le_succ (Nat.zero_le _), suffices_all N q hq, fun k _ hk =>
    not_suffices_of_copies (host N q) pair (plasmid N q) N
      (fun t ht => (copies_safe_iff N q hq t).mpr ht)
      (fun h => absurd ((copies_safe_iff N q hq (N+1)).mp h) (Nat.not_succ_le_self N)) k hk⟩

theorem host_scale (N : Nat) (p q : Int) : (host N q).scale p = host N (p * q) := by
  unfold host Host.scale
  congr 1
  funext r _
  exact (Int.mul_assoc p q _).symm

/-- Theorem 3 against all rational edits. -/
theorem spectrum_rational (N : Nat) (q : Int) (hq : 0 < q) : HasIndexQ (host N q) pair (N+1) := by
  refine ⟨Nat.succ_le_succ (Nat.zero_le _), fun p hp => ?_, fun k h1 hk suff => ?_⟩
  · rw [host_scale]; exact suffices_all N (p*q) (Int.mul_pos hp hq)
  · have := suff 1 (by omega)
    rw [host_scale] at this
    exact (spectrum N (1*q) (by omega)).2.2 k h1 hk this

/-! ### The readout is not degenerate -/

/-- Every hidden row is connected to some output. -/
theorem no_zero_column (N : Nat) (q : Int) : NoZeroColumns (host N q) := by
  intro r hr
  have hr : r < 2*(2*N+5) := hr
  show ∃ j, j < 2*N+4+(N+2)+1 ∧ coef (rel N j) r ≠ 0
  by_cases c : r = 2
  · subst c
    refine ⟨2*N+4+1, by omega, ?_⟩
    rw [rel_mid N 1 (by omega)]
    simp only [coef]; decide
  · by_cases l : r < 2*N+5
    · have h := rel_row N r l c
      refine ⟨slot r, by omega, ?_⟩
      rw [h.2]
      simp only [coef]
      rw [ite_eq_left True.intro, ite_eq_right (by omega), ite_eq_right c, ite_eq_right (by omega)]
      decide
    · by_cases c' : r = 2*N+5+2
      · subst c'
        have h := rel_row N 3 (by omega) (by decide)
        refine ⟨slot 3, by omega, ?_⟩
        rw [h.2]
        simp only [coef]
        rw [ite_eq_right (by omega), ite_eq_right (by omega), ite_eq_right (by omega),
          ite_eq_left True.intro]
        decide
      · have h := rel_row N (r-(2*N+5)) (by omega) (by omega)
        refine ⟨slot (r-(2*N+5)), by omega, ?_⟩
        rw [h.2]
        simp only [coef]
        rw [ite_eq_right (by omega), ite_eq_left (by omega), ite_eq_right (by omega),
          ite_eq_right (by omega)]
        decide

/-- Every output reads some hidden row. -/
theorem no_zero_row (N : Nat) (q : Int) : NoZeroRows (host N q) := by
  intro j hj
  show ∃ r, r < 2*(2*N+5) ∧ coef (rel N j) r ≠ 0
  rcases rel_cases N j hj with h | ⟨s, hs, e⟩ | e
  · rcases rel_slot N j h with ⟨i, hi, i2, e⟩
    refine ⟨i, by omega, ?_⟩
    rw [e]
    simp only [coef]
    rw [ite_eq_left True.intro, ite_eq_right (by omega), ite_eq_right i2, ite_eq_right (by omega)]
    decide
  · subst e
    refine ⟨2*s, by omega, ?_⟩
    rw [rel_mid N s hs]
    simp only [coef]
    rw [ite_eq_left True.intro, ite_eq_right (by omega), ite_eq_right (by omega)]
    decide
  · subst e
    refine ⟨1, by omega, ?_⟩
    rw [rel_end]
    simp only [coef]
    rw [ite_eq_left True.intro, ite_eq_right (by omega)]
    decide

end SpliceIndex

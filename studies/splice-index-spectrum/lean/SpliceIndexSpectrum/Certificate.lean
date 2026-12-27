import SpliceIndexSpectrum.CorridorLaw
/-!
A small checker for finite index certificates, with its soundness proof.

The unknowns of a certificate are the activations `relu (pre r a)` of a safe edit on the first `k`
rows, followed by the scale `q`. The readout equations give the other rows. The tree splits on
whether an activation is zero or positive. Each leaf adds up nonnegative combinations of valid
inequalities and reads off either a contradiction or the exact values.
-/
namespace SpliceIndex

/-! ### Integer lists as linear forms -/

/-- `∑ c_t x (i+t)` -/
def evl : List Int → Nat → (Nat → Int) → Int
  | [], _, _ => 0
  | c :: f, i, x => c * x i + evl f (i+1) x

def ladd : List Int → List Int → List Int
  | [], g => g
  | f, [] => f
  | a :: f, b :: g => (a + b) :: ladd f g

def lmul (c : Int) : List Int → List Int
  | [] => []
  | a :: f => (c * a) :: lmul c f

def lunit : Nat → List Int
  | 0 => [1]
  | i+1 => 0 :: lunit i

def lsum : Nat → (Nat → List Int) → List Int
  | 0, _ => []
  | n+1, f => ladd (lsum n f) (f n)

def lat : List Int → Nat → Int
  | [], _ => 0
  | a :: _, 0 => a
  | _ :: f, i+1 => lat f i

def mat : List (List Int) → Nat → Nat → Int
  | [], _, _ => 0
  | f :: _, 0, i => lat f i
  | _ :: M, r+1, i => mat M r i

def allLt : Nat → (Nat → Bool) → Bool
  | 0, _ => true
  | n+1, p => allLt n p && p n

def anyLt : Nat → (Nat → Bool) → Bool
  | 0, _ => false
  | n+1, p => anyLt n p || p n

def allNonpos : List Int → Bool
  | [] => true
  | a :: f => decide (a ≤ 0) && allNonpos f

theorem and_left {a b : Bool} (h : (a && b) = true) : a = true := by
  cases a
  · exact h
  · rfl

theorem and_right {a b : Bool} (h : (a && b) = true) : b = true := by
  cases a
  · exact Bool.noConfusion h
  · exact h

theorem allLt_spec {n : Nat} {p : Nat → Bool} (h : allLt n p = true) : ∀ i, i < n → p i = true := by
  induction n with
  | zero => intro i hi; exact absurd hi (Nat.not_lt_zero i)
  | succ n ih =>
    intro i hi
    rcases Nat.lt_succ_iff_lt_or_eq.mp hi with a | a
    · exact ih (and_left h) i a
    · subst a; exact and_right h

theorem or_cases {a b : Bool} (h : (a || b) = true) : a = true ∨ b = true := by
  cases a
  · exact Or.inr h
  · exact Or.inl rfl

theorem anyLt_spec {n : Nat} {p : Nat → Bool} (h : anyLt n p = true) : ∃ i, i < n ∧ p i = true := by
  induction n with
  | zero => cases h
  | succ n ih =>
    rcases or_cases h with a | a
    · rcases ih a with ⟨i, hi, e⟩; exact ⟨i, Nat.lt_succ_of_lt hi, e⟩
    · exact ⟨n, Nat.lt_succ_self n, a⟩

theorem evl_add (f g : List Int) (i : Nat) (x : Nat → Int) :
    evl (ladd f g) i x = evl f i x + evl g i x := by
  induction f generalizing g i with
  | nil => exact (Int.zero_add _).symm
  | cons a f ih =>
    cases g with
    | nil => exact (Int.add_zero _).symm
    | cons b g => simp only [ladd, evl, ih, Int.add_mul]; omega

theorem evl_mul (c : Int) (f : List Int) (i : Nat) (x : Nat → Int) :
    evl (lmul c f) i x = c * evl f i x := by
  induction f generalizing i with
  | nil => exact (Int.mul_zero c).symm
  | cons a f ih => simp only [lmul, evl, ih, Int.mul_add, Int.mul_assoc]

theorem evl_unit (j i : Nat) (x : Nat → Int) : evl (lunit j) i x = x (i + j) := by
  induction j generalizing i with
  | zero => simp only [lunit, evl, Int.one_mul, Int.add_zero, Nat.add_zero]
  | succ j ih =>
    simp only [lunit, evl, ih, Int.zero_mul, Int.zero_add]
    rw [Nat.add_right_comm, Nat.add_assoc]

theorem evl_sum (n : Nat) (f : Nat → List Int) (i : Nat) (x : Nat → Int) :
    evl (lsum n f) i x = sumTo n (fun s => evl (f s) i x) := by
  induction n with
  | zero => rfl
  | succ n ih => simp only [lsum, sumTo, evl_add, ih]

theorem evl_congr_mul (f : List Int) (c : Int) (i : Nat) (x y : Nat → Int) (n : Nat)
    (hn : i + f.length ≤ n) (h : ∀ a, a < n → y a = c * x a) : evl f i y = c * evl f i x := by
  induction f generalizing i with
  | nil => exact (Int.mul_zero c).symm
  | cons a f ih =>
    rw [List.length_cons] at hn
    simp only [evl]
    rw [ih (i+1) (by omega), h i (by omega), Int.mul_add, Int.mul_left_comm]

theorem evl_swap (f : List Int) (i d : Nat) (g : Nat → Int) (A : Nat → Nat → Int) :
    evl f i (fun a => sumTo d (fun s => g s * A a s)) =
      sumTo d (fun s => g s * evl f i (fun a => A a s)) := by
  induction f generalizing i with
  | nil => exact (sumTo_zero _ _ (fun _ _ => Int.mul_zero _)).symm
  | cons c f ih =>
    simp only [evl, ih, ← sumTo_mul, ← sumTo_add]
    exact sumTo_congr _ _ _ (fun s _ => by rw [Int.mul_add, Int.mul_left_comm])

theorem evl_nonpos (f : List Int) (i : Nat) (x : Nat → Int) (hx : ∀ a, 0 ≤ x a)
    (h : allNonpos f = true) : evl f i x ≤ 0 := by
  induction f generalizing i with
  | nil => exact Int.le_refl 0
  | cons c f ih =>
    have h1 : c ≤ 0 := of_decide_eq_true (and_left h)
    have := ih (i+1) (and_right h)
    have := Int.mul_nonpos_of_nonpos_of_nonneg h1 (hx i)
    simp only [evl]; omega

theorem evl_neg (f : List Int) (i m : Nat) (x : Nat → Int) (hx : ∀ a, 0 ≤ x a)
    (h : allNonpos f = true) (hm : lat f m < 0) (hp : 0 < x (i + m)) : evl f i x < 0 := by
  induction f generalizing i m with
  | nil => exact absurd hm (Int.lt_irrefl 0)
  | cons c f ih =>
    have h1 : c ≤ 0 := of_decide_eq_true (and_left h)
    simp only [evl]
    cases m with
    | zero =>
      have hm : c < 0 := hm
      have := evl_nonpos f (i+1) x hx (and_right h)
      have := Int.mul_neg_of_neg_of_pos hm hp
      simp only [Nat.add_zero] at this; omega
    | succ m =>
      have := ih (i+1) m (and_right h) hm (by rw [Nat.add_right_comm]; exact hp)
      have := Int.mul_nonpos_of_nonpos_of_nonneg h1 (hx i)
      omega

/-! ### Valid inequalities between the activations of one row -/

/-- Every negative weight sits at an anchor marked by `z`. -/
def negIn (z : Nat → Bool) : List Int → Nat → Bool
  | [], _ => true
  | c :: w, i => (decide (0 ≤ c) || z i) && negIn z w (i+1)

/-- At most one weight is negative. -/
def oneNeg : List Int → Bool
  | [] => true
  | c :: w => if 0 ≤ c then oneNeg w else negIn (fun _ => false) w 0

theorem negIn_false (w : List Int) (i j : Nat) :
    negIn (fun _ => false) w i = negIn (fun _ => false) w j := by
  induction w generalizing i j with
  | nil => rfl
  | cons c w ih => simp only [negIn]; rw [ih (i+1) (j+1)]

/-- Weights that are negative only where the activation is zero. -/
theorem evl_zeros (z : Nat → Bool) (w : List Int) (i : Nat) (x : Nat → Int) (hx : ∀ a, 0 ≤ x a)
    (hz : ∀ a, z a = true → x a = 0) (h : negIn z w i = true) : 0 ≤ evl w i x := by
  induction w generalizing i with
  | nil => exact Int.le_refl 0
  | cons c w ih =>
    have := ih (i+1) (and_right h)
    simp only [evl]
    rcases or_cases (and_left h) with a | a
    · have := Int.mul_nonneg (of_decide_eq_true a) (hx i); omega
    · rw [hz i a, Int.mul_zero]; omega

/-- Weights that are negative only where the activation is positive. -/
theorem evl_positives (p : Nat → Bool) (w : List Int) (i : Nat) (u : Nat → Int)
    (hp : ∀ a, p a = true → 0 < relu (u a)) (h : negIn p w i = true) :
    evl w i u ≤ evl w i (fun a => relu (u a)) := by
  induction w generalizing i with
  | nil => exact Int.le_refl 0
  | cons c w ih =>
    have := ih (i+1) (and_right h)
    simp only [evl]
    rcases or_cases (and_left h) with a | a
    · have : u i ≤ relu (u i) := by rcases relu_cases (u i) with b | b <;> omega
      have := Int.mul_le_mul_of_nonneg_left this (of_decide_eq_true a); omega
    · have := hp i a
      have : relu (u i) = u i := by rcases relu_cases (u i) with b | b <;> omega
      rw [this]; omega

theorem evl_oneNeg (w : List Int) (i : Nat) (u : Nat → Int) (h : oneNeg w = true) :
    0 ≤ evl w i (fun a => relu (u a)) ∨ evl w i u ≤ evl w i (fun a => relu (u a)) := by
  induction w generalizing i with
  | nil => exact Or.inl (Int.le_refl 0)
  | cons c w ih =>
    simp only [oneNeg] at h
    simp only [evl]
    have big : u i ≤ relu (u i) := by rcases relu_cases (u i) with b | b <;> omega
    by_cases hc : 0 ≤ c
    · rw [ite_eq_left hc] at h
      have a1 := Int.mul_nonneg hc (relu_nonneg (u i))
      have a2 := Int.mul_le_mul_of_nonneg_left big hc
      rcases ih (i+1) h with a | a
      · left; omega
      · right; omega
    · rw [ite_eq_right hc, negIn_false w 0 (i+1)] at h
      rcases relu_cases (u i) with ⟨_, b⟩ | ⟨_, b⟩
      · right
        have := evl_positives (fun _ => false) w (i+1) u (fun _ e => Bool.noConfusion e) h
        rw [b]; omega
      · left
        have := evl_zeros (fun _ => false) w (i+1) (fun a => relu (u a)) (fun a => relu_nonneg _)
          (fun _ e => Bool.noConfusion e) h
        rw [b, Int.mul_zero]; omega

/-! ### Certificates -/

/-- `(c, r, w)` stands for `c` times the inequality `0 ≤ ∑ weights w at row r`. -/
abbrev Fact := Nat × Nat × Nat

inductive Tree where
  | dead (fs : List Fact)
  | solved (t : Nat) (cs : List (Nat × List Fact))
  | clash (r w : Nat)
  | split (r a : Nat) (zero positive : Tree)

structure Cert where
  /-- inputs, anchors, hidden rows, free rows, outputs, longest safe path -/
  d : Nat
  s : Nat
  n : Nat
  k : Nat
  m : Nat
  N : Nat
  A : List (List Int)
  W : List (List Int)
  D : List (List Int)
  C : List (List Int)
  /-- weight vectors on the anchors -/
  ws : List (List Int)
  /-- free row and anchor that carry the counting tag -/
  r0 : Nat
  a0 : Nat

namespace Cert

def host (c : Cert) : Host := { d := c.d, n := c.n, m := c.m, W := mat c.W, C := mat c.C }
def edit (c : Cert) : Edit := mat c.D
def anchor (c : Cert) (a : Nat) : Anchor := mat c.A a
def anchors (c : Cert) : List Anchor := (List.range c.s).map c.anchor

/-- Activation of row `r` at anchor `a` after `t` copies. -/
def act (c : Cert) (t r a : Nat) : Int :=
  relu (sumTo c.d (fun i => (mat c.W r i + t * mat c.D r i) * mat c.A a i))

def nth : List (List Int) → Nat → List Int
  | [], _ => []
  | w :: _, 0 => w
  | _ :: L, i+1 => nth L i

def weight (c : Cert) (w : Nat) : List Int := nth c.ws w

/-- Positive factor carried by row `r`: its pivot in the readout. -/
def factor (c : Cert) (r : Nat) : Int := if r < c.k then 1 else mat c.C (r - c.k) r

/-- `factor r` times the activation of row `r` at anchor `a`, as a form in the unknowns. -/
def form (c : Cert) (r a : Nat) : List Int :=
  if r < c.k then lunit (r * c.s + a) else
    ladd (lsum c.k (fun f => lmul (-(mat c.C (r - c.k) f)) (lunit (f * c.s + a))))
      (lmul (sumTo c.n (fun f => mat c.C (r - c.k) f * c.act 0 f a)) (lunit (c.k * c.s)))

def wform (c : Cert) (r : Nat) : List Int → Nat → List Int
  | [], _ => []
  | x :: w, a => ladd (lmul x (c.form r a)) (wform c r w (a+1))

def isRelation (c : Cert) (w : List Int) : Bool :=
  decide (w.length ≤ c.s) && allLt c.d (fun i => decide (evl w 0 (fun a => mat c.A a i) = 0))

def valid (c : Cert) (z p : Nat → Nat → Bool) (r : Nat) (w : List Int) : Bool :=
  decide (w.length ≤ c.s) &&
    (negIn (z r) w 0 || (c.isRelation w && (oneNeg w || negIn (p r) w 0)))

def addFacts (c : Cert) (z p : Nat → Nat → Bool) : List Fact → Option (List Int)
  | [] => some []
  | (x, r, w) :: fs =>
    match decide (r < c.n) && c.valid z p r (c.weight w), addFacts c z p fs with
    | true, some T => some (ladd (lmul x (c.wform r (c.weight w) 0)) T)
    | _, _ => none

/-- `sign * (unknown i - v q)` is nonnegative. -/
def bound (c : Cert) (z p : Nat → Nat → Bool) (cert : Nat × List Fact) (i : Nat) (sign v : Int) :
    Bool :=
  match c.addFacts z p cert.2 with
  | none => false
  | some T => decide (0 < cert.1) && allNonpos (ladd T (lmul (-(cert.1 * sign))
      (ladd (lunit i) (lmul (-v) (lunit (c.k * c.s))))))

def nthCert : List (Nat × List Fact) → Nat → Nat × List Fact
  | [], _ => (0, [])
  | w :: _, 0 => w
  | _ :: L, i+1 => nthCert L i

def pin (c : Cert) (z p : Nat → Nat → Bool) (t r a : Nat) (lo hi : Nat × List Fact) : Bool :=
  c.bound z p lo (r * c.s + a) 1 (c.act t r a) && c.bound z p hi (r * c.s + a) (-1) (c.act t r a)

def mark (z : Nat → Nat → Bool) (r a : Nat) : Nat → Nat → Bool :=
  fun r' a' => (Nat.beq r' r && Nat.beq a' a) || z r' a'

def checkTree (c : Cert) : Tree → (Nat → Nat → Bool) → (Nat → Nat → Bool) → Bool
  | .dead fs, z, p =>
    match c.addFacts z p fs with
    | none => false
    | some T => allNonpos T && decide (lat T (c.k * c.s) < 0)
  | .clash r w, _, p =>
    c.isRelation (c.weight w) && negIn (p r) (c.weight w) 0 && allNonpos (c.weight w) &&
      (!negIn (fun _ => false) (c.weight w) 0)
  | .solved 0 cs, z, p =>
    allLt c.k (fun r => allLt c.s (fun a =>
      c.pin z p 0 r a (nthCert cs (2 * (r * c.s + a))) (nthCert cs (2 * (r * c.s + a) + 1))))
  | .solved (t+1) cs, z, p =>
    decide (t+1 ≤ c.N) && c.pin z p (t+1) c.r0 c.a0 (nthCert cs 0) (nthCert cs 1)
  | .split r a zero positive, z, p =>
    decide (r < c.n) && decide (a < c.s) &&
      checkTree c zero (mark z r a) p && checkTree c positive z (mark p r a)

/-- The readout has positive pivots on the rows after the free ones. -/
def checkShape (c : Cert) : Bool :=
  decide (c.n = c.k + c.m) && decide (c.r0 < c.k) && decide (c.a0 < c.s) &&
  allLt c.m (fun j => decide (0 < mat c.C j (c.k + j)) &&
    allLt c.m (fun i => Nat.beq i j || decide (mat c.C j (c.k + i) = 0)))

/-- The tag grows by the same positive amount with each copy. -/
def step (c : Cert) : Int := sumTo c.d (fun i => mat c.D c.r0 i * mat c.A c.a0 i)

def checkTag (c : Cert) : Bool :=
  decide (0 < c.step) && allLt (c.N + 1) (fun t => decide (c.act t c.r0 c.a0 =
    sumTo c.d (fun i => mat c.W c.r0 i * mat c.A c.a0 i) + t * c.step) &&
    decide (0 < c.act t c.r0 c.a0))

/-- In each row the anchors with positive base activation determine the row on all anchors. -/
def spans (c : Cert) (r b : Nat) : List (List Int) → Bool
  | [] => false
  | w :: L => (c.isRelation w && decide (lat w b ≠ 0) &&
      allLt c.s (fun a => Nat.beq a b || decide (lat w a = 0) || decide (0 < c.act 0 r a))) ||
      spans c r b L

def checkSpan (c : Cert) : Bool :=
  allLt c.n (fun r => allLt c.s (fun b => decide (0 < c.act 0 r b) || c.spans r b c.ws))

def drift (c : Cert) (t j a : Nat) : Int :=
  sumTo c.n (fun r => mat c.C j r * (c.act t r a - c.act 0 r a))

def checkPath (c : Cert) : Bool :=
  allLt (c.N + 1) (fun t => allLt c.m (fun j => allLt c.s (fun a => decide (c.drift t j a = 0)))) &&
  !(allLt c.m (fun j => allLt c.s (fun a => decide (c.drift (c.N + 1) j a = 0))))

def check (c : Cert) (T : Tree) : Bool :=
  c.checkShape && c.checkTag && c.checkSpan && c.checkPath &&
    c.checkTree T (fun _ _ => false) (fun _ _ => false)

end Cert
end SpliceIndex

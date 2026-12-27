import Init
/-!
Definitions. One hidden ReLU layer with a frozen readout, additive edits of the hidden weights,
exact safety on a finite list of anchors, and the splice index.

All numbers are integers. A rational edit with common denominator `q` of the host `H` is an integer
edit of `H.scale q`, so `SufficesQ`, `HasIndexQ` and `InfiniteIndexQ` quantify over every rational
edit. A layer with bias is the case where the last coordinate of every anchor is `1`.
-/
namespace SpliceIndex

def relu (x : Int) : Int := if 0 ≤ x then x else 0

/-- `∑ r < n, f r` -/
def sumTo : Nat → (Nat → Int) → Int
  | 0, _ => 0
  | n+1, f => sumTo n f + f n

/-- `d` inputs, `n` hidden rows, `m` outputs, hidden weights `W`, frozen readout `C`. -/
structure Host where
  d : Nat
  n : Nat
  m : Nat
  W : Nat → Nat → Int
  C : Nat → Nat → Int

abbrev Anchor := Nat → Int
abbrev Edit := Nat → Nat → Int

def noEdit : Edit := fun _ _ => 0

/-- Preactivation of row `r` at anchor `a` after the edit `E`. -/
def pre (H : Host) (E : Edit) (a : Anchor) (r : Nat) : Int :=
  sumTo H.d (fun i => (H.W r i + E r i) * a i)

/-- Output `j` at anchor `a` after the edit `E`. -/
def out (H : Host) (E : Edit) (a : Anchor) (j : Nat) : Int :=
  sumTo H.n (fun r => H.C j r * relu (pre H E a r))

def total : List Edit → Edit
  | [] => noEdit
  | e :: F => fun r i => e r i + total F r i

/-- Splicing the whole family changes no output at any anchor. -/
def Safe (H : Host) (A : List Anchor) (F : List Edit) : Prop :=
  ∀ a ∈ A, ∀ j, j < H.m → out H (total F) a j = out H noEdit a j

/-- Safety of all subfamilies with at most `k` members implies safety of all subfamilies. -/
def Suffices (H : Host) (A : List Anchor) (k : Nat) : Prop :=
  ∀ F : List Edit, (∀ S : List Edit, S.Sublist F → S.length ≤ k → Safe H A S) →
    ∀ S : List Edit, S.Sublist F → Safe H A S

/-- The splice index against integer edits is exactly `h`. -/
def HasIndex (H : Host) (A : List Anchor) (h : Nat) : Prop :=
  1 ≤ h ∧ Suffices H A h ∧ ∀ k, 1 ≤ k → k < h → ¬ Suffices H A k

/-- Multiply the hidden weights by `q`. -/
def Host.scale (H : Host) (q : Int) : Host :=
  { d := H.d, n := H.n, m := H.m, W := fun r i => q * H.W r i, C := H.C }

/-- `Suffices` against all rational edits. -/
def SufficesQ (H : Host) (A : List Anchor) (k : Nat) : Prop :=
  ∀ q : Int, 0 < q → Suffices (H.scale q) A k

/-- The splice index against rational edits is exactly `h`. -/
def HasIndexQ (H : Host) (A : List Anchor) (h : Nat) : Prop :=
  1 ≤ h ∧ SufficesQ H A h ∧ ∀ k, 1 ≤ k → k < h → ¬ SufficesQ H A k

/-- No finite checking size works. -/
def InfiniteIndexQ (H : Host) (A : List Anchor) : Prop :=
  ∀ k, 1 ≤ k → ¬ SufficesQ H A k

def NoZeroColumns (H : Host) : Prop := ∀ r, r < H.n → ∃ j, j < H.m ∧ H.C j r ≠ 0

def NoZeroRows (H : Host) : Prop := ∀ j, j < H.m → ∃ r, r < H.n ∧ H.C j r ≠ 0

/-- Does the edit change row `r` at all? -/
def rowTouched (H : Host) (E : Edit) (r : Nat) : Bool := decide (∃ i, i < H.d ∧ E r i ≠ 0)

/-- Number of members of `F` that change row `r`. -/
def rowOverlap (H : Host) (F : List Edit) (r : Nat) : Nat :=
  (F.filter (fun E => rowTouched H E r)).length

/-- `Suffices`, restricted to families in which every row is changed by at most `b` members. -/
def RestrictedSuffices (H : Host) (A : List Anchor) (b k : Nat) : Prop :=
  ∀ F : List Edit, (∀ r, r < H.n → rowOverlap H F r ≤ b) →
    (∀ S : List Edit, S.Sublist F → S.length ≤ k → Safe H A S) →
    ∀ S : List Edit, S.Sublist F → Safe H A S

def HasRestrictedIndex (H : Host) (A : List Anchor) (b h : Nat) : Prop :=
  1 ≤ h ∧ RestrictedSuffices H A b h ∧ ∀ k, 1 ≤ k → k < h → ¬ RestrictedSuffices H A b k

/-! ### Vocabulary of the single-anchor theorem -/

def dot (d : Nat) (u v : Nat → Int) : Int := sumTo d (fun i => u i * v i)

/-- Base preactivations. -/
def base (H : Host) (a : Anchor) (r : Nat) : Int := pre H noEdit a r

def NonzeroAnchor (d : Nat) (a : Anchor) : Prop := ∃ i, i < d ∧ a i ≠ 0

/-- `y` lies in the kernel of the readout. -/
def Ker (H : Host) (y : Nat → Int) : Prop :=
  ∀ j, j < H.m → sumTo H.n (fun r => H.C j r * y r) = 0

/-- The feasible kernel cone `R`: kernel vectors that are nonnegative where `z` is zero. -/
def Feasible (H : Host) (z y : Nat → Int) : Prop :=
  Ker H y ∧ ∀ r, r < H.n → z r = 0 → 0 ≤ y r

/-- Integer combination of a list of anchors. -/
def comb : List Anchor → (Nat → Int) → Anchor
  | [], _ => fun _ => 0
  | a :: A, c => fun i => c 0 * a i + comb A (fun k => c (k+1)) i

/-- No nontrivial integer relation. For augmented anchors `(x, 1)` this is affine independence. -/
def Independent (d : Nat) (A : List Anchor) : Prop :=
  ∀ c : Nat → Int, (∀ i, i < d → comb A c i = 0) → ∀ k, k < A.length → c k = 0

end SpliceIndex

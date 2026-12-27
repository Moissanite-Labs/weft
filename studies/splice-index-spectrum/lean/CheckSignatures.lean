import Lean
import SpliceIndexSpectrum
/-!
Audit of the library, in one command at the end of the file.

* `Exp_*` restates every library definition that a headline theorem depends on, and `Sig_*` restates
  every headline theorem. The comparison is structural (`eqExprStrict`), not up to unfolding.
* A search through the types of the headline theorems and the bodies of the restated definitions
  fails on any library definition that is not restated here.
* Every inductive type and every instance of the library is restated, the instance with its priority.
* `Lock_*` evaluates the definitions on concrete numbers by `rfl`.
* Every library constant may use only `propext` and `Quot.sound`.
* `publicDeclarations` must equal the public declarations of the library in both directions, and
  `VerifyAxioms.lean` is read from disk and must be exactly the matching list of commands.
* No library constant may be tagged `extern`, and no library module may register a default instance.
* `libraryFingerprint` hashes every type, every definition body, the reducibility hint of every
  definition (`def`, `abbrev` or opaque) and the reducibility attribute of every constant. It detects
  edits. It is not a cryptographic digest.
-/
open Lean
namespace SpliceIndex.Audit

/-! ### Definitions, restated -/

def Exp_relu (x : Int) : Int := if 0 ≤ x then x else 0

def Exp_sumTo : Nat → (Nat → Int) → Int
  | 0, _ => 0
  | n+1, f => Exp_sumTo n f + f n

structure Exp_Host where
  d : Nat
  n : Nat
  m : Nat
  W : Nat → Nat → Int
  C : Nat → Nat → Int

abbrev Exp_Anchor := Nat → Int

abbrev Exp_Edit := Nat → Nat → Int

def Exp_noEdit : Edit := fun _ _ => 0

def Exp_pre (H : Host) (E : Edit) (a : Anchor) (r : Nat) : Int :=
  sumTo H.d (fun i => (H.W r i + E r i) * a i)

def Exp_out (H : Host) (E : Edit) (a : Anchor) (j : Nat) : Int :=
  sumTo H.n (fun r => H.C j r * relu (pre H E a r))

def Exp_total : List Edit → Edit
  | [] => noEdit
  | e :: F => fun r i => e r i + Exp_total F r i

def Exp_Safe (H : Host) (A : List Anchor) (F : List Edit) : Prop :=
  ∀ a ∈ A, ∀ j, j < H.m → out H (total F) a j = out H noEdit a j

def Exp_Suffices (H : Host) (A : List Anchor) (k : Nat) : Prop :=
  ∀ F : List Edit, (∀ S : List Edit, S.Sublist F → S.length ≤ k → Safe H A S) →
    ∀ S : List Edit, S.Sublist F → Safe H A S

def Exp_HasIndex (H : Host) (A : List Anchor) (h : Nat) : Prop :=
  1 ≤ h ∧ Suffices H A h ∧ ∀ k, 1 ≤ k → k < h → ¬ Suffices H A k

def Exp_Host_scale (H : Host) (q : Int) : Host :=
  { d := H.d, n := H.n, m := H.m, W := fun r i => q * H.W r i, C := H.C }

def Exp_SufficesQ (H : Host) (A : List Anchor) (k : Nat) : Prop :=
  ∀ q : Int, 0 < q → Suffices (H.scale q) A k

def Exp_HasIndexQ (H : Host) (A : List Anchor) (h : Nat) : Prop :=
  1 ≤ h ∧ SufficesQ H A h ∧ ∀ k, 1 ≤ k → k < h → ¬ SufficesQ H A k

def Exp_InfiniteIndexQ (H : Host) (A : List Anchor) : Prop :=
  ∀ k, 1 ≤ k → ¬ SufficesQ H A k

def Exp_NoZeroColumns (H : Host) : Prop := ∀ r, r < H.n → ∃ j, j < H.m ∧ H.C j r ≠ 0

def Exp_NoZeroRows (H : Host) : Prop := ∀ j, j < H.m → ∃ r, r < H.n ∧ H.C j r ≠ 0

def Exp_rowTouched (H : Host) (E : Edit) (r : Nat) : Bool := decide (∃ i, i < H.d ∧ E r i ≠ 0)

def Exp_rowOverlap (H : Host) (F : List Edit) (r : Nat) : Nat :=
  (F.filter (fun E => rowTouched H E r)).length

def Exp_RestrictedSuffices (H : Host) (A : List Anchor) (b k : Nat) : Prop :=
  ∀ F : List Edit, (∀ r, r < H.n → rowOverlap H F r ≤ b) →
    (∀ S : List Edit, S.Sublist F → S.length ≤ k → Safe H A S) →
    ∀ S : List Edit, S.Sublist F → Safe H A S

def Exp_HasRestrictedIndex (H : Host) (A : List Anchor) (b h : Nat) : Prop :=
  1 ≤ h ∧ RestrictedSuffices H A b h ∧ ∀ k, 1 ≤ k → k < h → ¬ RestrictedSuffices H A b k

def Exp_dot (d : Nat) (u v : Nat → Int) : Int := sumTo d (fun i => u i * v i)

def Exp_base (H : Host) (a : Anchor) (r : Nat) : Int := pre H noEdit a r

def Exp_NonzeroAnchor (d : Nat) (a : Anchor) : Prop := ∃ i, i < d ∧ a i ≠ 0

def Exp_Ker (H : Host) (y : Nat → Int) : Prop :=
  ∀ j, j < H.m → sumTo H.n (fun r => H.C j r * y r) = 0

def Exp_Feasible (H : Host) (z y : Nat → Int) : Prop :=
  Ker H y ∧ ∀ r, r < H.n → z r = 0 → 0 ≤ y r

def Exp_comb : List Anchor → (Nat → Int) → Anchor
  | [], _ => fun _ => 0
  | a :: A, c => fun i => c 0 * a i + Exp_comb A (fun k => c (k+1)) i

def Exp_Independent (d : Nat) (A : List Anchor) : Prop :=
  ∀ c : Nat → Int, (∀ i, i < d → comb A c i = 0) → ∀ k, k < A.length → c k = 0

def Exp_NoObstruction (H : Host) (a : Anchor) : Prop :=
  (∀ r, r < H.n → 0 ≤ base H a r) ∧
  (∀ y, Feasible H (base H a) y → ∀ r, r < H.n → 0 ≤ y r) ∧
  (∀ y, Ker H y → (∀ r, r < H.n → 0 ≤ y r) → (∀ r, r < H.n → base H a r ≠ 0 → y r = 0) →
    ∀ r, r < H.n → y r = 0)

def Exp_TrivialCone (H : Host) (a : Anchor) : Prop :=
  ∀ y, Feasible H (base H a) y → ∀ r, r < H.n → y r = 0

def Exp_hostOne (d : Nat) (w : Nat → Int) : Host :=
  { d := d, n := 1, m := 1, W := fun _ i => w i, C := fun _ _ => 1 }

def Exp_hostTwo (d : Nat) (w : Nat → Int) : Host :=
  { d := d, n := 2, m := 1, W := fun r i => if r = 0 then w i else 0,
    C := fun _ r => if r = 0 then 1 else -1 }

def Exp_hostInfinite (d : Nat) (w : Nat → Int) : Host :=
  { d := d, n := 2, m := 1, W := fun r i => if r = 0 then w i else 2 * w i,
    C := fun _ r => if r = 0 then 1 else -1 }

def Exp_PositiveSpanning (d : Nat) (w : Nat → Int) (A : List Anchor) : Prop :=
  ∀ a ∈ A, ∀ u : Nat → Int, (∀ b ∈ A, 0 < dot d w b → dot d u b = 0) → dot d u a = 0

def Exp_sample (p u m : Int) : Prop :=
  0 ≤ p ∧ 0 ≤ p - u ∧ (0 < p → 0 < p - u → m = u)

def Exp_gate (x value : Int) : Prop :=
  (0 < x ∧ value = x) ∨ (x ≤ 0 ∧ value = 0)

def Exp_SafeEdit (H : Host) (A : List Anchor) (E : Edit) : Prop :=
  ∀ a ∈ A, ∀ j, j < H.m → out H E a j = out H noEdit a j

def Exp_Invisible (H : Host) (A : List Anchor) (E : Edit) : Prop :=
  ∀ a ∈ A, ∀ r, r < H.n → dot H.d (E r) a = 0

def Exp_coef : List (Nat × Int) → Nat → Int
  | [], _ => 0
  | p :: l, r => (if r = p.1 then p.2 else 0) + Exp_coef l r

def Exp_rel (N j : Nat) : List (Nat × Int) :=
  if j < 2 then [(j,1),(2*N+5+j,-1),(2,-1),(2*N+5+2,1)]
  else if j < 2*N+4 then [(j+1,1),(2*N+5+(j+1),-1),(2,-1),(2*N+5+2,1)]
  else if j < 2*N+4+(N+2) then
    [(2*(j-(2*N+4)),1),(2*(j-(2*N+4))+1,-2),(2*(j-(2*N+4))+2,1)]
  else [(1,1),(2*N+5+(2*N+3),1)]

def Exp_wt (N r : Nat) : Int := if r < 2*N+5 then 2 - (r:Int) else (r:Int) - (2*N+5) - 2

def Exp_dir (N r : Nat) : Int := if r < 2*N+5 then 2 else -2

def Exp_host (N : Nat) (q : Int) : Host where
  d := 1
  n := 2*(2*N+5)
  m := 2*N+4+(N+2)+1
  W := fun r _ => q * wt N r
  C := fun j r => coef (rel N j) r

def Exp_plasmid (N : Nat) (q : Int) : Edit := fun r _ => q * dir N r

def Exp_pair : List Anchor := [fun _ => 1, fun _ => -1]

def Exp_lat : List Int → Nat → Int
  | [], _ => 0
  | a :: _, 0 => a
  | _ :: f, i+1 => Exp_lat f i

def Exp_mat : List (List Int) → Nat → Nat → Int
  | [], _, _ => 0
  | f :: _, 0, i => lat f i
  | _ :: M, r+1, i => Exp_mat M r i

structure Exp_Cert where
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
  ws : List (List Int)
  r0 : Nat
  a0 : Nat

def Exp_Cert_host (c : Cert) : Host := { d := c.d, n := c.n, m := c.m, W := mat c.W, C := mat c.C }

def Exp_Cert_edit (c : Cert) : Edit := mat c.D

def Exp_Cert_anchor (c : Cert) (a : Nat) : Anchor := mat c.A a

def Exp_Cert_anchors (c : Cert) : List Anchor := (List.range c.s).map c.anchor

def Exp_tripleW : List (List Int) := [
  [-7, 10],
  [-15, 16],
  [-7, 12],
  [-1, 2],
  [-11, 14],
  [-3, 4],
  [-2, 14],
  [10, -4],
  [7, -6],
  [11, -10],
  [5, 2],
  [3, 4],
  [8, -2],
  [5, -2],
  [-2, 12],
  [-7, 12],
  [-3, 8],
  [-6, 12],
  [9, -4]]

def Exp_tripleD : List (List Int) := [
  [10, -14],
  [-2, -12],
  [-6, 12],
  [-6, 2],
  [-5, 8],
  [2, 2],
  [-13, 12],
  [5, -16],
  [-4, 2],
  [-11, 14],
  [-2, -12],
  [5, -14],
  [2, 4],
  [-3, 8],
  [-7, 12],
  [-1, -4],
  [4, 2],
  [11, -16],
  [-12, 12]]

def Exp_tripleC : List (List Int) := [
  [-120, 150, -217, 210, 282, 120, 24, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
  [-24, 30, -185, -102, 306, 48, 0, 24, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
  [-168, 210, -515, 222, 774, 192, 0, 0, 72, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
  [-192, 150, -349, 426, 306, 240, 0, 0, 0, 72, 0, 0, 0, 0, 0, 0, 0, 0, 0],
  [-48, 58, -147, 30, 230, 48, 0, 0, 0, 0, 8, 0, 0, 0, 0, 0, 0, 0, 0],
  [-6, 3, -53, -48, 90, 12, 0, 0, 0, 0, 0, 9, 0, 0, 0, 0, 0, 0, 0],
  [96, -138, 263, -150, -414, -192, 0, 0, 0, 0, 0, 0, 72, 0, 0, 0, 0, 0, 0],
  [6, -12, 11, -6, -36, -12, 0, 0, 0, 0, 0, 0, 0, 18, 0, 0, 0, 0, 0],
  [-24, 30, -137, 42, 90, 48, 0, 0, 0, 0, 0, 0, 0, 0, 72, 0, 0, 0, 0],
  [0, 0, -7, -10, 14, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2, 0, 0, 0],
  [120, -150, 313, -210, -450, -240, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 72, 0, 0],
  [8, -22, 45, -34, -66, -16, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 8, 0],
  [-192, 222, -379, 354, 486, 204, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 36]]

def Exp_tripleHost : Host := { d := 2, n := 19, m := 13, W := mat tripleW, C := mat tripleC }

def Exp_triplePlasmid : Edit := mat tripleD

def Exp_point (x : Int) : Anchor
  | 0 => x
  | 1 => 1
  | _ => 0

def Exp_biasedTriple : List Anchor := [point 0, point 1, point 2]

def Exp_tripleDrift (t j : Nat) (x : Int) : Int :=
  out tripleHost (total (List.replicate t triplePlasmid)) (point x) j -
    out tripleHost noEdit (point x) j

def Exp_halfPlaneTwoCert : Cert where
  d := 2
  s := 4
  n := 6
  k := 3
  m := 3
  N := 1
  A := [
    [1, 0],
    [-1, 0],
    [0, 1],
    [1, 1]]
  W := [
    [6, -5],
    [-4, 4],
    [-3, 1],
    [5, -4],
    [-3, 5],
    [1, 1]]
  D := [
    [-1, 0],
    [1, 0],
    [-2, 0],
    [-3, 0],
    [4, 0],
    [-3, 0]]
  C := [
    [-3, -2, -1, 1, 0, 0],
    [1, -3, 0, 0, 1, 0],
    [-2, 2, -1, 0, 0, 2]]
  ws := [
    [1, 1, 0, 0],
    [1, 0, 1, -1],
    [0, 1, -1, 1],
    [0, -1, 1, -1],
    [-1, 0, -1, 1],
    [-1, -1, 0, 0],
    [-1, 0, 0, 0],
    [1, 0, 0, 0],
    [0, 1, 0, 0],
    [0, -1, 0, 0],
    [0, 0, 1, 0],
    [0, 0, -1, 0],
    [0, 0, 0, 1],
    [0, 0, 0, -1]]
  r0 := 2
  a0 := 1

def Exp_halfPlaneThreeCert : Cert where
  d := 2
  s := 4
  n := 22
  k := 5
  m := 17
  N := 2
  A := [
    [1, 0],
    [-1, 0],
    [0, 1],
    [1, 1]]
  W := [
    [1, 0],
    [0, 5],
    [-1, 6],
    [-8, 1],
    [-6, 7],
    [7, -6],
    [-2, 4],
    [1, 9],
    [-2, 1],
    [7, -1],
    [-9, 9],
    [-1, 7],
    [0, 1],
    [0, 7],
    [4, 11],
    [-2, 1],
    [3, -2],
    [9, -8],
    [-10, 13],
    [-5, 1],
    [2, 8],
    [-1, 4]]
  D := [
    [-1, 0],
    [-1, 0],
    [1, 0],
    [-1, 0],
    [-1, 0],
    [-1, 0],
    [1, 0],
    [-1, 0],
    [1, 0],
    [-1, 0],
    [-1, 0],
    [1, 0],
    [-1, 0],
    [1, 0],
    [-3, 0],
    [-2, 0],
    [-2, 0],
    [-3, 0],
    [-4, 0],
    [-3, 0],
    [-3, 0],
    [4, 0]]
  C := [
    [-1, 1, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [-1, -1, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [0, 1, 0, 1, -1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [-1, 0, 1, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [0, 0, 0, -1, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [0, 0, -1, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [0, 0, 0, 0, -1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [1, 0, -1, 0, -1, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0],
    [-3, -2, 1, 0, 3, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0],
    [0, 0, 0, -2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0],
    [-2, 1, 1, -1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0],
    [-3, 3, 3, -2, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0],
    [0, 0, 0, -1, -3, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0],
    [0, 0, 0, -3, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0],
    [-2, -3, 0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0],
    [3, 0, -4, 0, -3, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]]
  ws := [
    [1, 1, 0, 0],
    [1, 0, 1, -1],
    [0, 1, -1, 1],
    [0, -1, 1, -1],
    [-1, 0, -1, 1],
    [-1, -1, 0, 0],
    [1, 0, 0, 0],
    [-1, 0, 0, 0],
    [0, 1, 0, 0],
    [0, -1, 0, 0],
    [0, 0, 1, 0],
    [0, 0, 0, 1],
    [0, 0, 0, -1],
    [0, 0, -1, 0]]
  r0 := 2
  a0 := 3

def Exp_triangleCert : Cert where
  d := 2
  s := 3
  n := 11
  k := 3
  m := 8
  N := 1
  A := [
    [1, 0],
    [0, 1],
    [-1, -1]]
  W := [
    [2, -6],
    [4, -5],
    [1, 5],
    [4, -5],
    [-10, 9],
    [11, 1],
    [1, 10],
    [-9, 1],
    [7, 1],
    [1, 11],
    [-2, 1]]
  D := [
    [1, 2],
    [1, 2],
    [4, 8],
    [3, 6],
    [-4, -8],
    [-3, -6],
    [-4, -8],
    [4, 8],
    [-3, -6],
    [-4, -8],
    [3, 6]]
  C := [
    [6, -26, -1, 8, 0, 0, 0, 0, 0, 0, 0],
    [8, -12, 1, 0, 1, 0, 0, 0, 0, 0, 0],
    [-10, 30, 1, 0, 0, 8, 0, 0, 0, 0, 0],
    [2, -5, 1, 0, 0, 0, 1, 0, 0, 0, 0],
    [-6, 10, -1, 0, 0, 0, 0, 1, 0, 0, 0],
    [-6, 26, 1, 0, 0, 0, 0, 0, 8, 0, 0],
    [3, -9, 2, 0, 0, 0, 0, 0, 0, 2, 0],
    [-6, 14, -3, 0, 0, 0, 0, 0, 0, 0, 4]]
  ws := [
    [1, 1, 1],
    [-1, -1, -1],
    [1, 0, 0],
    [-1, 0, 0],
    [0, -1, 0],
    [0, 1, 0],
    [0, 0, 1],
    [0, 0, -1]]
  r0 := 0
  a0 := 0

def Exp_squareCert : Cert where
  d := 3
  s := 4
  n := 16
  k := 4
  m := 12
  N := 1
  A := [
    [0, 0, 1],
    [1, 0, 1],
    [0, 1, 1],
    [1, 1, 1]]
  W := [
    [-12, 12, 3],
    [12, -5, 1],
    [13, -12, 7],
    [-13, 9, 6],
    [-11, -11, 13],
    [9, 7, -1],
    [11, 11, -10],
    [10, 2, 0],
    [-11, -4, 13],
    [6, -5, 1],
    [1, 7, 0],
    [-8, -2, 11],
    [1, 12, 0],
    [-9, -1, 10],
    [-12, 9, 10],
    [-7, 7, 1]]
  D := [
    [-2, -8, -1],
    [-2, -8, -1],
    [2, 8, 1],
    [2, 8, 1],
    [-2, -8, -1],
    [2, 8, 1],
    [-2, -8, -1],
    [-2, -8, -1],
    [-2, -8, -1],
    [2, 8, 1],
    [2, 8, 1],
    [-2, -8, -1],
    [-2, -8, -1],
    [-2, -8, -1],
    [2, 8, 1],
    [-2, -8, -1]]
  C := [
    [-99, -88, -24, -67, 96, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [-1, -56, -72, 15, 0, 16, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [27, 16, 24, 19, 0, 0, 24, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [23, 56, 88, -9, 0, 0, 0, 32, 0, 0, 0, 0, 0, 0, 0, 0],
    [-81, 40, 72, -65, 0, 0, 0, 0, 48, 0, 0, 0, 0, 0, 0, 0],
    [3, -8, -40, 3, 0, 0, 0, 0, 0, 32, 0, 0, 0, 0, 0, 0],
    [15, -40, -72, 15, 0, 0, 0, 0, 0, 0, 32, 0, 0, 0, 0, 0],
    [-55, 40, 72, -55, 0, 0, 0, 0, 0, 0, 0, 32, 0, 0, 0, 0],
    [9, 64, 72, 1, 0, 0, 0, 0, 0, 0, 0, 0, 24, 0, 0, 0],
    [-147, 40, 72, -83, 0, 0, 0, 0, 0, 0, 0, 0, 0, 96, 0, 0],
    [15, -40, -72, -49, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 96, 0],
    [-37, -8, -8, -5, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 32]]
  ws := [
    [1, -1, -1, 1],
    [-1, 1, 1, -1],
    [0, -1, 0, 0],
    [0, 1, 0, 0],
    [0, 0, 1, 0],
    [0, 0, -1, 0],
    [1, 0, 0, 0],
    [-1, 0, 0, 0],
    [0, 0, 0, 1],
    [0, 0, 0, -1]]
  r0 := 2
  a0 := 0

def Exp_interiorCert : Cert where
  d := 3
  s := 4
  n := 17
  k := 4
  m := 13
  N := 1
  A := [
    [0, 0, 1],
    [3, 0, 1],
    [0, 3, 1],
    [1, 1, 1]]
  W := [
    [1, -5, 5],
    [-3, 0, 8],
    [4, 6, -8],
    [8, -4, 1],
    [-4, -2, 7],
    [4, 1, -2],
    [-4, -2, 7],
    [1, -2, 7],
    [-1, -2, 4],
    [6, -1, 3],
    [-2, 4, 3],
    [-2, 8, 7],
    [1, 4, -1],
    [3, -4, 3],
    [1, 0, 1],
    [6, 9, 1],
    [12, 6, -1]]
  D := [
    [-1, -3, -1],
    [-1, -3, -1],
    [-1, -3, -1],
    [1, 3, 1],
    [1, 3, 1],
    [1, 3, 1],
    [-1, -3, -1],
    [-1, -3, -1],
    [-1, -3, -1],
    [1, 3, 1],
    [1, 3, 1],
    [-1, -3, -1],
    [-1, -3, -1],
    [1, 3, 1],
    [-1, -3, -1],
    [-2, -6, -2],
    [3, 9, 3]]
  C := [
    [1, 20, 2, 3, 18, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [-3, 0, 4, -3, 0, 4, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [-29, -22, 14, -15, 0, 0, 36, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [-1, -2, -2, 33, 0, 0, 0, 36, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [-10, -5, 4, -3, 0, 0, 0, 0, 12, 0, 0, 0, 0, 0, 0, 0, 0],
    [5, 10, 10, -3, 0, 0, 0, 0, 0, 18, 0, 0, 0, 0, 0, 0, 0],
    [4, 35, 8, 3, 0, 0, 0, 0, 0, 0, 36, 0, 0, 0, 0, 0, 0],
    [-4, -35, -8, -3, 0, 0, 0, 0, 0, 0, 0, 36, 0, 0, 0, 0, 0],
    [11, -5, -14, 6, 0, 0, 0, 0, 0, 0, 0, 0, 18, 0, 0, 0, 0],
    [1, 2, 2, -33, 0, 0, 0, 0, 0, 0, 0, 0, 0, 36, 0, 0, 0],
    [-14, -1, -1, 3, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 18, 0, 0],
    [17, -20, -56, 33, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 36, 0],
    [-7, 40, 76, -39, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 36]]
  ws := [
    [1, 1, 1, -3],
    [-1, -1, -1, 3],
    [1, 0, 0, 0],
    [-1, 0, 0, 0],
    [0, 1, 0, 0],
    [0, -1, 0, 0],
    [0, 0, 1, 0],
    [0, 0, -1, 0],
    [0, 0, 0, 1]]
  r0 := 3
  a0 := 0

structure Exp_PlanarWitness (c : Cert) (h : Nat) (v t : List Int) : Prop where
  scaled : ∀ q : Int, 0 < q → HasIndex (c.host.scale q) c.anchors h
  rational : HasIndexQ c.host c.anchors h
  good : ∀ k, k < h → Safe c.host c.anchors (List.replicate k c.edit)
  bad : ¬ Safe c.host c.anchors (List.replicate h c.edit)
  rank_one : ∀ r, r < c.n → ∀ i, i < c.d → c.edit r i = lat t r * lat v i
  columns : NoZeroColumns c.host
  rows : NoZeroRows c.host

def Exp_SafeWithin (H : Host) (A : List Anchor) (eps : Int) (F : List Edit) : Prop :=
  ∀ a ∈ A, ∀ j, j < H.m →
    -eps ≤ out H (total F) a j - out H noEdit a j ∧ out H (total F) a j - out H noEdit a j ≤ eps

def Exp_SufficesWithin (H : Host) (A : List Anchor) (eps : Int) (k : Nat) : Prop :=
  ∀ F : List Edit, (∀ S : List Edit, S.Sublist F → S.length ≤ k → SafeWithin H A eps S) →
    ∀ S : List Edit, S.Sublist F → SafeWithin H A eps S

def Exp_unitHost : Host := { d := 1, n := 1, m := 1, W := fun _ _ => 1, C := fun _ _ => 1 }

def Exp_unitAnchor : Anchor := fun _ => 1

structure Exp_JointEdit where
  readout : Edit
  weights : Edit

def Exp_jointOut (H : Host) (F : List JointEdit) (a : Anchor) (j : Nat) : Int :=
  sumTo H.n (fun r => (H.C j r + total (F.map JointEdit.readout) j r) *
    relu (pre H (total (F.map JointEdit.weights)) a r))

def Exp_JointSafe (H : Host) (A : List Anchor) (F : List JointEdit) : Prop :=
  ∀ a ∈ A, ∀ j, j < H.m → jointOut H F a j = jointOut H [] a j

def Exp_JointSuffices (H : Host) (A : List Anchor) (k : Nat) : Prop :=
  ∀ F : List JointEdit, (∀ S : List JointEdit, S.Sublist F → S.length ≤ k → JointSafe H A S) →
    ∀ S : List JointEdit, S.Sublist F → JointSafe H A S

def Exp_Host_scaleBoth (H : Host) (p q : Int) : Host :=
  { d := H.d, n := H.n, m := H.m, W := fun r i => q * H.W r i, C := fun j r => p * H.C j r }

def Exp_JointInfinite (H : Host) (A : List Anchor) : Prop :=
  ∀ k, 1 ≤ k → ¬ ∀ p q : Int, 0 < p → 0 < q → JointSuffices (H.scaleBoth p q) A k

def Exp_planePoint (x y : Int) : Anchor
  | 0 => x
  | 1 => y
  | 2 => 1
  | _ => 0

def Exp_fivePointHost : Host :=
  { d := 3, n := 1, m := 1, W := fun _ i => if i = 0 then 1 else 0, C := fun _ _ => 1 }

def Exp_fivePoints : List Anchor :=
  [planePoint 1 0, planePoint 2 0, planePoint 0 1, planePoint 0 (-1), planePoint (-1) 0]

def Exp_planeVector (x y : Int) : Anchor
  | 0 => x
  | 1 => y
  | _ => 0

def Exp_triangleAnchors : List Anchor := [planeVector 1 0, planeVector 0 1, planeVector (-1) (-1)]

def Exp_slackHost : Host := { d := 2, n := 1, m := 1, W := fun _ _ => -3, C := fun _ _ => 1 }

def Exp_slackEdit : Edit := fun _ i => if i = 0 then -1 else 1

/-! ### Restated, but not used by a headline theorem -/

inductive Exp_Tree where
  | dead (fs : List Fact)
  | solved (t : Nat) (cs : List (Nat × List Fact))
  | clash (r w : Nat)
  | split (r a : Nat) (zero positive : Exp_Tree)

structure Exp_Cert_Shape (c : Cert) : Prop where
  rows : c.n = c.k + c.m
  free : c.r0 < c.k
  tagged : c.a0 < c.s
  pivot : ∀ j, j < c.m → 0 < mat c.C j (c.k + j)
  other : ∀ j, j < c.m → ∀ i, i < c.m → i ≠ j → mat c.C j (c.k + i) = 0

def Exp_instDecidableKer (H : Host) (y : Nat → Int) : Decidable (Ker H y) :=
  inferInstanceAs (Decidable (∀ j, j < H.m → sumTo H.n (fun r => H.C j r * y r) = 0))

/-! ### Headline theorems, restated -/

def Sig_safe_scale : Prop :=
  ∀ (H : Host) (q : Int) (_ : 0 < q) (A : List Anchor) (F : List Edit),
    Safe (H.scale q) A (F.map (fun E r i => q * E r i)) ↔ Safe H A F

def Sig_index_one_iff : Prop :=
  ∀ (H : Host) (a : Anchor) (_ : NonzeroAnchor H.d a) (_ : NoZeroColumns H),
    HasIndexQ H [a] 1 ↔
    (∀ r, r < H.n → 0 ≤ base H a r) ∧ TrivialCone H a

def Sig_index_two_iff : Prop :=
  ∀ (H : Host) (a : Anchor) (_ : NonzeroAnchor H.d a) (_ : NoZeroColumns H),
    HasIndexQ H [a] 2 ↔ NoObstruction H a ∧ ¬ TrivialCone H a

def Sig_index_infinite_iff : Prop :=
  ∀ (H : Host) (a : Anchor) (_ : NonzeroAnchor H.d a) (_ : NoZeroColumns H),
    InfiniteIndexQ H [a] ↔ ¬ NoObstruction H a

def Sig_finite_index_at_most_two : Prop :=
  ∀ (H : Host) (a : Anchor) (_ : NonzeroAnchor H.d a) (_ : NoZeroColumns H) (k : Nat) (_ : 1 ≤ k) (_ : SufficesQ H [a] k),
    SufficesQ H [a] 2

def Sig_independent_suffices_iff : Prop :=
  ∀ (H : Host) (A : List Anchor) (_ : Independent H.d A) (k : Nat),
    SufficesQ H A k ↔ ∀ a ∈ A, SufficesQ H [a] k

def Sig_independent_index_one_or_two : Prop :=
  ∀ (H : Host) (A : List Anchor) (_ : Independent H.d A) (_ : NoZeroColumns H) (h : Nat) (_ : HasIndexQ H A h),
    h = 1 ∨ h = 2

def Sig_independent_index_infinite_iff : Prop :=
  ∀ (H : Host) (A : List Anchor) (_ : Independent H.d A) (_ : NoZeroColumns H),
    InfiniteIndexQ H A ↔ ¬ ∀ a ∈ A, NoObstruction H a

def Sig_independent_spectrum : Prop :=
  ∀ (d : Nat) (A : List Anchor) (_ : Independent d A) (_ : A ≠ []),
    (∀ H : Host, H.d = d → NoZeroColumns H →
      (∀ h, HasIndexQ H A h → h = 1 ∨ h = 2) ∧
      ((∀ h, ¬ HasIndexQ H A h) → InfiniteIndexQ H A)) ∧
    (∃ H : Host, H.d = d ∧ NoZeroColumns H ∧ HasIndexQ H A 1) ∧
    (∃ H : Host, H.d = d ∧ NoZeroColumns H ∧ HasIndexQ H A 2) ∧
    (∃ H : Host, H.d = d ∧ NoZeroColumns H ∧ InfiniteIndexQ H A)

def Sig_one_and_infinity_occur : Prop :=
  ∀ (d : Nat) (A : List Anchor) (a : Anchor) (_ : a ∈ A) (_ : NonzeroAnchor d a),
    (∃ H : Host, H.d = d ∧ NoZeroColumns H ∧ HasIndexQ H A 1) ∧
    (∃ H : Host, H.d = d ∧ NoZeroColumns H ∧ InfiniteIndexQ H A)

def Sig_hostOne_index : Prop :=
  ∀ (d : Nat) (w : Nat → Int) (A : List Anchor) (_ : PositiveSpanning d w A),
    HasIndexQ (hostOne d w) A 1

def Sig_hostTwo_index : Prop :=
  ∀ (d : Nat) (w : Nat → Int) (A : List Anchor) (_ : Independent d A) (_ : A ≠ []) (_ : ∀ a ∈ A, 0 < dot d w a),
    HasIndexQ (hostTwo d w) A 2

def Sig_hostInfinite_index : Prop :=
  ∀ (d : Nat) (a₀ : Anchor) (_ : NonzeroAnchor d a₀) (A : List Anchor) (_ : a₀ ∈ A),
    InfiniteIndexQ (hostInfinite d a₀) A

def Sig_spectrum : Prop :=
  ∀ (N : Nat) (q : Int) (_ : 0 < q),
    HasIndex (host N q) pair (N+1)

def Sig_spectrum_rational : Prop :=
  ∀ (N : Nat) (q : Int) (_ : 0 < q),
    HasIndexQ (host N q) pair (N+1)

def Sig_no_zero_column : Prop :=
  ∀ (N : Nat) (q : Int),
    NoZeroColumns (host N q)

def Sig_no_zero_row : Prop :=
  ∀ (N : Nat) (q : Int),
    NoZeroRows (host N q)

def Sig_copies_safe_iff : Prop :=
  ∀ (N : Nat) (q : Int) (_ : 0 < q) (l : Nat),
    Safe (host N q) pair (List.replicate l (plasmid N q)) ↔ l ≤ N

def Sig_dich : Prop :=
  ∀ (p u m : Int) (_ : sample p u m),
    p = 0 ∨ p = u ∨ m = u

def Sig_switch : Prop :=
  ∀ (p d u m s : Int) (_ : 0 < s) (_ : sample p u m) (_ : sample (p + d) (u - s) m) (_ : sample (p + 2 * d) (u - 2 * s) m) (_ : sample (p + 3 * d) (u - 3 * s) m),
    (p = 0 ∧ d = 0) ∨ (p = u ∧ d = -s)

def Sig_firstInterval : Prop :=
  ∀ (b eta k k0 z gap : Int) (_ : 0 < b) (_ : 0 ≤ eta) (_ : 0 < z) (_ : k = eta + b - z - gap) (_ : 0 < eta → 0 < b → k = eta + b) (_ : k0 = eta - gap) (_ : 0 ≤ k0),
    gap ≤ 0

def Sig_interpolate : Prop :=
  ∀ (a b c : Int) (_ : 0 < a) (_ : 0 ≤ c) (_ : 2 * b = a + c),
    0 < b

def Sig_kill : Prop :=
  ∀ (x y k a g b eps : Int) (_ : 0 < eps) (_ : 0 < a) (_ : 0 < b) (_ : gate x a) (_ : gate y g) (_ : gate k b) (_ : k = x + y) (_ : b = a + g - eps),
    g = 0

def Sig_suffices_of_tag : Prop :=
  ∀ (H : Host) (A : List Anchor) (N : Nat) (c : Int) (_ : 0 < c) (tag : Edit → Int) (_ : tag noEdit = 0) (_ : ∀ e E : Edit, tag (fun r i => e r i + E r i) = tag e + tag E) (_ : ∀ E, SafeEdit H A E → ∃ t : Nat, t ≤ N ∧ tag E = c * t) (_ : ∀ E, SafeEdit H A E → tag E = 0 → Invisible H A E),
    Suffices H A (N + 1)

def Sig_overlap_suffices : Prop :=
  ∀ (H : Host) (A : List Anchor) (b : Nat),
    RestrictedSuffices H A b b

def Sig_disjoint_rows_index : Prop :=
  ∀ (H : Host) (A : List Anchor),
    HasRestrictedIndex H A 1 1

def Sig_corridor_of_copies : Prop :=
  ∀ (H : Host) (A : List Anchor) (D : Edit) (N : Nat) (_ : Suffices H A (N + 1)) (_ : ∀ t, t ≤ N → Safe H A (List.replicate t D)) (_ : ¬ Safe H A (List.replicate (N + 1) D)) (b : Nat) (_ : 1 ≤ b),
    HasRestrictedIndex H A b (min b (N + 1))

def Sig_corridor : Prop :=
  ∀ (N b : Nat) (q : Int) (_ : 1 ≤ b) (_ : 0 < q),
    HasRestrictedIndex (host N q) pair b (min b (N + 1))

def Sig_triple_no_zero_columns : Prop :=
  NoZeroColumns tripleHost

def Sig_triple_no_zero_rows : Prop :=
  NoZeroRows tripleHost

def Sig_triple_safe : Prop :=
  ∀ (t : Nat) (_ : t ≤ 2),
    Safe tripleHost biasedTriple (List.replicate t triplePlasmid)

def Sig_triple_drift_first : Prop :=
  tripleDrift 3 0 0 = 600

def Sig_triple_drift_max : Prop :=
  (∀ j, j < 13 → ∀ x : Fin 3, (tripleDrift 3 j x.val).natAbs ≤ 888) ∧
      ∃ j, j < 13 ∧ ∃ x : Fin 3, (tripleDrift 3 j x.val).natAbs = 888

def Sig_triple_unsafe : Prop :=
  ¬ Safe tripleHost biasedTriple (List.replicate 3 triplePlasmid)

def Sig_triple_two_insufficient : Prop :=
  ¬ Suffices tripleHost biasedTriple 2

def Sig_triple_three_suffices : Prop :=
  Suffices tripleHost biasedTriple 3

def Sig_triple_index : Prop :=
  ∀ (q : Int) (_ : 0 < q),
    HasIndex (tripleHost.scale q) biasedTriple 3

def Sig_triple_index_rational : Prop :=
  HasIndexQ tripleHost biasedTriple 3

def Sig_triple_corridor : Prop :=
  ∀ (b : Nat) (_ : 1 ≤ b) (q : Int) (_ : 0 < q),
    HasRestrictedIndex (tripleHost.scale q) biasedTriple b (min b 3)

def Sig_halfPlaneTwo_witness : Prop :=
  PlanarWitness halfPlaneTwoCert 2 [1, 0]
    [-1, 1, -2, -3, 4, -3]

def Sig_halfPlaneThree_witness : Prop :=
  PlanarWitness halfPlaneThreeCert 3 [1, 0]
    [-1, -1, 1, -1, -1, -1, 1, -1, 1, -1, -1, 1, -1, 1, -3, -2, -2, -3, -4, -3, -3, 4]

def Sig_triangle_witness : Prop :=
  PlanarWitness triangleCert 2 [1, 2]
    [1, 1, 4, 3, -4, -3, -4, 4, -3, -4, 3]

def Sig_square_witness : Prop :=
  PlanarWitness squareCert 2 [2, 8, 1]
    [-1, -1, 1, 1, -1, 1, -1, -1, -1, 1, 1, -1, -1, -1, 1, -1]

def Sig_interior_witness : Prop :=
  PlanarWitness interiorCert 2 [1, 3, 1]
    [-1, -1, -1, 1, 1, 1, -1, -1, -1, 1, 1, -1, -1, 1, -1, -2, 3]

def Sig_tolerance_destroys_finite_order : Prop :=
  ∀ (eps : Int) (_ : 0 < eps) (k : Nat) (_ : 1 ≤ k),
    ¬ SufficesWithin (unitHost.scale k) [unitAnchor] (k * eps) k

def Sig_unit_host_exact_index : Prop :=
  HasIndexQ unitHost [unitAnchor] 1

def Sig_joint_edits_infinite : Prop :=
  ∀ (H : Host) (a : Anchor) (_ : 2 ≤ H.n) (_ : NoZeroColumns H) (_ : NonzeroAnchor H.d a),
    JointInfinite H [a]

def Sig_five_points_do_not_span : Prop :=
  (∀ a ∈ fivePoints, 0 < base fivePointHost a 0 → a 1 = 0) ∧ (planePoint 0 1) ∈ fivePoints ∧
      (planePoint 0 1) 1 ≠ 0

def Sig_five_points_index_one : Prop :=
  HasIndexQ fivePointHost fivePoints 1

def Sig_safe_weights_not_unique : Prop :=
  triangleAnchors.map (fun a => pre slackHost noEdit a 0) = [-3, -3, 6] ∧
    triangleAnchors.map (fun a => pre slackHost slackEdit a 0) = [-4, -2, 6] ∧
    triangleAnchors.map (fun a => relu (pre slackHost slackEdit a 0)) = [0, 0, 6] ∧
    SafeEdit slackHost triangleAnchors slackEdit ∧ ¬ Invisible slackHost triangleAnchors slackEdit

/-! ### Concrete values -/

theorem Lock_relu : [relu 3, relu 0, relu (-3)] = [3, 0, 0] := rfl
theorem Lock_sumTo : sumTo 4 (fun r => (r : Int) * r) = 14 := rfl
theorem Lock_total :
    total [fun r i => (r : Int) + i, fun r _ => 10 * (r : Int)] 2 3 = 25 ∧ total [] 2 3 = 0 := ⟨rfl, rfl⟩
theorem Lock_comb :
    comb [fun i => (i : Int), fun _ => 1] (fun k => if k = 0 then 3 else 5) 2 = 11 := rfl
theorem Lock_scale : ((hostOne 1 (fun _ => 7)).scale 3).W 0 0 = 21 := rfl
theorem Lock_host_two_widths : [(host 1 1).d, (host 1 1).n, (host 1 1).m] = [1, 14, 10] := rfl
theorem Lock_host_two_weights : (List.range 14).map (fun r => (host 1 1).W r 0) =
    [2, 1, 0, -1, -2, -3, -4, -2, -1, 0, 1, 2, 3, 4] := rfl
theorem Lock_host_scaled : (List.range 3).map (fun r => (host 1 5).W r 0) = [10, 5, 0] := rfl
theorem Lock_plasmid : (List.range 14).map (fun r => plasmid 1 5 r 0) =
    [10, 10, 10, 10, 10, 10, 10, -10, -10, -10, -10, -10, -10, -10] := rfl
theorem Lock_host_two_readout : (List.range 10).map (fun j => (List.range 14).map ((host 1 1).C j)) =
    [[1, 0, -1, 0, 0, 0, 0, -1, 0, 1, 0, 0, 0, 0], [0, 1, -1, 0, 0, 0, 0, 0, -1, 1, 0, 0, 0, 0],
    [0, 0, -1, 1, 0, 0, 0, 0, 0, 1, -1, 0, 0, 0], [0, 0, -1, 0, 1, 0, 0, 0, 0, 1, 0, -1, 0, 0],
    [0, 0, -1, 0, 0, 1, 0, 0, 0, 1, 0, 0, -1, 0], [0, 0, -1, 0, 0, 0, 1, 0, 0, 1, 0, 0, 0, -1],
    [1, -2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0], [0, 0, 1, -2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0], [0,
    0, 0, 0, 1, -2, 1, 0, 0, 0, 0, 0, 0, 0], [0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0]] := by decide
theorem Lock_pair : pair.map (fun a => a 0) = [1, -1] := rfl
theorem Lock_out_path : (List.range 10).map (fun j => (List.range 3).map (fun t => pair.map (fun a =>
    out (host 1 1) (total (List.replicate t (plasmid 1 1))) a j - out (host 1 1) noEdit a j))) =
    [[[0, 0], [0, 0], [0, 0]], [[0, 0], [0, 0], [0, 0]], [[0, 0], [0, 0], [0, 0]], [[0, 0], [0,
    0], [0, 0]], [[0, 0], [0, 0], [0, 0]], [[0, 0], [0, 0], [0, 0]], [[0, 0], [0, 0], [0, 0]],
    [[0, 0], [0, 0], [0, 0]], [[0, 0], [0, 0], [0, 0]], [[0, 0], [0, 0], [1, 1]]] := by decide +kernel
theorem Lock_hostTwo : (List.range 2).map (fun r => ((hostTwo 1 (fun _ => 3)).W r 0,
    (hostTwo 1 (fun _ => 3)).C 0 r)) = [(3, 1), (0, -1)] := rfl
theorem Lock_hostInfinite : (List.range 2).map (fun r => ((hostInfinite 1 (fun _ => 3)).W r 0,
    (hostInfinite 1 (fun _ => 3)).C 0 r)) = [(3, 1), (6, -1)] := rfl
theorem Lock_triple_shape : [tripleHost.d, tripleHost.n, tripleHost.m] = [2, 19, 13] := rfl
theorem Lock_triple_first : [tripleHost.W 0 0, tripleHost.W 0 1, tripleHost.W 18 0, tripleHost.C 0 0,
    tripleHost.C 0 6, tripleHost.C 12 18, triplePlasmid 0 0, triplePlasmid 18 1] =
    [-7, 10, 9, -120, 24, 36, 10, 12] := rfl
theorem Lock_triple_anchors :
    biasedTriple.map (fun a => [a 0, a 1, a 2]) = [[0, 1, 0], [1, 1, 0], [2, 1, 0]] := rfl
theorem Lock_triple_base : (List.range 19).map (fun r => biasedTriple.map (fun a =>
    relu (pre tripleHost noEdit a r))) =
    [[10, 3, 0], [16, 1, 0], [12, 5, 0], [2, 1, 0], [14, 3, 0], [4, 1, 0], [14, 12, 10], [0, 6,
    16], [0, 1, 8], [0, 1, 12], [2, 7, 12], [4, 7, 10], [0, 6, 14], [0, 3, 8], [12, 10, 8], [12,
    5, 0], [8, 5, 2], [12, 6, 0], [0, 5, 14]] := by decide +kernel
theorem Lock_triple_drift : (List.range 4).map (fun t => (List.range 13).map (fun j =>
    [tripleDrift t j 0, tripleDrift t j 1, tripleDrift t j 2])) =
    [[[0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0,
    0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0]], [[0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0,
    0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0],
    [0, 0, 0]], [[0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0,
    0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0]], [[600, 0, 0], [120, 0, 48],
    [840, 0, 144], [600, 0, 288], [232, 0, 0], [12, 0, 18], [-552, 0, 0], [-48, 0, 0], [120, 0,
    0], [0, 0, 0], [-600, 0, 0], [-88, 8, 0], [888, 0, 72]]] := by decide +kernel
theorem Lock_restricted_order : [min 1 5, min 2 4, min 4 3] = [1, 2, 3] := rfl
theorem Lock_overlap : rowOverlap (host 1 1) (List.replicate 3 (plasmid 1 1)) 0 = 3 ∧
    rowOverlap (host 1 1) [noEdit, plasmid 1 1] 0 = 1 := by decide
theorem Lock_corridor (q : Int) (hq : 0 < q) :
    HasRestrictedIndex (host 0 q) pair 1 1 ∧ HasRestrictedIndex (host 3 q) pair 2 2 ∧
      HasRestrictedIndex (host 2 q) pair 4 3 :=
  ⟨corridor 0 1 q (by decide) hq, corridor 3 2 q (by decide) hq, corridor 2 4 q (by decide) hq⟩
theorem Lock_spectrum (q : Int) (hq : 0 < q) :
    HasIndex (host 0 q) pair 1 ∧ HasIndex (host 7 q) pair 8 := ⟨spectrum 0 q hq, spectrum 7 q hq⟩
theorem Lock_five_points : fivePoints.map (fun a => [a 0, a 1, a 2]) =
    [[1, 0, 1], [2, 0, 1], [0, 1, 1], [0, -1, 1], [-1, 0, 1]] := rfl
theorem Lock_planar_anchors : [triangleCert, halfPlaneTwoCert, halfPlaneThreeCert, squareCert,
    interiorCert].map (fun c => (c.d, c.n, c.m, c.N, c.anchors.map (fun a => [a 0, a 1, a 2]))) =
    [(2, 11, 8, 1, [[1, 0, 0], [0, 1, 0], [-1, -1, 0]]), (2, 6, 3, 1, [[1, 0, 0], [-1, 0, 0], [0,
    1, 0], [1, 1, 0]]), (2, 22, 17, 2, [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [1, 1, 0]]), (3, 16,
    12, 1, [[0, 0, 1], [1, 0, 1], [0, 1, 1], [1, 1, 1]]), (3, 17, 13, 1, [[0, 0, 1], [3, 0, 1],
    [0, 3, 1], [1, 1, 1]])] := rfl

/-! ### The audit -/

def structPairs : List (Name × Name) := [
    (`SpliceIndex.Host, ``Exp_Host), (`SpliceIndex.Cert, ``Exp_Cert),
    (`SpliceIndex.PlanarWitness, ``Exp_PlanarWitness), (`SpliceIndex.JointEdit, ``Exp_JointEdit)]

def defPairs : List (Name × Name) := [
    (`SpliceIndex.relu, ``Exp_relu), (`SpliceIndex.sumTo, ``Exp_sumTo),
    (`SpliceIndex.Anchor, ``Exp_Anchor), (`SpliceIndex.Edit, ``Exp_Edit),
    (`SpliceIndex.noEdit, ``Exp_noEdit), (`SpliceIndex.pre, ``Exp_pre),
    (`SpliceIndex.out, ``Exp_out), (`SpliceIndex.total, ``Exp_total),
    (`SpliceIndex.Safe, ``Exp_Safe), (`SpliceIndex.Suffices, ``Exp_Suffices),
    (`SpliceIndex.HasIndex, ``Exp_HasIndex), (`SpliceIndex.Host.scale, ``Exp_Host_scale),
    (`SpliceIndex.SufficesQ, ``Exp_SufficesQ), (`SpliceIndex.HasIndexQ, ``Exp_HasIndexQ),
    (`SpliceIndex.InfiniteIndexQ, ``Exp_InfiniteIndexQ),
    (`SpliceIndex.NoZeroColumns, ``Exp_NoZeroColumns), (`SpliceIndex.NoZeroRows, ``Exp_NoZeroRows),
    (`SpliceIndex.rowTouched, ``Exp_rowTouched), (`SpliceIndex.rowOverlap, ``Exp_rowOverlap),
    (`SpliceIndex.RestrictedSuffices, ``Exp_RestrictedSuffices),
    (`SpliceIndex.HasRestrictedIndex, ``Exp_HasRestrictedIndex), (`SpliceIndex.dot, ``Exp_dot),
    (`SpliceIndex.base, ``Exp_base), (`SpliceIndex.NonzeroAnchor, ``Exp_NonzeroAnchor),
    (`SpliceIndex.Ker, ``Exp_Ker), (`SpliceIndex.Feasible, ``Exp_Feasible),
    (`SpliceIndex.comb, ``Exp_comb), (`SpliceIndex.Independent, ``Exp_Independent),
    (`SpliceIndex.NoObstruction, ``Exp_NoObstruction),
    (`SpliceIndex.TrivialCone, ``Exp_TrivialCone), (`SpliceIndex.hostOne, ``Exp_hostOne),
    (`SpliceIndex.hostTwo, ``Exp_hostTwo), (`SpliceIndex.hostInfinite, ``Exp_hostInfinite),
    (`SpliceIndex.PositiveSpanning, ``Exp_PositiveSpanning), (`SpliceIndex.sample, ``Exp_sample),
    (`SpliceIndex.gate, ``Exp_gate), (`SpliceIndex.SafeEdit, ``Exp_SafeEdit),
    (`SpliceIndex.Invisible, ``Exp_Invisible), (`SpliceIndex.coef, ``Exp_coef),
    (`SpliceIndex.rel, ``Exp_rel), (`SpliceIndex.wt, ``Exp_wt), (`SpliceIndex.dir, ``Exp_dir),
    (`SpliceIndex.host, ``Exp_host), (`SpliceIndex.plasmid, ``Exp_plasmid),
    (`SpliceIndex.pair, ``Exp_pair), (`SpliceIndex.lat, ``Exp_lat), (`SpliceIndex.mat, ``Exp_mat),
    (`SpliceIndex.Cert.host, ``Exp_Cert_host), (`SpliceIndex.Cert.edit, ``Exp_Cert_edit),
    (`SpliceIndex.Cert.anchor, ``Exp_Cert_anchor), (`SpliceIndex.Cert.anchors, ``Exp_Cert_anchors),
    (`SpliceIndex.tripleW, ``Exp_tripleW), (`SpliceIndex.tripleD, ``Exp_tripleD),
    (`SpliceIndex.tripleC, ``Exp_tripleC), (`SpliceIndex.tripleHost, ``Exp_tripleHost),
    (`SpliceIndex.triplePlasmid, ``Exp_triplePlasmid), (`SpliceIndex.point, ``Exp_point),
    (`SpliceIndex.biasedTriple, ``Exp_biasedTriple), (`SpliceIndex.tripleDrift, ``Exp_tripleDrift),
    (`SpliceIndex.halfPlaneTwoCert, ``Exp_halfPlaneTwoCert),
    (`SpliceIndex.halfPlaneThreeCert, ``Exp_halfPlaneThreeCert),
    (`SpliceIndex.triangleCert, ``Exp_triangleCert), (`SpliceIndex.squareCert, ``Exp_squareCert),
    (`SpliceIndex.interiorCert, ``Exp_interiorCert), (`SpliceIndex.SafeWithin, ``Exp_SafeWithin),
    (`SpliceIndex.SufficesWithin, ``Exp_SufficesWithin), (`SpliceIndex.unitHost, ``Exp_unitHost),
    (`SpliceIndex.unitAnchor, ``Exp_unitAnchor), (`SpliceIndex.jointOut, ``Exp_jointOut),
    (`SpliceIndex.JointSafe, ``Exp_JointSafe), (`SpliceIndex.JointSuffices, ``Exp_JointSuffices),
    (`SpliceIndex.Host.scaleBoth, ``Exp_Host_scaleBoth),
    (`SpliceIndex.JointInfinite, ``Exp_JointInfinite), (`SpliceIndex.planePoint, ``Exp_planePoint),
    (`SpliceIndex.fivePointHost, ``Exp_fivePointHost), (`SpliceIndex.fivePoints, ``Exp_fivePoints),
    (`SpliceIndex.planeVector, ``Exp_planeVector),
    (`SpliceIndex.triangleAnchors, ``Exp_triangleAnchors),
    (`SpliceIndex.slackHost, ``Exp_slackHost), (`SpliceIndex.slackEdit, ``Exp_slackEdit)]

def theoremPairs : List (Name × Name) := [
    (`SpliceIndex.safe_scale, ``Sig_safe_scale), (`SpliceIndex.index_one_iff, ``Sig_index_one_iff),
    (`SpliceIndex.index_two_iff, ``Sig_index_two_iff),
    (`SpliceIndex.index_infinite_iff, ``Sig_index_infinite_iff),
    (`SpliceIndex.finite_index_at_most_two, ``Sig_finite_index_at_most_two),
    (`SpliceIndex.independent_suffices_iff, ``Sig_independent_suffices_iff),
    (`SpliceIndex.independent_index_one_or_two, ``Sig_independent_index_one_or_two),
    (`SpliceIndex.independent_index_infinite_iff, ``Sig_independent_index_infinite_iff),
    (`SpliceIndex.independent_spectrum, ``Sig_independent_spectrum),
    (`SpliceIndex.one_and_infinity_occur, ``Sig_one_and_infinity_occur),
    (`SpliceIndex.hostOne_index, ``Sig_hostOne_index),
    (`SpliceIndex.hostTwo_index, ``Sig_hostTwo_index),
    (`SpliceIndex.hostInfinite_index, ``Sig_hostInfinite_index),
    (`SpliceIndex.spectrum, ``Sig_spectrum),
    (`SpliceIndex.spectrum_rational, ``Sig_spectrum_rational),
    (`SpliceIndex.no_zero_column, ``Sig_no_zero_column),
    (`SpliceIndex.no_zero_row, ``Sig_no_zero_row),
    (`SpliceIndex.copies_safe_iff, ``Sig_copies_safe_iff), (`SpliceIndex.dich, ``Sig_dich),
    (`SpliceIndex.switch, ``Sig_switch), (`SpliceIndex.firstInterval, ``Sig_firstInterval),
    (`SpliceIndex.interpolate, ``Sig_interpolate), (`SpliceIndex.kill, ``Sig_kill),
    (`SpliceIndex.suffices_of_tag, ``Sig_suffices_of_tag),
    (`SpliceIndex.overlap_suffices, ``Sig_overlap_suffices),
    (`SpliceIndex.disjoint_rows_index, ``Sig_disjoint_rows_index),
    (`SpliceIndex.corridor_of_copies, ``Sig_corridor_of_copies),
    (`SpliceIndex.corridor, ``Sig_corridor),
    (`SpliceIndex.triple_no_zero_columns, ``Sig_triple_no_zero_columns),
    (`SpliceIndex.triple_no_zero_rows, ``Sig_triple_no_zero_rows),
    (`SpliceIndex.triple_safe, ``Sig_triple_safe),
    (`SpliceIndex.triple_drift_first, ``Sig_triple_drift_first),
    (`SpliceIndex.triple_drift_max, ``Sig_triple_drift_max),
    (`SpliceIndex.triple_unsafe, ``Sig_triple_unsafe),
    (`SpliceIndex.triple_two_insufficient, ``Sig_triple_two_insufficient),
    (`SpliceIndex.triple_three_suffices, ``Sig_triple_three_suffices),
    (`SpliceIndex.triple_index, ``Sig_triple_index),
    (`SpliceIndex.triple_index_rational, ``Sig_triple_index_rational),
    (`SpliceIndex.triple_corridor, ``Sig_triple_corridor),
    (`SpliceIndex.halfPlaneTwo_witness, ``Sig_halfPlaneTwo_witness),
    (`SpliceIndex.halfPlaneThree_witness, ``Sig_halfPlaneThree_witness),
    (`SpliceIndex.triangle_witness, ``Sig_triangle_witness),
    (`SpliceIndex.square_witness, ``Sig_square_witness),
    (`SpliceIndex.interior_witness, ``Sig_interior_witness),
    (`SpliceIndex.tolerance_destroys_finite_order, ``Sig_tolerance_destroys_finite_order),
    (`SpliceIndex.unit_host_exact_index, ``Sig_unit_host_exact_index),
    (`SpliceIndex.joint_edits_infinite, ``Sig_joint_edits_infinite),
    (`SpliceIndex.five_points_do_not_span, ``Sig_five_points_do_not_span),
    (`SpliceIndex.five_points_index_one, ``Sig_five_points_index_one),
    (`SpliceIndex.safe_weights_not_unique, ``Sig_safe_weights_not_unique)]

def lockNames : List Name := [
    ``Lock_relu, ``Lock_sumTo, ``Lock_total, ``Lock_comb, ``Lock_scale, ``Lock_host_two_widths,
    ``Lock_host_two_weights, ``Lock_host_scaled, ``Lock_plasmid, ``Lock_host_two_readout,
    ``Lock_pair, ``Lock_out_path, ``Lock_hostTwo, ``Lock_hostInfinite, ``Lock_triple_shape,
    ``Lock_triple_first, ``Lock_triple_anchors, ``Lock_triple_base, ``Lock_triple_drift,
    ``Lock_restricted_order, ``Lock_overlap, ``Lock_corridor, ``Lock_spectrum, ``Lock_five_points,
    ``Lock_planar_anchors]

def libraryModules : List Name := [
    `SpliceIndexSpectrum, `SpliceIndexSpectrum.Defs, `SpliceIndexSpectrum.Basic,
    `SpliceIndexSpectrum.SingleAnchor, `SpliceIndexSpectrum.Trichotomy,
    `SpliceIndexSpectrum.IndependentAnchors, `SpliceIndexSpectrum.EdgeLemmas,
    `SpliceIndexSpectrum.AntipodalSpectrum, `SpliceIndexSpectrum.CorridorLaw,
    `SpliceIndexSpectrum.Certificate, `SpliceIndexSpectrum.CertificateSound,
    `SpliceIndexSpectrum.TripleTree, `SpliceIndexSpectrum.BiasedWitness,
    `SpliceIndexSpectrum.PlanarTrees, `SpliceIndexSpectrum.PlanarWitnesses,
    `SpliceIndexSpectrum.NegativeControls]

def publicDeclarations : List Name := [
    `SpliceIndex.Anchor, `SpliceIndex.Edit, `SpliceIndex.Feasible, `SpliceIndex.HasIndex,
    `SpliceIndex.HasIndexQ, `SpliceIndex.HasRestrictedIndex, `SpliceIndex.Host,
    `SpliceIndex.Independent, `SpliceIndex.InfiniteIndexQ, `SpliceIndex.Ker,
    `SpliceIndex.NoZeroColumns, `SpliceIndex.NoZeroRows, `SpliceIndex.NonzeroAnchor,
    `SpliceIndex.RestrictedSuffices, `SpliceIndex.Safe, `SpliceIndex.Suffices,
    `SpliceIndex.SufficesQ, `SpliceIndex.base, `SpliceIndex.comb, `SpliceIndex.dot,
    `SpliceIndex.noEdit, `SpliceIndex.out, `SpliceIndex.pre, `SpliceIndex.relu,
    `SpliceIndex.rowOverlap, `SpliceIndex.rowTouched, `SpliceIndex.sumTo, `SpliceIndex.total,
    `SpliceIndex.Host.C, `SpliceIndex.Host.W, `SpliceIndex.Host.d, `SpliceIndex.Host.m,
    `SpliceIndex.Host.mk, `SpliceIndex.Host.n, `SpliceIndex.Host.scale, `SpliceIndex.base_scale,
    `SpliceIndex.dot_add, `SpliceIndex.dot_comm, `SpliceIndex.dot_mul, `SpliceIndex.dot_self_pos,
    `SpliceIndex.mul_self_nonneg, `SpliceIndex.mul_self_pos, `SpliceIndex.out_scale,
    `SpliceIndex.pre_eq, `SpliceIndex.relu_cases, `SpliceIndex.relu_nonneg,
    `SpliceIndex.relu_of_nonneg, `SpliceIndex.relu_of_nonpos, `SpliceIndex.relu_scale,
    `SpliceIndex.relu_split, `SpliceIndex.safe_scale, `SpliceIndex.sublist_cons_replicate,
    `SpliceIndex.sublist_replicate, `SpliceIndex.sumTo_add, `SpliceIndex.sumTo_congr,
    `SpliceIndex.sumTo_mul, `SpliceIndex.sumTo_nonneg, `SpliceIndex.sumTo_point,
    `SpliceIndex.sumTo_point2, `SpliceIndex.sumTo_pos, `SpliceIndex.sumTo_zero,
    `SpliceIndex.total_replicate, `SpliceIndex.total_scale, `SpliceIndex.Suffices.mono,
    `SpliceIndex.SufficesQ.mono, `SpliceIndex.Quiet, `SpliceIndex.balanced_infinite,
    `SpliceIndex.dead_infinite, `SpliceIndex.descent_infinite, `SpliceIndex.dot_total_lift,
    `SpliceIndex.exists_bound, `SpliceIndex.exists_first_break, `SpliceIndex.instDecidableKer,
    `SpliceIndex.ker_single, `SpliceIndex.lift, `SpliceIndex.not_suffices_of_changes,
    `SpliceIndex.quiet_iff_ker, `SpliceIndex.relation_infinite, `SpliceIndex.safe_one_iff,
    `SpliceIndex.vtotal, `SpliceIndex.vtotal_replicate, `SpliceIndex.Ker.add,
    `SpliceIndex.Ker.cancel, `SpliceIndex.Ker.congr, `SpliceIndex.Ker.mul,
    `SpliceIndex.Quiet.congr, `SpliceIndex.NoObstruction, `SpliceIndex.TrivialCone,
    `SpliceIndex.activationChange, `SpliceIndex.change_feasible, `SpliceIndex.change_pos,
    `SpliceIndex.dot_total_cons, `SpliceIndex.dot_total_nil, `SpliceIndex.dot_total_sign,
    `SpliceIndex.dot_total_single, `SpliceIndex.finite_index_at_most_two,
    `SpliceIndex.index_infinite_iff, `SpliceIndex.index_one_iff, `SpliceIndex.index_two_iff,
    `SpliceIndex.noObstruction_of_suffices, `SpliceIndex.safe_iff_change,
    `SpliceIndex.suffices_one, `SpliceIndex.suffices_two, `SpliceIndex.suffices_two_iff,
    `SpliceIndex.trivialCone_of_suffices_one, `SpliceIndex.InSpan, `SpliceIndex.PositiveSpanning,
    `SpliceIndex.base_eq_dot, `SpliceIndex.comb_append, `SpliceIndex.comb_congr,
    `SpliceIndex.dot_comb_zero, `SpliceIndex.dual_functional, `SpliceIndex.exists_positive,
    `SpliceIndex.exists_positiveSpanning, `SpliceIndex.hostInfinite,
    `SpliceIndex.hostInfinite_index, `SpliceIndex.hostOne, `SpliceIndex.hostOne_columns,
    `SpliceIndex.hostOne_index, `SpliceIndex.hostTwo, `SpliceIndex.hostTwo_index,
    `SpliceIndex.independent_finite_at_most_two, `SpliceIndex.independent_index_infinite_iff,
    `SpliceIndex.independent_index_one_or_two, `SpliceIndex.independent_spectrum,
    `SpliceIndex.independent_suffices_iff, `SpliceIndex.one_and_infinity_occur,
    `SpliceIndex.safe_iff_forall, `SpliceIndex.single_of_suffices, `SpliceIndex.span_or_separate,
    `SpliceIndex.suffices_of_single, `SpliceIndex.two_columns, `SpliceIndex.InSpan.dot_zero,
    `SpliceIndex.Independent.nonzero, `SpliceIndex.Invisible, `SpliceIndex.SafeEdit,
    `SpliceIndex.dich, `SpliceIndex.dot_total, `SpliceIndex.firstInterval, `SpliceIndex.gate,
    `SpliceIndex.gate_iff, `SpliceIndex.interpolate, `SpliceIndex.kill,
    `SpliceIndex.not_suffices_of_copies, `SpliceIndex.out_congr, `SpliceIndex.sample,
    `SpliceIndex.suffices_of_tag, `SpliceIndex.switch, `SpliceIndex.two_regular, `SpliceIndex.Eqs,
    `SpliceIndex.coef, `SpliceIndex.copies_safe_iff, `SpliceIndex.dir, `SpliceIndex.dir_hi,
    `SpliceIndex.dir_lo, `SpliceIndex.end_eq, `SpliceIndex.ev, `SpliceIndex.ev_congr,
    `SpliceIndex.ev_scale, `SpliceIndex.host, `SpliceIndex.host_scale, `SpliceIndex.interval,
    `SpliceIndex.mid_eq, `SpliceIndex.no_zero_column, `SpliceIndex.no_zero_row, `SpliceIndex.nw,
    `SpliceIndex.one_side, `SpliceIndex.out_eq, `SpliceIndex.pair, `SpliceIndex.path_safe,
    `SpliceIndex.path_unit, `SpliceIndex.plasmid, `SpliceIndex.rel, `SpliceIndex.rel_cases,
    `SpliceIndex.rel_end, `SpliceIndex.rel_lt, `SpliceIndex.rel_mid, `SpliceIndex.rel_row,
    `SpliceIndex.rel_slot, `SpliceIndex.rigid, `SpliceIndex.row_eq, `SpliceIndex.safeEdit_iff,
    `SpliceIndex.safeEdit_iff_copies, `SpliceIndex.slot, `SpliceIndex.spectrum,
    `SpliceIndex.spectrum_rational, `SpliceIndex.suffices_all, `SpliceIndex.sumTo_single,
    `SpliceIndex.sum_coef, `SpliceIndex.wt, `SpliceIndex.wt_hi, `SpliceIndex.wt_lo,
    `SpliceIndex.corridor, `SpliceIndex.corridor_of_copies, `SpliceIndex.diff,
    `SpliceIndex.diff_shift, `SpliceIndex.diff_sum, `SpliceIndex.diff_top,
    `SpliceIndex.diff_untouched, `SpliceIndex.diff_zero, `SpliceIndex.disjoint_rows_index,
    `SpliceIndex.disjoint_rows_suffice, `SpliceIndex.dot_untouched, `SpliceIndex.exists_untouched,
    `SpliceIndex.overlap_suffices, `SpliceIndex.plus, `SpliceIndex.plus_comm,
    `SpliceIndex.plus_noEdit, `SpliceIndex.plus_total, `SpliceIndex.Cert, `SpliceIndex.Fact,
    `SpliceIndex.Tree, `SpliceIndex.allLt, `SpliceIndex.allLt_spec, `SpliceIndex.allNonpos,
    `SpliceIndex.and_left, `SpliceIndex.and_right, `SpliceIndex.anyLt, `SpliceIndex.anyLt_spec,
    `SpliceIndex.evl, `SpliceIndex.evl_add, `SpliceIndex.evl_congr_mul, `SpliceIndex.evl_mul,
    `SpliceIndex.evl_neg, `SpliceIndex.evl_nonpos, `SpliceIndex.evl_oneNeg,
    `SpliceIndex.evl_positives, `SpliceIndex.evl_sum, `SpliceIndex.evl_swap, `SpliceIndex.evl_unit,
    `SpliceIndex.evl_zeros, `SpliceIndex.ladd, `SpliceIndex.lat, `SpliceIndex.lmul,
    `SpliceIndex.lsum, `SpliceIndex.lunit, `SpliceIndex.mat, `SpliceIndex.negIn,
    `SpliceIndex.negIn_false, `SpliceIndex.oneNeg, `SpliceIndex.or_cases, `SpliceIndex.Cert.A,
    `SpliceIndex.Cert.C, `SpliceIndex.Cert.D, `SpliceIndex.Cert.N, `SpliceIndex.Cert.W,
    `SpliceIndex.Cert.a0, `SpliceIndex.Cert.act, `SpliceIndex.Cert.addFacts,
    `SpliceIndex.Cert.anchor, `SpliceIndex.Cert.anchors, `SpliceIndex.Cert.bound,
    `SpliceIndex.Cert.check, `SpliceIndex.Cert.checkPath, `SpliceIndex.Cert.checkShape,
    `SpliceIndex.Cert.checkSpan, `SpliceIndex.Cert.checkTag, `SpliceIndex.Cert.checkTree,
    `SpliceIndex.Cert.d, `SpliceIndex.Cert.drift, `SpliceIndex.Cert.edit, `SpliceIndex.Cert.factor,
    `SpliceIndex.Cert.form, `SpliceIndex.Cert.host, `SpliceIndex.Cert.isRelation,
    `SpliceIndex.Cert.k, `SpliceIndex.Cert.m, `SpliceIndex.Cert.mark, `SpliceIndex.Cert.mk,
    `SpliceIndex.Cert.n, `SpliceIndex.Cert.nth, `SpliceIndex.Cert.nthCert, `SpliceIndex.Cert.pin,
    `SpliceIndex.Cert.r0, `SpliceIndex.Cert.s, `SpliceIndex.Cert.spans, `SpliceIndex.Cert.step,
    `SpliceIndex.Cert.valid, `SpliceIndex.Cert.weight, `SpliceIndex.Cert.wform,
    `SpliceIndex.Cert.ws, `SpliceIndex.Tree.clash, `SpliceIndex.Tree.dead,
    `SpliceIndex.Tree.solved, `SpliceIndex.Tree.split, `SpliceIndex.Tree.brecOn.eq,
    `SpliceIndex.Tree.brecOn.go, `SpliceIndex.decide_and, `SpliceIndex.evl_only,
    `SpliceIndex.sumTo_only, `SpliceIndex.sumTo_split, `SpliceIndex.Cert.Marks,
    `SpliceIndex.Cert.Outcome, `SpliceIndex.Cert.R, `SpliceIndex.Cert.R_base,
    `SpliceIndex.Cert.Shape, `SpliceIndex.Cert.act_zero, `SpliceIndex.Cert.addFacts_sound,
    `SpliceIndex.Cert.allLt_intro, `SpliceIndex.Cert.bound_sound, `SpliceIndex.Cert.copies_fail,
    `SpliceIndex.Cert.copies_safe, `SpliceIndex.Cert.corridor, `SpliceIndex.Cert.env,
    `SpliceIndex.Cert.env_nonneg, `SpliceIndex.Cert.env_scale, `SpliceIndex.Cert.env_unit,
    `SpliceIndex.Cert.factor_pos, `SpliceIndex.Cert.form_eq, `SpliceIndex.Cert.index,
    `SpliceIndex.Cert.index_rational, `SpliceIndex.Cert.invisible_of_base,
    `SpliceIndex.Cert.mark_true, `SpliceIndex.Cert.mem_anchors, `SpliceIndex.Cert.out_copies,
    `SpliceIndex.Cert.pin_sound, `SpliceIndex.Cert.relation_eq, `SpliceIndex.Cert.row_eq,
    `SpliceIndex.Cert.scaled_copies, `SpliceIndex.Cert.shape_of_check,
    `SpliceIndex.Cert.spans_sound, `SpliceIndex.Cert.tag, `SpliceIndex.Cert.tag_value,
    `SpliceIndex.Cert.tree_sound, `SpliceIndex.Cert.u, `SpliceIndex.Cert.u_eq,
    `SpliceIndex.Cert.upper, `SpliceIndex.Cert.valid_sound, `SpliceIndex.Cert.wform_eq,
    `SpliceIndex.Cert.Shape.free, `SpliceIndex.Cert.Shape.mk, `SpliceIndex.Cert.Shape.other,
    `SpliceIndex.Cert.Shape.pivot, `SpliceIndex.Cert.Shape.rows, `SpliceIndex.Cert.Shape.tagged,
    `SpliceIndex.tripleTree, `SpliceIndex.tripleTreePart1, `SpliceIndex.tripleTreePart2,
    `SpliceIndex.tripleTreePart3, `SpliceIndex.tripleTreePart4, `SpliceIndex.biasedTriple,
    `SpliceIndex.point, `SpliceIndex.tripleC, `SpliceIndex.tripleCert,
    `SpliceIndex.tripleCert_anchors, `SpliceIndex.tripleCert_edit, `SpliceIndex.tripleCert_host,
    `SpliceIndex.tripleD, `SpliceIndex.tripleDrift, `SpliceIndex.tripleHost,
    `SpliceIndex.triplePlasmid, `SpliceIndex.tripleTree_checks, `SpliceIndex.tripleW,
    `SpliceIndex.triple_corridor, `SpliceIndex.triple_drift_first, `SpliceIndex.triple_drift_max,
    `SpliceIndex.triple_index, `SpliceIndex.triple_index_rational,
    `SpliceIndex.triple_no_zero_columns, `SpliceIndex.triple_no_zero_rows,
    `SpliceIndex.triple_safe, `SpliceIndex.triple_three_suffices,
    `SpliceIndex.triple_two_insufficient, `SpliceIndex.triple_unsafe,
    `SpliceIndex.halfPlaneThreeCert, `SpliceIndex.halfPlaneThreeTree,
    `SpliceIndex.halfPlaneThreeTreePart1, `SpliceIndex.halfPlaneThreeTreePart2,
    `SpliceIndex.halfPlaneThreeTreePart3, `SpliceIndex.halfPlaneThreeTreePart4,
    `SpliceIndex.halfPlaneTwoCert, `SpliceIndex.halfPlaneTwoTree, `SpliceIndex.interiorCert,
    `SpliceIndex.interiorTree, `SpliceIndex.interiorTreePart1, `SpliceIndex.squareCert,
    `SpliceIndex.squareTree, `SpliceIndex.squareTreePart1, `SpliceIndex.squareTreePart2,
    `SpliceIndex.squareTreePart3, `SpliceIndex.triangleCert, `SpliceIndex.triangleTree,
    `SpliceIndex.PlanarWitness, `SpliceIndex.RankOne, `SpliceIndex.fullReadout,
    `SpliceIndex.halfPlaneThreeTree_checks, `SpliceIndex.halfPlaneThree_witness,
    `SpliceIndex.halfPlaneTwoTree_checks, `SpliceIndex.halfPlaneTwo_witness,
    `SpliceIndex.interiorTree_checks, `SpliceIndex.interior_witness, `SpliceIndex.planar_witness,
    `SpliceIndex.squareTree_checks, `SpliceIndex.square_witness, `SpliceIndex.triangleTree_checks,
    `SpliceIndex.triangle_witness, `SpliceIndex.PlanarWitness.bad,
    `SpliceIndex.PlanarWitness.columns, `SpliceIndex.PlanarWitness.good,
    `SpliceIndex.PlanarWitness.mk, `SpliceIndex.PlanarWitness.rank_one,
    `SpliceIndex.PlanarWitness.rational, `SpliceIndex.PlanarWitness.rows,
    `SpliceIndex.PlanarWitness.scaled, `SpliceIndex.JointEdit, `SpliceIndex.JointInfinite,
    `SpliceIndex.JointSafe, `SpliceIndex.JointSuffices, `SpliceIndex.SafeWithin,
    `SpliceIndex.SufficesWithin, `SpliceIndex.colPair, `SpliceIndex.exchange_after,
    `SpliceIndex.exchange_before, `SpliceIndex.fivePointHost, `SpliceIndex.fivePoints,
    `SpliceIndex.five_out, `SpliceIndex.five_points_do_not_span,
    `SpliceIndex.five_points_index_one, `SpliceIndex.jointOut, `SpliceIndex.jointOut_two,
    `SpliceIndex.joint_edits_infinite, `SpliceIndex.joint_exchange,
    `SpliceIndex.joint_infinite_of_zero, `SpliceIndex.joint_of_weights, `SpliceIndex.planePoint,
    `SpliceIndex.planeVector, `SpliceIndex.pre_copies, `SpliceIndex.rowPair,
    `SpliceIndex.rowPair_dot, `SpliceIndex.safe_weights_not_unique, `SpliceIndex.slackEdit,
    `SpliceIndex.slackHost, `SpliceIndex.smallStep, `SpliceIndex.tolerance_destroys_finite_order,
    `SpliceIndex.triangleAnchors, `SpliceIndex.unitAnchor, `SpliceIndex.unitHost,
    `SpliceIndex.unit_drift, `SpliceIndex.unit_host_exact_index, `SpliceIndex.unit_out,
    `SpliceIndex.Host.scaleBoth, `SpliceIndex.JointEdit.mk, `SpliceIndex.JointEdit.readout,
    `SpliceIndex.JointEdit.weights]

/-- Inductive types that no headline theorem mentions. -/
def inductivePairs : List (Name × Name) := 
  [(`SpliceIndex.Tree, ``Exp_Tree), (`SpliceIndex.Cert.Shape, ``Exp_Cert_Shape)]

/-- Every instance of the library, its restatement and its priority. -/
def instancePins : List (Name × Name × Nat) :=
  [(`SpliceIndex.instDecidableKer, ``Exp_instDecidableKer, 1000)]

def libraryConstantCount : Nat := 1286
def libraryFingerprint : UInt64 := 15308003114839992117

/-- Names the compiler adds to a declaration. -/
def generatedSuffixes : List String :=
  ["rec", "recOn", "casesOn", "noConfusion", "noConfusionType", "below", "brecOn", "ctorIdx",
    "ctorElim", "ctorElimType", "elim", "injEq", "inj", "sizeOf_spec"]

def isGenerated : Name → Bool
  | .str _ s => generatedSuffixes.contains s || s.startsWith "match_" || s.startsWith "eq_"
  | _ => true

/-- Helpers of pattern matching and recursion. They are unfolded before comparison. -/
def isHelper : Name → Bool
  | .str _ s => s.startsWith "match_" || s == "_f" || s.startsWith "_proof_" || s.startsWith "_aux_"
  | _ => false

def unfoldHelper (env : Environment) (e : Expr) : Expr :=
  match e with
  | .const n ls =>
    if isHelper n then
      match env.find? n with
      | some i => match i.value? (allowOpaque := true) with
        | some v => v.instantiateLevelParams i.levelParams ls
        | none => e
      | none => e
    else e
  | _ => e

/-- Structural equality of terms, up to the names in `same` and unfolded helpers. Binder names are
ignored. Binder kinds are not. -/
def eqExprStrict (env : Environment) (same : List (Name × Name)) : Nat → Expr → Expr → Bool
  | 0, _, _ => false
  | k+1, .mdata _ a, b => eqExprStrict env same k a b
  | k+1, a, .mdata _ b => eqExprStrict env same k a b
  | k+1, a, b =>
    let a' := unfoldHelper env a
    let b' := unfoldHelper env b
    if a' != a || b' != b then eqExprStrict env same k a' b' else
    match a, b with
    | .bvar i, .bvar j => i == j
    | .sort u, .sort v => u == v
    | .const n us, .const m vs => (n == m || same.contains (n, m)) && us == vs
    | .app f x, .app g y => eqExprStrict env same k f g && eqExprStrict env same k x y
    | .lam _ t x i, .lam _ s y j =>
      i == j && eqExprStrict env same k t s && eqExprStrict env same k x y
    | .forallE _ t x i, .forallE _ s y j =>
      i == j && eqExprStrict env same k t s && eqExprStrict env same k x y
    | .letE _ t v x i, .letE _ s w y j =>
      i == j && eqExprStrict env same k t s && eqExprStrict env same k v w &&
        eqExprStrict env same k x y
    | .lit x, .lit y => x == y
    | .proj n i x, .proj m j y =>
      (n == m || same.contains (n, m)) && i == j && eqExprStrict env same k x y
    | _, _ => false

/-- The exact text form of `VerifyAxioms.lean`: one import, then one command per line. -/
def parseTargets (text : String) : Except String (List Name) := do
  let lines := (text.splitOn "\n").filter (fun l => l != "")
  match lines with
  | [] => throw "VerifyAxioms.lean is empty"
  | first :: rest =>
    if first != "import SpliceIndexSpectrum" then throw s!"unexpected first line: {first}"
    let mut out : List Name := []
    for l in rest do
      match l.splitOn " " with
      | ["#print", "axioms", n] =>
        if n == "" || !n.toList.all (fun c => c.isAlphanum || c == '.' || c == '_' || c == '\'') then
          throw s!"unexpected target: {l}"
        if out.contains n.toName then throw s!"duplicate target: {n}"
        out := n.toName :: out
      | _ => throw s!"unexpected line: {l}"
    return out.reverse

/-- The reducibility hint that the kernel stores with a definition, as text. -/
def hintText : ReducibilityHints → String
  | .opaque => "opaque"
  | .abbrev => "abbrev"
  | .regular height => s!"regular {height}"

run_cmd Elab.Command.liftCoreM do
  let env ← getEnv
  let fuel := 100000
  let need (b : Bool) (msg : String) : CoreM Unit := unless b do throwError msg
  -- structures
  for (got, exp) in structPairs do
    let some (.inductInfo i) := env.find? got | throwError "missing structure {got}"
    let some (.inductInfo j) := env.find? exp | throwError "missing restatement {exp}"
    need (i.levelParams == j.levelParams && i.numParams == j.numParams && i.numIndices == j.numIndices &&
      i.isRec == j.isRec && eqExprStrict env [(got, exp)] fuel i.type j.type) s!"structure differs: {got}"
    let [c] := i.ctors | throwError "unexpected constructors: {got}"
    let [d] := j.ctors | throwError "unexpected constructors: {exp}"
    let some (.ctorInfo ci) := env.find? c | throwError "missing constructor {c}"
    let some (.ctorInfo di) := env.find? d | throwError "missing constructor {d}"
    need (ci.numFields == di.numFields && eqExprStrict env [(got, exp)] fuel ci.type di.type)
      s!"constructor differs: {got}"
    need (getStructureFields env got == getStructureFields env exp) s!"field names differ: {got}"
  -- other inductive types, constructor by constructor
  for (got, exp) in inductivePairs do
    let some (.inductInfo i) := env.find? got | throwError "missing inductive type {got}"
    let some (.inductInfo j) := env.find? exp | throwError "missing restatement {exp}"
    need (i.levelParams == j.levelParams && i.numParams == j.numParams && i.numIndices == j.numIndices &&
      i.isRec == j.isRec && eqExprStrict env [(got, exp)] fuel i.type j.type &&
      i.ctors.map (·.replacePrefix got .anonymous) == j.ctors.map (·.replacePrefix exp .anonymous))
      s!"inductive type differs: {got}"
    for (c, d) in i.ctors.zip j.ctors do
      let some (.ctorInfo ci) := env.find? c | throwError "missing constructor {c}"
      let some (.ctorInfo di) := env.find? d | throwError "missing constructor {d}"
      need (ci.cidx == di.cidx && ci.numFields == di.numFields &&
        eqExprStrict env [(got, exp)] fuel ci.type di.type) s!"constructor differs: {c}"
  -- definitions
  for (got, exp) in defPairs ++ instancePins.map (fun (g, e, _) => (g, e)) do
    let some (.defnInfo i) := env.find? got | throwError "missing definition {got}"
    let some (.defnInfo j) := env.find? exp | throwError "missing restatement {exp}"
    need (i.levelParams == j.levelParams && eqExprStrict env [(got, exp)] fuel i.type j.type &&
      eqExprStrict env [(got, exp)] fuel i.value j.value) s!"definition differs: {got}"
  -- theorems
  for (got, exp) in theoremPairs do
    let some (.thmInfo i) := env.find? got | throwError "missing theorem {got}"
    let some (.defnInfo j) := env.find? exp | throwError "missing restatement {exp}"
    need (i.levelParams == j.levelParams && eqExprStrict env [] fuel i.type j.value)
      s!"theorem differs: {got}"
  -- inventory, axioms, fingerprint
  let mut library : NameSet := {}
  let mut all : Array Name := #[]
  let mut isPublic : List Name := []
  let present := env.header.moduleNames.toList.filter (fun m => (`SpliceIndexSpectrum).isPrefixOf m)
  need (present.all libraryModules.contains && libraryModules.all present.contains) "module list differs"
  for m in env.header.moduleNames, d in env.header.moduleData do
    if libraryModules.contains m then
      for n in d.constNames do
        library := library.insert n
        all := all.push n
        if !n.isInternalDetail && !isGenerated n then isPublic := n :: isPublic
  need (all.size == libraryConstantCount) s!"constant count is {all.size}"
  let mut h : UInt64 := 7
  for n in all.qsort Name.lt do
    let some i := env.find? n | throwError "missing constant {n}"
    if i matches .axiomInfo _ then throwError "axiom in the library: {n}"
    if i matches .opaqueInfo _ then throwError "opaque constant in the library: {n}"
    if n != `SpliceIndex.Tree.ctorIdx then
      need (Compiler.getImplementedBy? env n).isNone s!"replaced at run time: {n}"
    need (!isExtern env n) s!"extern constant in the library: {n}"
    if i matches .inductInfo _ then
      need ((structPairs ++ inductivePairs).any (fun (s, _) => s == n)) s!"inductive type not restated: {n}"
    if i.isUnsafe || i.isPartial then
      -- the compiler adds such copies of a safe definition for running it, never for proofs
      let copy := n == `SpliceIndex.Tree.ctorIdx._impl || n matches .str _ "_unsafe_rec"
      let ok := match env.find? n.getPrefix with
        | some (.defnInfo d) => copy && library.contains n.getPrefix && d.safety == .safe && d.type == i.type
        | _ => false
      need ok s!"unsafe or partial constant: {n}"
    for a in ← collectAxioms n do
      need (a == `propext || a == `Quot.sound) s!"axiom {a} used by {n}"
    h := mixHash h (mixHash (hash n.toString) (hash i.type))
    h := mixHash h (hash (getReducibilityStatusCore env n).toAttrString)
    if let .defnInfo d := i then h := mixHash h (mixHash (hash d.value) (hash (hintText d.hints)))
  need (h == libraryFingerprint) s!"fingerprint is {h}"
  -- default instances: none registered by a library module, and none that names a library constant
  for m in env.header.moduleNames, k in [0:env.header.moduleNames.size] do
    if libraryModules.contains m then
      for e in Meta.defaultInstanceExtension.getModuleEntries env k do
        throwError "default instance in the library: {e.instanceName}"
  for (_, entries) in (Meta.defaultInstanceExtension.getState env).defaultInstances do
    for (n, _) in entries do
      need (!library.contains n) s!"library constant is a default instance: {n}"
  let instances := (Meta.instanceExtension.getState env).instanceNames
  let mut found : List (Name × Nat) := []
  for n in all do
    if let some e := instances.find? n then
      -- `_sizeOf_inst` comes with every inductive type
      if n matches .str _ "_sizeOf_inst" then
        need (e.priority == 1000 && (structPairs ++ inductivePairs).any (fun (s, _) => s == n.getPrefix))
          s!"unexpected size instance: {n}"
      else found := (n, e.priority) :: found
  need (found.length == instancePins.length &&
    instancePins.all (fun (g, _, k) => found.contains (g, k))) s!"instances or priorities differ: {found}"
  for n in lockNames do
    let some (.thmInfo _) := env.find? n | throwError "missing lock {n}"
    for a in ← collectAxioms n do
      need (a == `propext || a == `Quot.sound) s!"axiom {a} used by {n}"
  -- nothing below a headline theorem is left out
  let mut work : List Name := []
  for (n, _) in theoremPairs do
    let some i := env.find? n | throwError "missing theorem {n}"
    work := i.type.getUsedConstants.toList ++ work
  let mut seen : NameSet := {}
  let mut reached : List Name := []
  repeat
    let c :: rest := work | break
    work := rest
    if seen.contains c || !library.contains c then continue
    seen := seen.insert c
    let some i := env.find? c | throwError "missing constant {c}"
    match i with
    | .thmInfo _ => pure ()
    | .defnInfo d =>
      let field := match env.getProjectionFnInfo? c with
        | some p => structPairs.any (fun (s, _) => s == p.ctorName.getPrefix)
        | none => false
      need (field || isHelper c || defPairs.any (fun (g, _) => g == c)) s!"definition not restated: {c}"
      reached := c :: reached
      work := d.type.getUsedConstants.toList ++ d.value.getUsedConstants.toList ++ work
    | .inductInfo d =>
      need (structPairs.any (fun (s, _) => s == c)) s!"structure not restated: {c}"
      reached := c :: reached
      work := d.type.getUsedConstants.toList ++ d.ctors ++ work
    | .ctorInfo d => work := d.type.getUsedConstants.toList ++ work
    | _ => throwError "unexpected constant {c}"
  for (n, _) in structPairs ++ defPairs do
    need (reached.contains n) s!"restated but not used by a headline theorem: {n}"
  -- public declarations and VerifyAxioms.lean, both directions
  need (publicDeclarations.eraseDups.length == publicDeclarations.length) "duplicate public declaration"
  for n in isPublic do need (publicDeclarations.contains n) s!"public declaration not listed: {n}"
  for n in publicDeclarations do need (isPublic.contains n) s!"listed but not public: {n}"
  match parseTargets (← IO.FS.readFile "VerifyAxioms.lean") with
  | .error e => throwError e
  | .ok targets =>
    for n in targets do need (publicDeclarations.contains n) s!"extra target in VerifyAxioms.lean: {n}"
    for n in publicDeclarations do need (targets.contains n) s!"missing in VerifyAxioms.lean: {n}"
    need (targets == publicDeclarations) "VerifyAxioms.lean lists the targets in another order"
  logInfo m!"CheckSignatures OK: {all.size} constants, {publicDeclarations.length} public declarations, \
    {theoremPairs.length} headline theorems, {defPairs.length} definitions, \
    {structPairs.length + inductivePairs.length} inductive types, {instancePins.length} instance, \
    {lockNames.length} concrete values"

end SpliceIndex.Audit

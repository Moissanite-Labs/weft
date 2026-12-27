import SpliceIndexSpectrum.CertificateSound
import SpliceIndexSpectrum.TripleTree
/-!
The biased host on the points `0, 1, 2` of the line: 19 hidden rows, 13 outputs, exact index `3`.
Anchors are augmented as `(x, 1)`. The upper bound comes from the exclusion tree in `TripleTree`.
-/
namespace SpliceIndex

/-- Hidden weights: slope and bias of each row. -/
def tripleW : List (List Int) := [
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

/-- The repeated edit. -/
def tripleD : List (List Int) := [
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

/-- Frozen readout. -/
def tripleC : List (List Int) := [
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

def tripleHost : Host := { d := 2, n := 19, m := 13, W := mat tripleW, C := mat tripleC }
def triplePlasmid : Edit := mat tripleD

/-- The point `x` of the line with the bias coordinate `1`. -/
def point (x : Int) : Anchor
  | 0 => x
  | 1 => 1
  | _ => 0

/-- The affinely dependent anchors `0, 1, 2`. -/
def biasedTriple : List Anchor := [point 0, point 1, point 2]

def tripleCert : Cert where
  d := 2
  s := 3
  n := 19
  k := 6
  m := 13
  N := 2
  A := [[0, 1], [1, 1], [2, 1]]
  W := tripleW
  D := tripleD
  C := tripleC
  ws := [[1, -2, 1], [-1, 2, -1], [1, 0, 0], [-1, 0, 0], [0, 0, 1], [0, 0, -1], [0, 1, 0]]
  r0 := 2
  a0 := 0

theorem tripleCert_host : tripleCert.host = tripleHost := rfl
theorem tripleCert_edit : tripleCert.edit = triplePlasmid := rfl

theorem tripleCert_anchors : tripleCert.anchors = biasedTriple := by
  have e : ∀ (x : Int) (a : Nat), mat [[0, 1], [1, 1], [2, 1]] a = lat [x, 1] →
      tripleCert.anchor a = point x := by
    intro x a h
    funext i
    show mat [[0, 1], [1, 1], [2, 1]] a i = _
    rw [h]
    match i with
    | 0 => rfl
    | 1 => rfl
    | _+2 => rfl
  show [tripleCert.anchor 0, tripleCert.anchor 1, tripleCert.anchor 2] = _
  rw [e 0 0 rfl, e 1 1 rfl, e 2 2 rfl]
  rfl

/-- The kernel evaluates the whole exclusion tree. -/
theorem tripleTree_checks : tripleCert.check tripleTree = true := by decide +kernel

theorem triple_no_zero_columns : NoZeroColumns tripleHost := by
  show ∀ r, r < 19 → ∃ j, j < 13 ∧ mat tripleC j r ≠ 0
  decide +kernel

theorem triple_no_zero_rows : NoZeroRows tripleHost := by
  show ∀ j, j < 13 → ∃ r, r < 19 ∧ mat tripleC j r ≠ 0
  decide +kernel

/-- Drift of output `j` at the point `x` after `t` copies. -/
def tripleDrift (t j : Nat) (x : Int) : Int :=
  out tripleHost (total (List.replicate t triplePlasmid)) (point x) j -
    out tripleHost noEdit (point x) j

/-- Zero, one and two copies change no output. -/
theorem triple_safe (t : Nat) (ht : t ≤ 2) :
    Safe tripleHost biasedTriple (List.replicate t triplePlasmid) := by
  rw [← tripleCert_anchors]
  exact tripleCert.copies_safe (and_right (and_left tripleTree_checks)) t ht

/-- Three copies move output `0` at the point `0` by `600`. -/
theorem triple_drift_first : tripleDrift 3 0 0 = 600 := by decide +kernel

/-- The largest absolute drift of three copies is `888`. -/
theorem triple_drift_max :
    (∀ j, j < 13 → ∀ x : Fin 3, (tripleDrift 3 j x.val).natAbs ≤ 888) ∧
      ∃ j, j < 13 ∧ ∃ x : Fin 3, (tripleDrift 3 j x.val).natAbs = 888 :=
  ⟨by decide +kernel, by decide +kernel⟩

theorem triple_unsafe : ¬ Safe tripleHost biasedTriple (List.replicate 3 triplePlasmid) := by
  intro h
  have := h (point 0) (List.mem_cons_self) 0 (by decide)
  have d := triple_drift_first
  unfold tripleDrift at d
  rw [this, Int.sub_self] at d
  exact absurd d (by decide)

/-- Checking single edits and pairs is not enough. -/
theorem triple_two_insufficient : ¬ Suffices tripleHost biasedTriple 2 :=
  not_suffices_of_copies tripleHost biasedTriple triplePlasmid 2 triple_safe triple_unsafe 2
    (Nat.lt_succ_self 2)

/-- **Exact index `3`** at every positive integer scale. -/
theorem triple_index (q : Int) (hq : 0 < q) : HasIndex (tripleHost.scale q) biasedTriple 3 := by
  rw [← tripleCert_anchors]; exact tripleCert.index tripleTree tripleTree_checks q hq

/-- Checking triples is enough. -/
theorem triple_three_suffices : Suffices tripleHost biasedTriple 3 := by
  have h := (triple_index 1 Int.one_pos).2.1
  have e : tripleHost.scale 1 = tripleHost := by
    show Host.mk 2 19 13 _ _ = Host.mk 2 19 13 _ _
    congr 1
    funext r i; exact Int.one_mul _
  rw [e] at h; exact h

/-- **Exact index `3`** against all rational edits. -/
theorem triple_index_rational : HasIndexQ tripleHost biasedTriple 3 := by
  rw [← tripleCert_anchors]; exact tripleCert.index_rational tripleTree tripleTree_checks

/-- The corridor law on the biased host. -/
theorem triple_corridor (b : Nat) (hb : 1 ≤ b) (q : Int) (hq : 0 < q) :
    HasRestrictedIndex (tripleHost.scale q) biasedTriple b (min b 3) := by
  rw [← tripleCert_anchors]; exact tripleCert.corridor tripleTree tripleTree_checks q hq b hb

end SpliceIndex

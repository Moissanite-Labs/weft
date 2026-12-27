import SpliceIndexSpectrum.CertificateSound
import SpliceIndexSpectrum.PlanarTrees
/-!
Planar hosts. In each case the minimal failure repeats one edit of rank one, and the exclusion tree
proves the exact index against all rational edits.
-/
namespace SpliceIndex

/-- Every row of the edit is a multiple of one input direction. -/
def RankOne (c : Cert) (v : List Int) (t : List Int) : Bool :=
  allLt c.n (fun r => allLt c.d (fun i => decide (c.edit r i = lat t r * lat v i)))

/-- What a checked planar host gives: exact index `h` at every scale and over the rationals, one
rank-one edit whose `h` copies form a minimal failure, and a readout with no zero row or column. -/
structure PlanarWitness (c : Cert) (h : Nat) (v t : List Int) : Prop where
  scaled : ∀ q : Int, 0 < q → HasIndex (c.host.scale q) c.anchors h
  rational : HasIndexQ c.host c.anchors h
  good : ∀ k, k < h → Safe c.host c.anchors (List.replicate k c.edit)
  bad : ¬ Safe c.host c.anchors (List.replicate h c.edit)
  rank_one : ∀ r, r < c.n → ∀ i, i < c.d → c.edit r i = lat t r * lat v i
  columns : NoZeroColumns c.host
  rows : NoZeroRows c.host

def fullReadout (c : Cert) : Bool :=
  allLt c.n (fun r => anyLt c.m (fun j => decide (mat c.C j r ≠ 0))) &&
    allLt c.m (fun j => anyLt c.n (fun r => decide (mat c.C j r ≠ 0)))

theorem planar_witness (c : Cert) (T : Tree) (v t : List Int) (h : c.check T = true)
    (hr : RankOne c v t = true) (hc : fullReadout c = true) : PlanarWitness c (c.N + 1) v t where
  scaled := fun q hq => c.index T h q hq
  rational := c.index_rational T h
  good := fun k hk => c.copies_safe (and_right (and_left h)) k (Nat.le_of_lt_succ hk)
  bad := c.copies_fail (and_right (and_left h))
  rank_one := fun r hr' i hi => of_decide_eq_true (allLt_spec (allLt_spec hr r hr') i hi)
  columns := fun r hr => by
    rcases anyLt_spec (allLt_spec (and_left hc) r hr) with ⟨j, hj, e⟩
    exact ⟨j, hj, of_decide_eq_true e⟩
  rows := fun j hj => by
    rcases anyLt_spec (allLt_spec (and_right hc) j hj) with ⟨r, hr, e⟩
    exact ⟨r, hr, of_decide_eq_true e⟩

theorem halfPlaneTwoTree_checks : halfPlaneTwoCert.check halfPlaneTwoTree = true := by decide +kernel

/-- The rays `e1, -e1, e2, e1 + e2` fill a closed half-plane. Index `2`. -/
theorem halfPlaneTwo_witness : PlanarWitness halfPlaneTwoCert 2 [1, 0]
    [-1, 1, -2, -3, 4, -3] :=
  planar_witness halfPlaneTwoCert halfPlaneTwoTree _ _ halfPlaneTwoTree_checks (by decide +kernel) (by decide +kernel)

theorem halfPlaneThreeTree_checks : halfPlaneThreeCert.check halfPlaneThreeTree = true := by decide +kernel

/-- The same closed half-plane, index `3`. -/
theorem halfPlaneThree_witness : PlanarWitness halfPlaneThreeCert 3 [1, 0]
    [-1, -1, 1, -1, -1, -1, 1, -1, 1, -1, -1, 1, -1, 1, -3, -2, -2, -3, -4, -3, -3, 4] :=
  planar_witness halfPlaneThreeCert halfPlaneThreeTree _ _ halfPlaneThreeTree_checks (by decide +kernel) (by decide +kernel)

theorem triangleTree_checks : triangleCert.check triangleTree = true := by decide +kernel

/-- The positive triangle `e1, e2, -e1-e2`. Index `2`. -/
theorem triangle_witness : PlanarWitness triangleCert 2 [1, 2]
    [1, 1, 4, 3, -4, -3, -4, 4, -3, -4, 3] :=
  planar_witness triangleCert triangleTree _ _ triangleTree_checks (by decide +kernel) (by decide +kernel)

theorem squareTree_checks : squareCert.check squareTree = true := by decide +kernel

/-- The four corners of the unit square, with bias. Two points face two points across a
crossing of segments. Index `2`. -/
theorem square_witness : PlanarWitness squareCert 2 [2, 8, 1]
    [-1, -1, 1, 1, -1, 1, -1, -1, -1, 1, 1, -1, -1, -1, 1, -1] :=
  planar_witness squareCert squareTree _ _ squareTree_checks (by decide +kernel) (by decide +kernel)

theorem interiorTree_checks : interiorCert.check interiorTree = true := by decide +kernel

/-- The triangle `(0,0), (3,0), (0,3)` and its interior point `(1,1)`, with bias. Index `2`. -/
theorem interior_witness : PlanarWitness interiorCert 2 [1, 3, 1]
    [-1, -1, -1, 1, 1, 1, -1, -1, -1, 1, 1, -1, -1, 1, -1, -2, 3] :=
  planar_witness interiorCert interiorTree _ _ interiorTree_checks (by decide +kernel) (by decide +kernel)

end SpliceIndex

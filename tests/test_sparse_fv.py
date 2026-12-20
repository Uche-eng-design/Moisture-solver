import unittest

import numpy as np

from foundry_app.sparse_fv import solve_backward_euler_diffusion


class SparseFiniteVolumeTests(unittest.TestCase):
    def test_two_cell_internal_face_conserves_stored_quantity(self):
        old = np.array([1.0, 0.0])
        result = solve_backward_euler_diffusion(
            old, np.ones(2), [0], [1], [3.0], [], [], [], 0.5)
        self.assertAlmostEqual(float(np.sum(result)), float(np.sum(old)), places=10)
        self.assertGreater(result[0], result[1])
        self.assertGreaterEqual(float(np.min(result)), 0.0)

    def test_boundary_reservoir_drives_state_without_overshoot(self):
        result = solve_backward_euler_diffusion(
            [0.0, 0.0], [1.0, 1.0], [0], [1], [1.0], [0], [4.0], [10.0], 0.2)
        self.assertTrue(np.all(np.isfinite(result)))
        self.assertGreater(result[0], result[1])
        self.assertLessEqual(float(np.max(result)), 10.0)
        self.assertGreaterEqual(float(np.min(result)), 0.0)

    def test_rejects_nonphysical_matrix_data(self):
        with self.assertRaises(ValueError):
            solve_backward_euler_diffusion([0.0], [0.0], [], [], [], [], [], [], 1.0)


if __name__ == "__main__":
    unittest.main()

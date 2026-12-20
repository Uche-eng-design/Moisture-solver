from __future__ import annotations

import unittest

import numpy as np

from foundry_app.richards_flow_3d import (
    RichardsGrid3DConfig,
    simulate_richards_grid_3d,
)


class RichardsGrid3DTests(unittest.TestCase):
    def config(self):
        return RichardsGrid3DConfig(
            length_x_m=0.04, length_y_m=0.04, length_z_m=0.04,
            cells_x=4, cells_y=4, cells_z=4,
            porosity=0.38, residual_water_content=0.04,
            van_genuchten_alpha_per_m=2.0, van_genuchten_n=1.8,
            saturated_hydraulic_conductivity_xyz_m_s=(1e-7, 1e-7, 1e-7),
            max_time_step_s=0.05,
        )

    def test_hydrostatic_total_head_is_stationary(self):
        config = self.config()
        dz = config.length_z_m / config.cells_z
        z = (np.arange(config.cells_z) + 0.5) * dz
        # h + z is constant; pressure head increases toward the bottom.
        total_head = -0.01
        pressure_head = total_head - z
        m = 1.0 - 1.0 / config.van_genuchten_n
        effective = (1.0 + (config.van_genuchten_alpha_per_m
                            * np.maximum(0.0, -pressure_head)) ** config.van_genuchten_n) ** (-m)
        theta_z = config.residual_water_content + (config.porosity - config.residual_water_content) * effective
        initial = np.broadcast_to(theta_z[:, None, None], config.shape).copy()
        result = simulate_richards_grid_3d([0.0, 0.2], initial, config)
        np.testing.assert_allclose(result.volumetric_water_content[1], initial, atol=2e-8)
        np.testing.assert_allclose(result.water_balance_error_m3, 0.0, atol=1e-13)

    def test_lateral_redistribution_closes_water_balance(self):
        config = self.config()
        initial = np.full(config.shape, 0.12)
        initial[:, :, :2] = 0.30
        result = simulate_richards_grid_3d([0.0, 0.2], initial, config)
        final = result.volumetric_water_content[-1]
        self.assertGreater(float(np.mean(final[:, :, 2:])), 0.12)
        self.assertLess(float(np.mean(final[:, :, :2])), 0.30)
        np.testing.assert_allclose(result.water_balance_error_m3, 0.0, atol=1e-12)

    def test_masked_cavity_has_no_liquid_state(self):
        config = self.config()
        initial = np.full(config.shape, 0.2)
        mask = np.ones(config.shape, dtype=bool)
        mask[:, 1:3, 1:3] = False
        result = simulate_richards_grid_3d([0.0, 0.1], initial, config, sand_mask=mask)
        self.assertTrue(np.all(np.isnan(result.volumetric_water_content[:, ~mask])))
        self.assertEqual(result.sand_mask.sum(), mask.sum())

    def test_rejects_initial_saturation_above_porosity(self):
        config = self.config()
        initial = np.full(config.shape, config.porosity + 0.01)
        with self.assertRaisesRegex(ValueError, "between residual content and porosity"):
            simulate_richards_grid_3d([0.0, 0.1], initial, config)


if __name__ == "__main__":
    unittest.main()

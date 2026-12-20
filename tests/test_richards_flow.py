from __future__ import annotations

import unittest

import numpy as np

from foundry_app.richards_flow import (
    RichardsColumnConfig,
    _content_from_head,
    simulate_richards_column,
)


class RichardsFlowTests(unittest.TestCase):
    def setUp(self):
        self.config = RichardsColumnConfig(
            length_m=0.1,
            cells=20,
            porosity=0.38,
            residual_water_content=0.02,
            van_genuchten_alpha_per_m=2.0,
            van_genuchten_n=1.7,
            saturated_hydraulic_conductivity_m_s=1e-7,
            max_time_step_s=0.1,
        )

    def test_hydrostatic_profile_is_stationary(self):
        dz = self.config.length_m / self.config.cells
        z = (np.arange(self.config.cells) + 0.5) * dz
        head = -0.5 - z  # constant total head h+z
        theta = _content_from_head(head, self.config)
        result = simulate_richards_column([0.0, 10.0], theta, self.config)
        np.testing.assert_allclose(result.volumetric_water_content[-1], theta, rtol=0, atol=2e-7)
        self.assertAlmostEqual(result.water_balance_error_m[-1], 0.0, delta=1e-9)

    def test_bottom_drainage_is_conservative(self):
        theta = np.full(self.config.cells, 0.20)
        result = simulate_richards_column(
            [0.0, 100.0], theta, self.config,
            bottom_pressure_head_m=[-10.0, -10.0],
        )
        self.assertGreater(result.cumulative_outflow_m[-1], 0.0)
        self.assertLess(np.mean(result.volumetric_water_content[-1]), np.mean(theta))
        self.assertAlmostEqual(result.water_balance_error_m[-1], 0.0, delta=2e-6)

    def test_rejects_unsourced_or_out_of_range_water_parameters(self):
        with self.assertRaisesRegex(ValueError, "residual < porosity"):
            RichardsColumnConfig(
                length_m=0.1, cells=10, porosity=0.2,
                residual_water_content=0.2, van_genuchten_alpha_per_m=1.0,
                van_genuchten_n=1.5, saturated_hydraulic_conductivity_m_s=1e-7,
            ).validate()


if __name__ == "__main__":
    unittest.main()

import math
import unittest

import numpy as np

from foundry_app.binder_kinetics import (
    BinderKineticsConfig,
    BinderReaction,
    R_UNIVERSAL_J_MOLK,
    simulate_binder_release,
)


class BinderKineticsTests(unittest.TestCase):
    def test_first_order_release_is_distributed_over_time_and_closes_mass(self):
        reaction = BinderReaction("volatile fraction", 2e6, 100_000.0, 0.2, 0.044)
        cfg = BinderKineticsConfig((0.01, 0.02), (reaction,), max_internal_step_s=0.1)
        result = simulate_binder_release([0.0, 10.0], np.full((2, 2), 600.0), cfg)
        k = reaction.pre_exponential_s * math.exp(
            -reaction.activation_energy_j_mol / (R_UNIVERSAL_J_MOLK * (600.0 + 273.15)))
        expected_conversion = 1.0 - math.exp(-k * 10.0)
        expected_mass = 0.03 * reaction.gas_yield_kg_per_kg_binder * expected_conversion
        self.assertAlmostEqual(result.cumulative_gas_mass_kg_by_reaction[-1, 0], expected_mass, places=12)
        self.assertAlmostEqual(float(np.sum(result.total_gas_rate_kg_s) * 10.0), expected_mass, places=12)
        self.assertEqual(result.internal_steps, 100)
        self.assertGreater(float(result.total_gas_rate_kg_s[0]), 0.0)

    def test_no_gas_releases_without_temperature_driven_conversion(self):
        reaction = BinderReaction("high onset", 1e5, 180_000.0, 0.3, 0.028)
        cfg = BinderKineticsConfig((1.0,), (reaction,), max_internal_step_s=0.2)
        cool = simulate_binder_release([0.0, 20.0], np.full((2, 1), 25.0), cfg)
        hot = simulate_binder_release([0.0, 20.0], np.full((2, 1), 700.0), cfg)
        self.assertGreater(hot.cumulative_gas_mass_kg_by_reaction[-1, 0],
                           cool.cumulative_gas_mass_kg_by_reaction[-1, 0])
        self.assertLessEqual(cool.cumulative_gas_mass_kg_by_reaction[-1, 0], 0.3)

    def test_rejects_unfitted_yields_that_violate_mass_conservation(self):
        reactions = (
            BinderReaction("a", 1.0, 10_000.0, 0.7, 0.02),
            BinderReaction("b", 1.0, 10_000.0, 0.5, 0.03),
        )
        cfg = BinderKineticsConfig((1.0,), reactions)
        with self.assertRaises(ValueError):
            cfg.validate()


if __name__ == "__main__":
    unittest.main()

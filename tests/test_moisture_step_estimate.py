import unittest

from foundry_app.moisture_solver_1d import (
    MoistureColumnConfig,
    estimate_moisture_column_steps,
    simulate_moisture_column,
)


def sample_config(**changes):
    values = dict(
        thickness_m=0.02,
        cell_count=8,
        dry_bulk_density_kg_m3=1550.0,
        sand_cp_j_kgk=900.0,
        sand_k_w_mk=0.5,
        porosity=0.35,
        intrinsic_permeability_m2=0.0,
        initial_moisture_kg_per_kg_dry_sand=0.0,
        initial_temperature_c=25.0,
        ambient_temperature_c=25.0,
        ambient_relative_humidity=0.5,
        contact_heat_transfer_w_m2k=100.0,
        outside_heat_transfer_w_m2k=10.0,
        max_time_step_s=0.01,
    )
    values.update(changes)
    return MoistureColumnConfig(**values)


class StepEstimateTests(unittest.TestCase):
    def test_estimate_accounts_for_each_boundary_interval(self):
        config = sample_config()
        count, dt_limit = estimate_moisture_column_steps([0.0, 0.025, 0.05], config)
        self.assertGreater(count, 0)
        self.assertGreater(dt_limit, 0)
        self.assertGreaterEqual(count, 5)

    def test_estimate_matches_minimum_accepted_steps_for_zero_water_case(self):
        config = sample_config()
        times = [0.0, 0.01]
        estimate, _ = estimate_moisture_column_steps(times, config)
        result = simulate_moisture_column(times, [25.0, 30.0], config)
        self.assertGreaterEqual(result.internal_steps, estimate)

    def test_rejects_non_monotonic_or_non_finite_times(self):
        config = sample_config()
        with self.assertRaises(ValueError):
            estimate_moisture_column_steps([0.0, 1.0, 1.0], config)
        with self.assertRaises(ValueError):
            estimate_moisture_column_steps([0.0, float("nan")], config)


if __name__ == "__main__":
    unittest.main()

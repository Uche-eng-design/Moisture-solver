import unittest

from foundry_app.moisture_solver_1d import (
    MoistureColumnConfig,
    _solve_tridiagonal,
    estimate_moisture_column_steps,
    simulate_moisture_column,
)


def config(**changes):
    values = dict(
        thickness_m=0.1,
        cell_count=20,
        dry_bulk_density_kg_m3=1550.0,
        sand_cp_j_kgk=917.0,
        sand_k_w_mk=0.5,
        porosity=0.38,
        intrinsic_permeability_m2=1e-11,
        initial_moisture_kg_per_kg_dry_sand=0.03,
        initial_temperature_c=25.0,
        ambient_temperature_c=25.0,
        ambient_relative_humidity=0.5,
        contact_heat_transfer_w_m2k=500.0,
        outside_heat_transfer_w_m2k=10.0,
        max_time_step_s=0.5,
        max_steps=10000,
    )
    values.update(changes)
    return MoistureColumnConfig(**values)


class ImplicitMoistureColumnTests(unittest.TestCase):
    def test_tridiagonal_solver_matches_known_system(self):
        # [[2,-1,0],[-1,2,-1],[0,-1,2]] [x] = [0,0,4] -> [1,2,3].
        answer = _solve_tridiagonal([-1.0, -1.0], [2.0, 2.0, 2.0],
                                    [-1.0, -1.0], [0.0, 0.0, 4.0])
        for actual, expected in zip(answer, (1.0, 2.0, 3.0)):
            self.assertAlmostEqual(actual, expected, places=13)

    def test_heat_and_vapour_implicit_steps_conserve_water_and_energy(self):
        result = simulate_moisture_column([0.0, 60.0], [600.0, 600.0], config())
        self.assertEqual(result.internal_steps, 120)
        self.assertAlmostEqual(result.water_balance_error_kg_m2, 0.0, delta=1e-10)
        self.assertAlmostEqual(result.energy_balance_error_j_m2, 0.0, delta=1e-4)
        self.assertTrue(all(sample.temperature_c >= 0 for sample in result.samples))
        self.assertTrue(all(sample.liquid_water_kg_m3 >= 0 for sample in result.samples))
        self.assertTrue(all(sample.vapour_water_kg_m3 >= 0 for sample in result.samples))

    def test_high_permeability_no_longer_triggers_explicit_transport_retries(self):
        result = simulate_moisture_column(
            [0.0, 60.0], [600.0, 600.0], config(intrinsic_permeability_m2=1e-8))
        self.assertEqual(result.rejected_transport_trials, 0)
        self.assertEqual(result.internal_steps, 120)
        self.assertAlmostEqual(result.water_balance_error_kg_m2, 0.0, delta=1e-10)

    def test_isothermal_closed_zero_water_case_remains_stationary(self):
        result = simulate_moisture_column(
            [0.0, 10.0], [25.0, 25.0],
            config(intrinsic_permeability_m2=0.0,
                   initial_moisture_kg_per_kg_dry_sand=0.0))
        self.assertAlmostEqual(result.water_balance_error_kg_m2, 0.0, delta=1e-12)
        self.assertAlmostEqual(result.energy_balance_error_j_m2, 0.0, delta=1e-7)
        self.assertTrue(all(abs(s.temperature_c - 25.0) < 1e-8 for s in result.samples))
        reference_vapour = result.samples[0].vapour_water_kg_m3
        self.assertGreater(reference_vapour, 0.0)  # ambient-RH pore inventory
        self.assertTrue(all(abs(s.vapour_water_kg_m3 - reference_vapour) < 1e-12
                            for s in result.samples))
        self.assertAlmostEqual(result.cumulative_vented_net_water_kg_m2, 0.0, delta=1e-12)

    def test_step_estimate_uses_user_timestep_not_fourier_limit(self):
        cfg = config(cell_count=100, max_time_step_s=2.0)
        steps, estimated_dt = estimate_moisture_column_steps([0.0, 10.0], cfg)
        self.assertEqual(steps, 5)
        self.assertEqual(estimated_dt, 2.0)

    def test_backward_euler_solution_converges_under_timestep_refinement(self):
        base = config(intrinsic_permeability_m2=0.0,
                      initial_moisture_kg_per_kg_dry_sand=0.0,
                      cell_count=12)
        solutions = []
        for step in (1.0, 0.5, 0.25):
            result = simulate_moisture_column(
                [0.0, 10.0], [25.0, 600.0],
                MoistureColumnConfig(**{**base.__dict__, "max_time_step_s": step}))
            solutions.append([sample.temperature_c for sample in result.samples[-12:]])
        coarse_error = max(abs(a - b) for a, b in zip(solutions[0], solutions[2]))
        fine_error = max(abs(a - b) for a, b in zip(solutions[1], solutions[2]))
        self.assertGreater(coarse_error, 0.0)
        self.assertLess(fine_error, coarse_error)


if __name__ == "__main__":
    unittest.main()

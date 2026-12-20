import unittest

from foundry_app.vent_distribution import (
    GasSource, VentDistributionConfig, VentOutlet, solve_vent_distribution,
)


class VentDistributionTests(unittest.TestCase):
    def test_source_flow_is_partitioned_and_balances_at_outlets(self):
        config = VentDistributionConfig(
            lengths_m=(0.12, 0.08, 0.08), cells_xyz=(6, 4, 4),
            permeability_xyz_m2=(1e-11, 1e-11, 1e-11),
            allowable_gauge_pressure_pa=1000,
        )
        sources = [
            GasSource("left", 0.025, 0.04, 0.04, 2e-8),
            GasSource("right", 0.095, 0.04, 0.04, 3e-8),
        ]
        vents = [
            VentOutlet("left-vent", "x_min", 0, 0.04, 0.04, 0.004, 0.04),
            VentOutlet("right-vent", "x_max", 0.12, 0.04, 0.04, 0.004, 0.04),
        ]
        result = solve_vent_distribution(config, sources, vents)
        self.assertAlmostEqual(sum(result.vent_flow_m3_s.values()), 5e-8, delta=5e-15)
        self.assertAlmostEqual(result.source_balance_error_m3_s, 0, delta=5e-15)
        for region, flow in result.region_source_flow_m3_s.items():
            self.assertAlmostEqual(sum(result.region_to_vent_flow_m3_s[region].values()), flow, delta=5e-15)
        self.assertLess(result.region_pressure_max_pa["left"], 1000)

    def test_nearby_outlet_receives_larger_fraction(self):
        config = VentDistributionConfig(
            lengths_m=(0.12, 0.08, 0.08), cells_xyz=(12, 4, 4),
            permeability_xyz_m2=(1e-11, 1e-11, 1e-11),
        )
        source = [GasSource("hot-face-A", 0.015, 0.04, 0.04, 1e-8)]
        vents = [
            VentOutlet("near", "x_min", 0, 0.04, 0.04, 0.004, 0.04),
            VentOutlet("far", "x_max", 0.12, 0.04, 0.04, 0.004, 0.04),
        ]
        result = solve_vent_distribution(config, source, vents)
        self.assertGreater(result.region_to_vent_flow_m3_s["hot-face-A"]["near"],
                           result.region_to_vent_flow_m3_s["hot-face-A"]["far"])

    def test_rejects_missing_outlets_and_out_of_domain_source(self):
        config = VentDistributionConfig((0.1, 0.1, 0.1), (3, 3, 3), (1e-11,)*3)
        source = [GasSource("r", 0.05, 0.05, 0.05, 1e-8)]
        with self.assertRaisesRegex(ValueError, "outlet"):
            solve_vent_distribution(config, source, [])
        with self.assertRaisesRegex(ValueError, "outside"):
            solve_vent_distribution(config, [GasSource("r", 0.2, 0.05, 0.05, 1e-8)],
                                    [VentOutlet("v", "x_min", 0, 0.05, 0.05, 0.004, 0.03)])


if __name__ == "__main__":
    unittest.main()

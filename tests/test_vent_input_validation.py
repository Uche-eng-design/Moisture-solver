import unittest

from vent_vision_pipeline import build_conditions


def sample_inputs(**changes):
    values = {
        "L": 0.5, "W": 0.4, "Hb": 0.3, "V_cav": 0.002,
        "h_cav": 0.08, "H_s": 0.18, "rho_sand": 1600.0,
        "rho_m": 7000.0, "T_pour": 1673.15, "T_amb": 298.15,
        "t_fill": 8.0, "m_binder": 2.0, "comb_pct": 50.0,
        "moist_pct": 3.0, "alpha": 5e-7, "M_comb": 0.028,
        "theta": 0.3, "K": 1.5, "loss": 0.0, "P_afs": 0.0,
        "perm": 0.0, "A_perm": 0.0, "L_perm": 0.01,
        "A_cav": 6 * 0.002 ** (2 / 3), "vents": [(4, 0.004, 0.15)],
    }
    values.update(changes)
    return values


class VentInputValidationTests(unittest.TestCase):
    def test_accepts_default_scale_input_and_returns_finite_conditions(self):
        conditions, details = build_conditions(sample_inputs())
        self.assertGreater(conditions.Q_req, 0)
        self.assertGreater(conditions.dP_all, 0)
        self.assertGreater(details["m_sand"], 0)

    def test_rejects_moisture_outside_screening_domain(self):
        with self.assertRaisesRegex(ValueError, "Sand moisture must be between 0 and 15%"):
            build_conditions(sample_inputs(moist_pct=100.0))

    def test_rejects_temperature_fraction_outside_zero_to_one(self):
        with self.assertRaisesRegex(ValueError, "Gas temperature fraction must be between 0 and 1"):
            build_conditions(sample_inputs(theta=30000.0))

    def test_rejects_invalid_thermal_and_geometric_values(self):
        for changes in ({"alpha": 0.0}, {"T_pour": 250.0}, {"V_cav": 1.0}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                build_conditions(sample_inputs(**changes))

    def test_rejects_nonphysical_vent_group(self):
        with self.assertRaisesRegex(ValueError, "positive whole number"):
            build_conditions(sample_inputs(vents=[(0, 0.004, 0.15)]))

    def test_permeability_uses_exposed_area_and_path(self):
        from vent_efficiency_checker import afs_to_perm_m2

        data = sample_inputs(P_afs=80.0, perm=afs_to_perm_m2(80.0), A_perm=0.5 * sample_inputs()["A_cav"])
        conditions, _ = build_conditions(data)
        self.assertGreater(conditions.Cp, 0)
        self.assertGreater(conditions.Cp * conditions.dP_all, 0)


if __name__ == "__main__":
    unittest.main()

# CFD fluid-dynamics screening

The AI Review tab can add transparent fluid-dynamics screening flags to a JSON object in its run-data input. Paste a JSON object with any supported metrics, select **Add fluid red-flag checks**, inspect the updated object, then press **Review run** only if you want to send that content to the selected AI provider.

Supported keys:

- `mach_numbers`: list of finite, non-negative Mach values.
- `reynolds_numbers`: list of finite, non-negative Reynolds values.
- `mass_imbalance_fraction`: finite signed fraction, such as `0.012` for 1.2%.
- `max_courant_number`: finite, non-negative maximum Courant number.
- `pressure_pa`: list of finite, non-negative absolute pressures in Pa.
- `pressure_reference_pa`: optional positive reference pressure in Pa; defaults to 101325 Pa.
- `forchheimer_to_darcy_ratio`: finite, non-negative estimated inertial-to-Darcy drag ratio.
- `free_surface_fill`: JSON boolean indicating free-surface filling is in scope.

The default review thresholds flag Mach at or above 0.3, Reynolds above 2300, absolute mass imbalance above 1%, Courant number above 1, gauge pressure above 10% of the reference pressure, and Forchheimer contribution above 10%. These are screening triggers, not universal acceptance criteria. The mass-balance threshold may not fit a particular solver or geometry; set case-specific acceptance criteria separately. A triggered flag is not evidence that a casting defect occurred. No flag means only that supplied metrics did not cross these thresholds; absent metrics remain unassessed.

Example:

```json
{
  "mach_numbers": [0.08, 0.34],
  "reynolds_numbers": [1800, 4200],
  "mass_imbalance_fraction": 0.012,
  "max_courant_number": 0.7,
  "pressure_pa": [101325, 113000],
  "forchheimer_to_darcy_ratio": 0.04,
  "free_surface_fill": true
}
```

The utility does not read CFD files, infer these metrics, calculate flow, identify a defect, or validate a solver. Data source, units, time/space coverage, mesh and convergence must be checked in the originating solver. Implementation: `foundry_app/fluid_red_flags.py`.

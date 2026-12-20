# 1D and 3D moisture-sample comparison

## Input format

For the 3D model, use a CSV with these columns:

```text
sample_id,time_s,x_m,y_m,z_m,moisture_kg_per_kg_dry_sand,measurement_basis
```

All units are explicit in the column names. Time is on the 3D model's seconds axis; coordinates use the same global mould-block origin and axes as the model. Choose one basis per observation:

For the 1D planar model, use the corresponding reduced schema:

```text
sample_id,time_s,x_m,moisture_kg_per_kg_dry_sand,measurement_basis
```

Here `x_m` is distance from the casting hot face along the modeled sand column.

- `mobile_liquid`: compare the measurement to modeled liquid-water inventory divided by dry bulk density.
- `total_mobile_water`: compare it to modeled liquid plus vapor inventory divided by dry bulk density.

Both model values exclude bound/clay water. Do not label a standard total-moisture measurement as either basis unless the measurement method supports that interpretation. Include repeat samples as distinct IDs, and use distinct IDs for destructive samples taken from different locations or times.

## Mapping and metrics

Each sample maps to the nearest sand-cell centre in 1D or 3D. Three-dimensional samples inside the modeled cavity, outside the mould block, outside the saved model time interval, or beyond the user-selected mapping tolerance are rejected. Model moisture is linearly interpolated between saved times; it is not extrapolated. The output CSV records the measured and predicted values, residual (predicted minus measured), mapped cell, and mapping distance. A JSON sidecar reports bias, MAE, RMSE, maximum absolute error by measurement basis and records run provenance and limitations.

## Interpretation

This is a comparison aid, not a validation pass. The current model has uniform initial mobile water and no bound-water release, liquid migration, or sample-volume averaging. Real gravimetric samples may include bound water and represent a finite mass or volume. Record the sampling method, drying protocol, moisture basis, location, time, and uncertainty before interpreting residuals. Validation still requires independent test cases and pre-agreed acceptance criteria.

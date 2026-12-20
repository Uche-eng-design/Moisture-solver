# Temperature validation comparison tool

The moisture workspace can compare a completed 1D or 3D run with stationary thermocouple histories. This tool calculates pointwise temperature residuals; it does not decide whether the model is validated.

## Input CSV

Required columns for 1D:

```csv
sensor_id,time_s,temperature_c,x_m
TC-1,0,25,0.005
TC-1,1,31,0.005
```

For 3D, include `y_m` and `z_m`:

```csv
sensor_id,time_s,temperature_c,x_m,y_m,z_m
TC-1,0,25,0.005,0.010,0.015
TC-1,1,31,0.005,0.010,0.015
```

The coordinate, time, and temperature units must be explicit in the headings and values: metres, seconds, and °C. Sensor coordinates must remain stationary. Every measurement must lie within the model output time range.

## Mapping and time comparison

Each sensor is assigned to the nearest 1D cell centre or 3D sand-cell centre. The user supplies a maximum mapping distance; the proposed default is half the cell diagonal. 3D coordinates that fall in a cavity are mapped only to the nearest sand cell and must still satisfy the distance limit. Model temperatures are linearly interpolated in time at each measurement timestamp; the model is not spatially interpolated and is never extrapolated.

Each output row includes measured temperature, predicted temperature, residual (`predicted − measured`), mapped cell centre, and mapping distance. Per-sensor metrics include bias, MAE, RMSE, maximum absolute error, measured peak and peak-time error. Aggregate metrics cover all residuals; aggregate peak metrics are intentionally left blank because peaks across multiple sensor locations are not a single physical trace. Peak comparisons use only supplied measurement times, so sparse sampling can miss a true peak.

The CSV has a JSON sidecar with metrics, coordinates/mapping, model settings, and limitations. Aggregate residual metrics weight every measurement row equally, so a sensor with more readings contributes more. A point inside the rectangular casting cavity is rejected rather than assigned to sand. Agreement in temperature alone does not validate moisture migration, condensation, or vented steam. Numerical conservation and independent water/gas measurements remain separate validation gates.

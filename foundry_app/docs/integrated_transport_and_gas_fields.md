# Integrated 3D transport and gas-field review

## What the 3D run can now do

The 3D conditions page can run the existing implicit heat/steam model, and it can optionally add:

- A partitioned cavity-pressure loop. The heat/steam solver sends its net steam exchange with the cavity to a transient ideal-gas network. The network returns cavity water-vapour partial pressure, which becomes the mould boundary condition. The two solvers iterate until that pressure changes by less than 5 Pa or stop with a visible non-convergence error.
- An optional one-reaction binder-gas source. The user supplies binder mass and recipe-fitted Arrhenius/yield parameters. It evaluates release against the local 3D mould temperature history and transports the resulting lumped gas species through the aggregate sand node, cavity and vent.
- A 3D Richards calculation for mobile liquid. It uses the same grid and sand/cavity mask, with user-entered retention and directional saturated-conductivity parameters. Each heat/steam step advances liquid transport before local phase equilibration.

The Richards update feeds the next phase-equilibrium step and subsequent transport steps. Liquid sensible-heat advection is omitted and coupling is sequential. It is not a fully coupled liquid/gas/energy solver. The gas network is also reduced order: one aggregate sand node and one cavity node. The aggregate node carries dry air and, when enabled, one user-fitted lumped binder product; water vapour is transferred once through the heat/steam model’s cavity exchange and then transported in the cavity/vent network. This avoids duplicating water vapour already held by the thermal model. Binder mass is distributed uniformly over the represented sand cells, although local release follows each cell’s temperature. Reaction heat and binder-driven permeability change are omitted. There is no spatial gas-pressure field or moving metal front. A user-specified constant cavity-gas temperature and measured/derived sand and vent conductances are required.

## Saved field contract

The first portable simulation format is compressed NumPy NPZ and is read with `allow_pickle=False`. Grid fields use `(time,z,y,x)` ordering; the mask uses `(z,y,x)`. Archives contain `times_s`, `lengths_xyz_m`, `sand_mask`, `metadata_json`, and available fields including temperature, liquid water, water-vapour density, steam partial pressure, and optional Richards water content.

The postprocessor derives steam equivalent volume at 0 °C and 101.325 kPa from water-vapour mass. It explicitly excludes condensed liquid and binder gas. Gas partial pressure and total pressure remain separate fields. The reduced network produces aggregate node pressure and binder inventories, not voxel fields; it does not provide local total gas inventory or a porosity prediction. Absent spatial fields are reported as unavailable.

## Results workflow

The Results → Gas field tab supports:

1. Opening a saved NPZ archive asynchronously.
2. Showing a compatibility row for metadata, time, grid, mask and each supported physical field as it is checked.
3. Plotting only fields present and valid in the selected file.
4. Selecting XY, XZ or YZ slices, a section index and a saved time.
5. Saving the current 3D run in the same field contract for later review.

The present renderer is 2D slicing. Interactive 3D volume rendering, isosurfaces, HDF5/VTK readers and a calibrated gas-porosity susceptibility score are future work. A steam reference-volume map is gas retention, not proof that a gas pore will form in the casting.

## Validation still required

- Verify the coupled pressure loop against cavity pressure and vent-flow histories measured on an instrumented mould.
- Verify binder source histories and species yields using recipe-matched TGA/evolved-gas or foundry gas-generation measurements.
- Add liquid enthalpy transport and compare the sequential coupling with wet/dry-front and moisture-sampling measurements.
- Resolve multicomponent gas pressure and species at mould-cell scale, then test the binder/air/vapour mixture against measured pressure and evolved-gas data.
- Run spatial and time-step convergence studies, benchmark the Richards discretization against published infiltration/drainage references, and check against a blind casting case.
- Test file orientation and slice orientation with known synthetic peak fields and real Cast-result fixtures.

These features are experimental research tooling. They are not independently validated or suitable for production defect decisions.

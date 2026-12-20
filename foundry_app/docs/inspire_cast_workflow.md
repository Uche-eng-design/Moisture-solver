# Inspire Cast data: what is required and how to get it

This guide separates information that Inspire Cast can provide from measurements and assumptions that the Foundry Analysis Workbench must get elsewhere. It also distinguishes the documented Cast 2024.1 path from the better full-field route documented in 2025.1.

## Data the workbench needs

| Data | Used for | Where it comes from | Can Cast provide it? |
|---|---|---|---|
| Mould-side temperature over time during filling | Main boundary condition for the 1D/3D moisture prototypes | Cast `Mold Temperature` result at the mould/sand interface | Yes as a result to view. Full-field export is documented in 2025.1 via H3D. In 2024.1, point sensors are documented; full-field H3D export is not confirmed. |
| Physical time for every saved frame | Aligns temperature history with the pour | Cast/HyperView simulation labels and the run's output schedule | HyperView exposes labels. The user must confirm the labels' units or supply an explicit `simulation_id` to `time_s` map. Do not assume frames are seconds or evenly spaced. |
| XYZ coordinates and part identity | Maps temperatures onto the mould cavity and isolates the mould from the casting | Sensor-location file for point data; H3D model/result query for full-field data | Yes when available in the sensor file or loaded HyperView model. The user still has to identify the mould component. |
| Mould/cavity dimensions and global axes | Defines the workbench geometry and maps cavity walls | Enter dimensions or use reviewed CAD/STEP geometry | Not reliably inferred by the current importer. The workbench does not register Cast mesh coordinates to CAD automatically. |
| Sand density, heat capacity, conductivity, permeability, moisture and recipe | Determines heat and moisture transport | Measure the prepared sand, use a documented material reference, or obtain from the process/material supplier | Do not assume Cast supplies the actual prepared-sand values. The app records reference values separately from measured recipe data. Initial moisture for the research solver means mobile/free water, which may be less than total moisture. |
| Ambient temperature and relative humidity | Exterior boundary conditions | Measure or enter process conditions | User supplied. |
| Heat flux at the mould surface | Optional regional energy-residual screen | A separate heat-flux dataset or a separately validated derivation | Not listed as a standard Cast filling result in the reviewed result-type help. Imported temperature alone is not heat flux. The moisture prototypes use temperature histories, so this optional screen is not required to run them. |

**The minimum useful Cast input for a spatial moisture run is a verified mould-side `Mold Temperature` history, coordinates for those points, part identity, and a trustworthy physical time for each frame.** A metal-side `Temperature` result is not a substitute for the mould-side result. Check the result name and selected part in HyperView before import.

## Inspire Cast 2024.1: documented point-sensor route

Official Cast 2024.1 help documents importing/exporting sensor locations as CSV/TXT, placing sensors in the model, and viewing sensor callout data after the run. It does not document an Inspire Cast Python run API, a direct bulk CSV export of every mould node, or the later all-part H3D preference. A community answer describes copying a point's time-versus-temperature callout table into Excel; that is a manual point-history route, not a documented full-field export.

1. Open the casting model in Cast and make sure the mould is included in the analysis. Do not choose `Run without mold` when mould temperatures are needed.
2. In **Run Analysis > Advanced > Sensors**, use the sensor export control to save sensor locations as CSV/TXT. These are the point/sensor IDs and their coordinates; the file does not contain the later temperature histories. Keep an untouched copy from this run as the template. The official Cast 2024 help documents the separate export and import controls for these files: [Run Analysis](https://2024.help.altair.com/2024/cast/en_us/topics/cast/analysis/submitting_job_t.htm).
3. In the workbench's **Cast Data** page, use **Generate Cast sensor grid** only if planned points are useful. The generated file follows the exported sensor template. Re-import it into Cast and inspect several sensor positions in the viewport before running. A grid of sensors is still a sparse set of points, not a mesh-wide field.
4. Run a filling analysis. In **File > Preferences > Inspire Cast > Analysis**, set **Average number of steps** high enough for the pouring-time detail you need, then run. Cast writes selected output frames, not every internal solver step; the workbench can only import frames that Cast saved. Keep the run name, Cast version, units, and run folder with the files.
5. In **Analysis Explorer**, select the mould-side `Mold Temperature` result, add/view the planned point callouts, and inspect their time histories. The reviewed 2024.1 help documents viewing callout data, but does not document a standard bulk CSV export command for the callout histories. If the table can be copied in your build, copy the headings and rows into a text/CSV file or paste them into **Cast Data > Paste copied Cast callout table**.
6. Import the point-history table in the workbench. If the history has no coordinates, use **Add Cast sensor location file…** on the Qt heat-history page (or **Join sensor history + locations** in the legacy Cast Data screen) with the matching sensor-location CSV/TXT from the same run. The IDs must match; unmatched rows are rejected. This attaches XYZ only to the imported sensor histories; it does not make a full surface mesh or infer temperatures between sparse points.
7. Use these histories as sparse measurements or uniform face histories only when the point coverage supports that assumption. Do not describe them as full-field mould data.

For a saved point-history file that needs coordinates joined from a location export, the recommended normalized shape is `time_s,sensor_id,temperature_c`; the matching location file needs `sensor_id,x_mm,y_mm,z_mm`. The app also accepts recognized wide tables and can match IDs embedded in series headings, but matching IDs from the same Cast run are the safest handoff.

### 2024.1 full-field H3D contingency

If your particular 2024.1 installation already produces a HyperView-readable transient H3D containing the mould-side nodal result, the workbench can generate a HyperView 2024.1 Tcl exporter for the active subcase. In HyperView, load the result, select the correct subcase, run the generated Tcl script, inspect its result inventory, and import the resulting CSV through **Cast Data > Import HyperView nodal CSV**. The script checks that the selected result exists and is node-bound, and checks node/part coverage and coordinate stability frame by frame.

This is a conditional extraction path, not a promise that Cast 2024.1 can produce the needed H3D. The official 2024.1 Cast pages reviewed for this workflow document point sensors and solver-deck/mesh export, not the full-part H3D output option. If no suitable H3D exists, use the point-sensor route or use a Cast release with documented H3D output. The exporter cannot create a result file that Cast did not write.

## Inspire Cast 2025.1: documented full-field route

Cast 2025.1 documents a Python API for launching thermal simulations and an **Write .h3d for Physics AI** preference that exports pressure, velocity, and temperature for all parts to `.h3d` files in `asciiandfem_results`. The Cast Python API launches the run; HyperView is still needed to query the result values into the workbench CSV. The API does not itself expose full-field temperature arrays in the documented example.

1. In Cast, go to **File > Preferences > Inspire Cast > Analysis**. Enable **Write .h3d for Physics AI** and set **Average number of steps** high enough for the pouring-time resolution you need. Save the preferences. Cast documents the average-step setting as controlling how many results are written (about 100 by default); H3D contains saved frames, not every internal solver step. The Cast run script cannot check these preferences for you.
2. Run or use the workbench's generated 2025.1 Cast API script to open the `.icast` file and run meshing, filling, and solidification. Filling must be included for the pouring-time stage. If the installed API uses a different filling-stage name, the script stops before launching and prints the names it found; do not edit the stage mapping blindly.
3. After a successful run, open the run folder and confirm `asciiandfem_results` contains H3D files. The workbench's JSON manifest only inventories paths and file sizes; it does not prove that the files contain the correct result, mould part, units, or frame schedule.
4. Open the H3D result and the matching model/deck in the compatible HyperView version. Select the filling subcase and verify that `Mold Temperature` is available and is associated with the mould component. If only `Temperature` is available, confirm which component it belongs to before continuing.
5. Generate and run the HyperView exporter for the exact result label shown in HyperView. The workbench writes nodal temperature, coordinates, component ID/pool/name, and raw simulation labels. It stops on incomplete or changing node/part coverage. For very large models, the CSV can be large and the export can take time.
6. Check at least one mould location at the beginning, middle, and end of the run against HyperView's own query values. Compare the exported node count and selected values with the correct mould component. Check for mesh or part files that may need to accompany the H3D.
7. In the workbench, import the CSV. Choose the result subcase, temperature unit, coordinate unit, and either a valid label unit or a time map CSV with `subcase_id,simulation_id,time_s`. Use the time values from the Cast run; do not invent equal spacing from frame count.
8. Select the mould component by its ID/pool/name in the mapping step, then review the mapped points, plane locations, coverage and mapping distances before using the history in a moisture run.

The documented H3D preference establishes a way to write result files. It does not establish that a particular H3D loads as expected in every HyperView version, that its node binding matches the workbench mapper, or that its physical times are labelled in seconds. Those points must be checked on the actual files.

## What the app exports and validates

The generated HyperView CSV contains these fields:

`result_type,subcase_id,subcase_label_raw,simulation_id,simulation_label_raw,node_id,contour_value_raw,x_raw,y_raw,z_raw,node_pool_raw,component_id_raw,component_pool_raw,component_name_raw`

`result_type` should be `Mold Temperature` for the mould when the result exists. `Temperature` is also accepted, but can refer to the metal/casting; verify the selected component. The importer converts an explicitly selected temperature unit to Celsius and coordinates to millimetres. It requires at least two frames, a stable set of node-pool/node/part identities and stable coordinates. It rejects a CSV that mixes `Temperature` and `Mold Temperature` rows.

For physical time, either select the correct unit for numeric simulation labels (`s`, `ms`, `min`, or `h`) or make a mapping CSV. The template uses `subcase_id,subcase_label_and_simulation_label_raw,simulation_id,time_s`; fill each `time_s` from Cast's actual run schedule or other authoritative run record. Each subcase/simulation ID must map to one increasing physical time.

The app can read local sand reference tables from Inspire Cast's `materials.xml` when that library is installed. Those database references are not the user's prepared sand recipe, measured permeability, mobile-water content, or proven temperature-dependent properties; the user must measure or source those inputs. The app does not read H3D itself. It does not infer which component is sand/mould, discover the expected number of Cast mould nodes, register a result mesh onto CAD, calculate element-volume weights, or infer heat flux from temperature. A successful import is an input-integrity check, not proof that the Cast result is complete or the moisture model is valid.

## References

- [Cast 2024 Run Analysis: sensors, sensor-location CSV/TXT, and solver-deck/mesh export](https://2024.help.altair.com/2024/cast/en_us/topics/cast/analysis/submitting_job_t.htm)
- [Cast 2024 callouts and Analysis Explorer](https://2024.help.altair.com/2024/cast/en_us/topics/cast/analysis/callouts_cast_t.htm)
- [Cast 2024 result types, including filling and mould temperature](https://2024.help.altair.com/2024/cast/en_us/topics/cast/analysis/result_types_r.htm)
- [Cast 2024.1 preferences](https://2024.help.altair.com/2024/cast/en_us/topics/shared/preferences/preferences_casting_st_r.htm)
- [Altair Community: point sensor time-versus-temperature data](https://community.altair.com/discussion/137/how-to-get-time-vs-temperature-data-at-a-point-in-the-casting-simulation-results)
- [Cast 2025.1 Python API release notes](https://help.altair.com/cast/whatsnew/InspireCast_2025.1_ReleaseNotes_English.pdf)
- [Cast 2025.1 preferences: H3D for Physics AI](https://2025.help.altair.com/2025.1/cast/en_us/topics/shared/preferences/preferences_casting_st_r.htm)
- [HyperView 2024.1 query fields and data bindings](https://2024.help.altair.com/2024.1/hwdesktop/hwd/topics/reference/tcl/poiqueryctrl_setquery.htm)
- [HyperView 2024.1 result binding types](https://2024.help.altair.com/2024.1/hwdesktop/hwd/topics/reference/tcl/poisubcase_getdatatypebinding.htm)
- [HyperView 2024.1 query iterator](https://2024.help.altair.com/2024.1/hwdesktop/hwd/topics/reference/tcl/poiqueryctrl_getiteratorhandle.htm)

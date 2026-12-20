# CHAPTER ONE: INTRODUCTION

## 1.1 Background and motivation

A casting defect is rarely explained by a single number. Melt temperature, filling time, gating layout, mould permeability, sand moisture, compaction and venting can interact, while production records may identify only the defect category and the number of affected castings. In the preceding foundry investigation, the practical need was to compare defect evidence with pouring practice and simulation results. That work encouraged a wider question: can a desktop tool keep the existing vent-capacity calculation, help organise casting data, and provide a transparent first model of moisture transport in green sand?

The workbench described here is an attempt to make that connection. Inspire Cast remains the casting-analysis tool. The new application is written in Python and Tkinter and is intended to help collect compatible output, document material inputs, map thermal histories and perform exploratory calculations. It does not replace Inspire Cast or prove that a simulated mould temperature history is complete. Its role is to make the handoff and the assumptions easier to inspect.

## 1.2 Problem statement

Moisture near a hot casting surface can evaporate, move through pores and condense in cooler sand. The resulting local water enrichment and steam pressure can affect heat transfer and gas escape. Estimating the rate and location of this process requires more than an average casting temperature. The calculation needs transient boundary data, sand properties such as thermal conductivity and intrinsic permeability, a defined moisture basis, a geometry that represents the mould, and conservation equations for water and energy.

The current project faces two related gaps. First, Inspire Cast 2024.1 does not provide a documented direct Python interface in the reviewed help for bulk extraction of all mould-node histories. Point sensors and manual callouts are available, but they do not provide a complete field. Second, a complete coupled model of metal, sand, air-steam mixture, capillary water, vents and mould geometry is beyond what can be supported by the available measurements. If software presents an uncalibrated rate as a production prediction, it could create confidence without evidence. The problem is therefore to build a useful but carefully bounded workbench and state exactly what its data path and physical models can and cannot support.

## 1.3 Aim and objectives

The aim of this project is to develop a foundry analysis workbench that retains vent-capacity screening and adds a traceable data path from Inspire Cast results to exploratory green-sand heat and moisture calculations.

The specific objectives are to:

1. preserve the original vent-efficiency calculation while integrating it with a more general foundry interface;
2. provide project, material and geometry records with clear units and provenance;
3. import compatible Cast tables and point histories, check their time, coordinate and coverage information, and support HyperView-based nodal Temperature extraction when a suitable H3D is already available;
4. implement transparent one-dimensional and experimental three-dimensional heat and water-transport prototypes with mass and energy bookkeeping;
5. provide regional source summaries, model-to-measurement comparison tools and a clearly limited vent-capacity overlay; and
6. document the assumptions, missing physics, validation needs and development steps required before engineering use.

## 1.4 Scope and significance

The current scope includes casting data import, sensor planning, geometry checks, material-property recording, the legacy vent screen, two moisture-model prototypes, comparison tools, project exports and optional AI review of compact summaries. The core thermal and phase-change calculations use explicit numerical updates and represent the sand as a continuum. A generated HyperView script is intended to export Temperature from an active subcase in a loaded H3D; it does not make the workbench an H3D reader.

The practical value is continuity with tools already used in the foundry. A user can keep Inspire Cast for the casting simulation and use the workbench for structured import, checking and screening instead of moving immediately to a different multiphysics package. That reduces the number of separate steps, but it only becomes a reliable advantage if the extraction script works with the actual Cast output and the moisture solver agrees with independent evidence.

## 1.5 Limitations and report structure

No representative Cast H3D or instrumented mould dataset was available during this development stage. The 2024.1 Tcl exporter is untested in HyperView and the presence of an appropriate full-field H3D in a Cast 2024.1 configuration remains unconfirmed. Neither moisture solver has passed the numerical and experimental validation gates listed in the application documentation. The report describes implemented functions separately from proposed work. Chapter Two reviews the relevant science; Chapter Three gives the development and data methods; Chapter Four describes software and model assumptions; Chapter Five discusses results and checks; Chapter Six gives recommendations; and Chapter Seven concludes.

# CHAPTER TWO: LITERATURE REVIEW

## 2.1 Moisture movement and condensed-layer formation

When green sand is heated at a metal-mould interface, the water in the hotter region can vaporise. The water vapour moves towards cooler pores, where local conditions may allow it to condense. This creates a transient moisture-condensed region rather than a fixed boundary at the normal boiling temperature. Early steam-permeation experiments showed that steam transport through moulding sand differs from dry-air flow and that the movement of the condensed zone depends on sand moisture and binder content [1]. Later neutron-radiography work observed water moving away from a heated face and accumulating in cooler regions; the position and width changed with time [2].

These observations matter to the model design. A fixed “evaporation front” at 100 °C cannot represent all green-sand conditions. Pore pressure, water activity, air, permeability, heat supply and local structure affect phase change. A model that instantly places all available water at saturation is a useful numerical simplification, but not a complete description of nucleation, bound water or hysteresis. Condensation should be reported separately from gross evaporation and from vapour that leaves the mould.

Measurements of moisture enrichment are material-specific. The 2024 finite-element study by Okimura et al. addresses mechanical modelling of the moisture-condensation zone and discusses earlier permeation measurements. The reported moisture increase in those earlier tests is specific to the tested mixtures; it is a range check, not a universal green-sand constant [3]. The workbench therefore starts from user-entered mobile/free water and does not equate all measured moisture with immediately available liquid.

## 2.2 Heat transfer and thermal properties

Heat transfer in a sand mould combines conduction through grains and binder contacts with heat stored in the solid, liquid water and pore gas. Evaporation consumes latent heat and condensation releases it. Gas moving through pores can carry sensible enthalpy, and radiation or binder reactions may matter over some temperature ranges. An effective thermal conductivity measured in one test may combine several mechanisms, so it should not automatically be treated as a constant intrinsic grain property.

Recent green-sand measurements report that conductivity changes with moisture and compactibility and that the measured value depends on mixture and test method. In the tested bentonite-sand mixes, conductivity increased with moisture and compactibility and decreased as measured permeability increased [4]. A copper-pour study also illustrates how effective conductivity can vary during a transient thermal event [5]. These results support recording temperature range, composition and method alongside conductivity. They do not support hard-coding a single “green sand” value for every mould. The workbench allows measured scalar properties and a temperature-dependent Cp/k table; values outside a supplied table are held at the endpoint, which is a numerical extension requiring review.

Thermal boundary conditions deserve equal care. A Cast temperature history at the casting interface is not the same as a full mould temperature field. If a field already includes the sand response and is imposed throughout a model that then solves for its own latent heat, the temperature is over-prescribed and feedback cannot be predicted. The current prototypes use an imposed interface or cavity-wall temperature history and solve inside the sand domain; they are not coupled back to the metal domain.

## 2.3 Grain geometry, permeability and mould structure

Gas flow through sand depends on connected pore throats, porosity, tortuosity, grain-size distribution, grain angularity, binder bridges and compaction. Grain shape also changes solid-to-solid contact conduction and the surface area available for heat exchange and condensation. A mean grain diameter alone cannot represent all of those effects. The workbench records median size, shape method, compactibility, binder system and measured permeability conditions as provenance. It does not infer permeability from descriptive labels.

A recent permeability-correlation study used a small set of furan-resin bonded specimens and related permeability to grain size, porosity and compaction [6]. Its formulation is a useful research lead, but the test material is not bentonite green sand. It is not used as a green-sand default. Experimental work on permeability measurement also shows that steady and unsteady methods may give different estimates [7]. A foundry permeability number should therefore retain its test gas and conditions and should not be silently treated as intrinsic SI permeability.

The application can accept intrinsic permeability in square metres or convert an AFS number using the legacy calculator’s dry-air, 20 °C reference conversion. This is a unit conversion under stated assumptions, not a correction for moisture, compaction, temperature or anisotropy. The 3D model permits user-entered diagonal Kx, Ky and Kz values, but does not infer them from grain descriptors or rotate them to local geometry.

## 2.4 Geometry-induced interactions

Curved surfaces, corners, thin sections, cores, coatings and vents change the area available for heat transfer, local transport distance and path to pressure relief. Classic experiments comparing concave, planar and convex interfaces found different saturated-zone widths, with the concave geometry producing the widest zone under the reported test conditions [8]. Both conduction and exchange between steam and sand were needed to explain the observed profiles. This evidence supports treating geometry as part of the physical problem rather than as a cosmetic input.

The application’s 3D geometry is much simpler than a Cast mesh. It accepts an axis-aligned box, cylinder or sphere cavity and marks cells as cavity or sand by their centre point. Curved surfaces become stair steps and use full-cell volumes. Six direction histories correspond to Cartesian normal bins, not six true physical faces of a curved cavity. A box-only mapping route can interpolate six aligned nodal planes. There is no CAD registration, cut-cell correction, imported element connectivity or automatic identification of the metal/sand interface.

## 2.5 Thermodynamics and porous-gas flow

A local phase calculation needs a saturation relation and energy accounting. The prototypes use the IAPWS Industrial Formulation 1997 Region 4 saturation-pressure relation below water’s critical temperature [9]. Water vapour is treated as an ideal gas. The local phase update places liquid and vapour at instantaneous equilibrium and balances sensible enthalpy against latent heat. This provides a consistent computational closure for the included terms, but it does not model nucleation delay, capillary pressure, liquid movement or the kinetic rate of evaporation and condensation.

For low-speed gas movement in a porous body, Darcy’s law is a reasonable starting point. The prototype uses the gradient in water-vapour partial pressure and intrinsic permeability to calculate vapour mass flux. In a real mould, the pore gas also contains air and may contain other generated gases. Total pressure is not water-vapour partial pressure. A pure-steam assumption can therefore be poor when air compression, gas generation or high pressure gradients are important. Darcy–Forchheimer resistance may also be needed at higher flow rates. Neither mixture transport nor Forchheimer flow is currently solved.

A complete gas-generation measure should distinguish water evaporated, water condensed, vapour remaining in the pores and gas that exits at vents. Binder decomposition and gas expansion are not water vapour. A thermal residual can indicate energy available for phase change only after the measured heat balance and available mobile water are specified; it is not itself a measured steam rate.

## 2.6 Data extraction and software integration

The reviewed Inspire Cast 2024.1 help describes sensors, callouts, sensor-location files, result viewing and solver-deck/mesh export. It does not document a direct Python API for reading all result fields or a direct command to export every mould-node temperature history. A community workflow describes copying a point history into a spreadsheet, which is helpful for spot checks but not a mesh-wide data route [10].

HyperView 2024.1 documents a Tcl Query Control interface for querying entity attributes and results and iterating through result frames [11–13]. This makes it possible to generate an exporter for an already loaded compatible H3D. The workbench’s new script requests nodal Temperature, walks the active subcase’s simulation frames, records node/component identities and coordinates, and creates an inventory of result types and components. It extracts Temperature only. It does not establish that Cast 2024.1 can generate the needed H3D, and it has not been exercised on a Cast result file.

Inspire Cast 2025.1 release notes document in-application Python API operations for preparing and running thermal analyses [14]. The workbench can generate a run-control script and a manifest of discovered H3D files when the corresponding output preference is enabled. That feature controls a run and inventories files; it is not a general field reader. Result extraction remains a separate HyperView or file-based step. The architecture therefore separates run control, result acquisition, canonical data and physics.

# CHAPTER THREE: METHODOLOGY AND SYSTEM DESIGN

## 3.1 Development approach

The work followed a staged software-development method. The starting point was the original vent-capacity calculator and its input and output behaviour. The application was then extended with separate modules for casting data, material records, geometry checks, moisture transport, validation, solver links and review support. The user interface was kept in Tkinter so that the new functions could remain in a desktop workbench rather than require a new commercial solver.

The design goal was to preserve the original vent function while making each new area inspectable. Inputs carry units and, where possible, provenance. Imported data is checked for recognizable headings, duplicate time/entity pairs, coordinate coverage and result identity. Run outputs include CSV files and JSON sidecars with model settings. A successful conservation balance is labelled as bookkeeping closure and not as a physical validation result.

## 3.2 Workbench architecture

The workbench is organised as a desktop interface over Python modules. The interface coordinates user input and project persistence. Data readers normalize tables and preserve provenance. Geometry and materials modules perform checks and derive properties. The 1D and 3D solvers carry the transient state and export fields. Comparison modules evaluate predictions against thermocouple or gravimetric observations. Solver adapters prepare handoffs to Inspire Cast, HyperView, Fluent or OpenFOAM where the relevant software is installed. Optional AI review receives a user-selected summary, not the full cell-by-time data array.

The legacy vent calculator remains available as a screening calculation. The moisture solvers are separate from it. The transient vent overlay accepts gross evaporation from a 3D run and estimates demand relative to the legacy vent capacity. It is a one-way comparison and does not feed cavity pressure back into the sand solver.

[[FIGURE:cast_data_path.png|Figure 1. Cast result acquisition and workbench data path.]]

## 3.3 Cast data paths

For 2024.1, one path begins with a completed Cast run and a HyperView-readable H3D that contains transient Temperature. The user loads that H3D in HyperView, selects the target subcase and runs the generated Tcl script. The script requests all selected model nodes at each simulation index and writes raw values and an inventory beside the script. The user then imports the CSV through Cast Data, chooses coordinate and temperature units and maps the raw time labels to physical seconds. Node and component identity, coordinates, time coverage and selected component are checked before the data are passed to the moisture mapper.

This route is conditional. It does not open or parse H3D directly. The Cast 2024.1 configuration in use may not write a compatible all-part H3D, and the script’s runtime compatibility remains untested. The inventory lists other result types, but those fields are not exported. A user must verify that the selected part is mould sand, that node coverage is correct, and that units and times agree with Cast.

A fallback route uses point sensors. The workbench can create candidate sensor grids from a Cast sensor-location file used as a schema template, import callout tables, and attach XYZ coordinates by matching sensor IDs to a separate location file. This supports point-history checks and uniform six-wall histories, but it does not reproduce within-wall gradients. For 2025.1, a generated API script can request documented analysis stages and write an H3D inventory manifest. The script has not been run inside Cast; its stage mapping and H3D field content must be confirmed in the installed version.

## 3.4 Canonical import and mapping

The application accepts delimited CSV or TXT tables with recognizable time and temperature columns. It recognizes common entity, sensor, component, region and XYZ columns, converts common time units to seconds and temperature units to Celsius, and records assumptions when headings are ambiguous. HyperView raw exports use a dedicated path that requires explicit time mapping and result units. Tagged non-temperature files are rejected by the moisture mappers. Older untagged files require the user to confirm that they contain Temperature.

Point histories can be joined to sensor-location files by exact IDs. Spatial mapping retains component identity where repeated local node identifiers could otherwise collide. One-face mapping places a selected source plane on the experimental model’s hot face using user-specified axis, plane and units. Six-wall spatial mapping is limited to a box cavity with aligned source planes, consistent time samples and sufficient in-plane coverage. None of these operations registers a Cast mesh to imported CAD geometry.

## 3.5 Software implementation and interface

The main application is a Tkinter desktop program with tabs for setup, geometry, materials, Cast data, moisture analysis, validation, solver links and AI review. Earlier user testing identified a startup exception caused by an undefined `BG` name. That error was fixed. The Start Here and AI Review areas were also made scrollable after the user reported that their lower content could not be reached. The changes were intended to make the application more usable without requiring knowledge of every solver setting.

The application was packaged as a Windows executable using PyInstaller with Tcl/Tk files included manually because the build environment could not pass the Tcl preflight. The build completed, but a separate normal-desktop launch check is still required. Optional AI and Fluent components depend on separately installed packages and user credentials or licenses. The build does not include these external services automatically.

## 3.6 Verification method

Verification was divided into source compilation, focused unit tests, numerical bookkeeping checks, interface checks, Cast integration checks and physical validation. Compilation and unit tests can detect syntax and local logic errors, but they cannot establish that HyperView accepts the generated Tcl commands or that a Cast result includes the required field. Water and energy residuals verify only the terms written into the solver equations. Independent comparison is required to evaluate physical accuracy.

The present workspace contains no representative Cast run folder, H3D, sensor CSV, instrumented mould temperatures or moisture measurements. Consequently, Cast integration and physical validation gates remain open. The validation plan identifies manufactured solutions, grid/time-step studies and laboratory measurements as later requirements.

# CHAPTER FOUR: IMPLEMENTED WORK AND PHYSICAL MODELS

## 4.1 Vent and casting-analysis functions

The workbench retains a vent-evacuation screening calculation that estimates the time needed to evacuate gas through a vent under the user’s selected assumptions. A transient overlay can compare its capacity with interval-average gross evaporation from the 3D prototype, convert the modelled water rate to ideal-steam volume at local cell temperatures and show capacity fractions, deficits and a quasi-steady pressure estimate where saved inputs allow the legacy curve to be reconstructed. Metal-fill and binder demand are distributed over the selected filling interval. The screen is not a gas-flow simulation of the casting and does not calculate vent pressure feedback on the moisture solution.

## 4.2 Materials and geometry

Geometry tools support a rectangular mould stock with a box, axis-aligned cylinder or sphere cavity, enclosure checks and parametric OpenSCAD source generation. A STEP envelope comparison can compare candidate extents and vertical-cylinder dimensions, but it does not determine whether the identified solid is the correct mould or ladle. No solver mesh is created and manufacturing suitability is not established.

Material inputs include sand/binder system, density, median grain size, grain-shape method, compactibility, measured permeability, test conditions and moisture context. A user may derive thermal diffusivity using α = k/(ρCp) when density, specific heat and conductivity are supplied. The 1D and 3D moisture models accept a shared table of temperature, Cp and conductivity, interpolate linearly between measurements and hold endpoints beyond the table range. Density, porosity, permeability, gas viscosity and latent heat remain constant during a run.

The casting-metal reference panel contains composition-specific Cp data for A319 and A356 from the cited ASM Handbook chapter. Those values are separate from the sand solver and do not supply metal latent heat, viscosity, density or solid fraction. User edits require their own chemistry and source records.

## 4.3 One-dimensional model

The 1D prototype represents a one-square-metre planar sand column divided into uniform finite-volume cells. At the hot face, it receives an imported interface-temperature history through a contact heat-transfer coefficient. At the outer face it exchanges heat by convection with a user-entered outside temperature and exchanges water vapour with an ambient-relative-humidity boundary. It is not a full casting or mould calculation.

Sensible heat is advanced using a conservative conduction update. When a temperature-dependent table is supplied, the thermal state is stored as integrated sensible enthalpy rather than applying a single Cp everywhere. Adjacent conductivities are combined harmonically. The water state contains mobile liquid and water vapour. Vapour density is approximated as an ideal gas, and the Darcy mass flux is calculated from the water-vapour pressure gradient and constant intrinsic permeability. After heat and transport, each cell is brought to instantaneous local liquid-vapour equilibrium using the IF97 saturation relation and an energy balance between sensible enthalpy and latent heat.

The model separately reports gross liquid evaporation, condensation, vapour inventory and net outer-boundary venting. The initial moisture is interpreted as mobile/free water per unit dry-sand mass and is placed in the liquid state. The user must not assume that all measured total moisture is mobile. The solver retries a Darcy step at a smaller timestep when donor-cell vapour removal exceeds its configured limit; it does not clip the flux. An internal-step cap can stop slow or stiff runs.

[[FIGURE:one_d_model.png|Figure 2. Simplified one-dimensional sand column and model boundaries.]]

## 4.4 Three-dimensional model

The experimental 3D model uses a uniform Cartesian grid, with arrays in z-y-x order. In the default mode, a measured temperature history is imposed on the x-min face. In cavity mode, the app removes voxel cells inside an axis-aligned box, cylinder or sphere and couples adjacent sand cells to one shared cavity history or six Cartesian-direction histories. Six spatially mapped fields are available for box cavities only. A cell-centre inclusion rule makes curved boundaries stair-stepped, and there is no correction for partial cell volume or interface area.

Internal heat transfer is conduction. Sand cells store mobile liquid and ideal water vapour; liquid does not move. Internal gas transfer is a Darcy calculation using a scalar permeability or a user-supplied diagonal Kx/Ky/Kz tensor aligned with global axes. A supplied cavity-pressure file must contain water-vapour partial pressure in Pa. The model calculates signed transfer between sand and the prescribed cavity pressure reservoir, but does not solve cavity gas storage, cavity temperature, vent pressure drop or pressure feedback. Exterior venting is through selected block faces using ambient conditions.

The model writes cell-by-time temperature, liquid water, vapour water, vapour partial pressure and interval-average evaporation and condensation rates. Regional reports integrate gross source rates and interval masses over user-defined axis-aligned boxes and the total sand domain. They also report temperature and inventory summaries. The ROI integration uses sand-cell volumes; output sidecars record solver settings and material provenance. A threshold-based moisture-enrichment diagnostic estimates the contiguous liquid-water band from box cavity faces. This is a grid-based proxy, not a validated condensation-front measurement.

## 4.5 Regional, validation and vent tools

The energy-residual screen uses time-aligned local temperature and heat-flux CSV data. A positive residual above the selected threshold is treated as potential evaporation limited by the stated mobile-water amount. A negative residual is reported only as a latent-energy-equivalent condensation signal. It does not solve vapour transport and does not return a condensation rate.

Thermocouple comparisons map each observation to the nearest sand-cell centre within a user tolerance, interpolate model temperature in time and report bias, MAE, RMSE, maximum error and peak error/time. Gravimetric comparisons require a stated water-content basis and report the mapped cell. These tools make comparison possible but do not pass a validation gate. Agreement in temperature alone is not validation of water transport.

AI review can send a user-selected compact summary of a moisture run, Cast histories or vent results to a provider chosen by the user. It can append screening flags from user-supplied CFD metrics. The assistant output is advisory. It does not read native solver files, infer missing values, or make a production defect decision. Credentials and provider access remain external.

## 4.6 Assumptions and excluded physics

| Area | Current assumption | Consequence |
|---|---|---|
| Pore gas | Pure water vapour; ideal gas | Air pressure, mixture diffusion, gas sensible enthalpy and other gases are omitted. |
| Phase change | Instantaneous local liquid-vapour equilibrium | No kinetic delay, nucleation model, capillary pressure or hysteresis. |
| Water inventory | Mobile/free water only | Bound clay water and later release are not represented; total moisture may overstate available water. |
| Flow | Darcy law with constant permeability | No Forchheimer term, relative permeability or spatially varying pore network. |
| Thermal properties | Constant density, porosity and transport coefficients; optional Cp/k(T) | Endpoint holding outside the supplied table is not validated; radiation and reaction heat are absent. |
| Geometry | Cartesian blocks; centre-point cavity voxelisation | No imported Cast mesh, cut cells or CAD registration; curved surfaces become stair steps. |
| Boundaries | Prescribed interface temperature and user-selected vent faces | No metal energy solve or coupled cavity pressure, vent loss or feedback. |
| Validation | Bookkeeping and limited unit tests | No instrumented green-sand benchmark or independent experimental validation has been passed. |

The residual calculations are not physical error bars. They show whether the mass and energy terms represented in the code close numerically. Missing air, bound water, gas enthalpy, geometry and reaction terms remain missing even when the printed residual is small.

# CHAPTER FIVE: RESULTS AND DISCUSSION

## 5.1 What is implemented

The current application is a broad engineering workbench rather than a single-purpose moisture calculator. It connects the original vent screen with geometry and materials records, Cast table handling, experimental heat and moisture models, validation comparisons, regional summaries, solver links and optional AI review. The most important result is that these areas now share a common project and provenance workflow. This makes a later data-driven validation process possible, but does not remove the need for it.

| Software area | Present capability | Evidence status |
|---|---|---|
| Vent calculator | Retained screen and transient comparison with 3D gross-evaporation estimate. | Implemented; comparison is one-way and not validated as vent flow. |
| Cast data | CSV/TXT and clipboard histories; location joins; HyperView nodal-temperature import path. | Generic import exists; direct 2024.1 H3D route remains untested. |
| Geometry/materials | Axis-aligned cavity checks, property records, sourced Cp/k table. | Input and provenance features; no mesh registration. |
| 1D moisture | Conduction, local phase equilibrium, ideal-steam Darcy flux and accounting. | Research prototype; not validated. |
| 3D moisture | Structured-grid cavity mode, regional outputs and prescribed pressure exchange. | Experimental; limited to 20,000 cells; not validated. |
| Validation tools | Thermocouple and gravimetric comparison metrics. | Comparison is available; no validation set supplied. |
| AI review | Optional review of compact summaries and provided CFD metrics. | Advisory only; user-controlled external provider. |
| Windows executable | PyInstaller build and source archive for version 3.9.52-dev. | Build completed; manual GUI startup check still required. |

## 5.2 Cast acquisition result

The work has moved beyond the earlier view that Cast 2024.1 had no plausible bulk-extraction path. HyperView Tcl Query Control offers a documented query route for result data when a compatible H3D is loaded. The generated script is designed to enumerate every simulation frame in the active subcase, query Temperature for selected model nodes, preserve node and component identifiers, check coordinate stability and write both a raw CSV and an inventory. This is a useful engineering route because it avoids directly reverse-engineering a proprietary binary format.

The result must be described carefully. The script has not been parsed or executed inside HyperView in the present environment, and no Cast H3D was available. The ability of the installed Cast 2024.1 configuration to write a suitable all-part H3D has not been established. Other result fields appear in the inventory only. This release therefore automates a conditional Temperature export, not all Cast data. The user must still confirm the part, coordinate frame, units, time labels and expected node coverage.

The 2025.1 run-control route is also separate from extraction. It can request the documented simulation stages and list H3D files after a run when the relevant preference is active. A manifest proves that files were found and records their sizes; it does not prove which fields, times or parts they contain. The next integration test must compare extracted values against Cast or HyperView callouts at several known nodes and times.

## 5.3 Verification evidence

All application Python files compiled successfully under the current Python 3.14 environment. Six unit tests passed: tests for the generated Cast exporter and tests for moisture-layer accounting across simple, curved and invalid cavity cases. The exporter test checks that the generated text contains expected Query Control calls, frame traversal, output names and coverage checks. It is a source-level test, not a HyperView integration test.

A prior code review in this project reported that the IF97 saturation-pressure routine agreed with reference values at 300 K, 373.15 K and 500 K to within 0.001%, that a 1D test water balance closed to approximately 10⁻¹⁵ kg/m², and that its energy residual was about 10⁻⁴ J/m² against approximately 3.6 MJ/m² of boundary heat. These are useful numerical checks for implementation bookkeeping. They do not establish that the chosen physics represents a real foundry mould.

A review also found that the explicit 1D solver could become very slow as permeability increased. In the test quoted in that review, a 20-cell, 0.1 m column heated at 600 °C for 60 s took about 13 s at 10⁻¹² m² and about 61 s at 10⁻¹¹ m²; a 10⁻¹⁰ m² case did not finish within roughly two minutes. These timings are a warning from that test setup, not a comprehensive performance benchmark. A 40-cell, 20-minute run taking hours was an extrapolation, not a measured result. The current report treats stiffness and runtime as an explicit engineering risk.

## 5.4 Reliability and performance

The explicit solver time step is constrained by both thermal diffusion and Darcy mass transfer. As cells become smaller, the thermal stability limit decreases approximately with the square of cell width. At higher permeability, pressure-driven transfer can force additional retries to protect donor-cell inventories. Plain Python loops and repeated phase-equilibrium updates can add further cost. The 3D solver also stores multiple fields at multiple output times and limits the grid to 20,000 cells and estimated saved output to 256 MiB.

The near-term improvement should be measured, not assumed. First, add a preflight cost estimate for likely internal steps and output storage. Next, profile the code and vectorise cell operations where possible. If the Darcy restriction remains dominant, replace the most restrictive explicit transport step with a stable implicit method and compare it against the existing conservative implementation on manufactured cases. Any change should preserve mass and energy accounting and be rerun against the same benchmarks.

## 5.5 Interpretation of present capability

The workbench can organise thermal input, run research calculations and show where data are missing. It cannot yet provide an engineering prediction of local condensation or total steam generation for an arbitrary casting. Predicted gross evaporation is not measured outlet flow. Net venting in the current model is a boundary flux under the modelled pure-steam assumptions. The transient vent overlay treats gross evaporation as if it were immediately available to the cavity and uses fixed gas properties; it is an upper-bound comparison, not a coupled pressure solution.

The original practical advantage remains reduced disruption to existing Inspire Cast workflows. That advantage will be real only when the generated acquisition step is verified against the user’s output, the mapping to the sand domain is defensible and the moisture model performs well against independent tests. At this stage, the strongest deliverable is the inspectable workflow and the clearly bounded prototype, not a claimed validated solver.

# CHAPTER SIX: RECOMMENDATIONS

## 6.1 Immediate data-path work

1. Use one completed Inspire Cast 2024.1 run with the exact installed build and preserve its run folder, result files and sensor-location file.
2. Open the candidate H3D in HyperView 2024.1. Confirm Temperature is transient, select a known subcase and compare several nodal values against HyperView callouts at the same frame.
3. Run the generated Tcl script and inspect its CSV schema, component identity, coordinate frame, time labels, duplicate handling and node count. Confirm failed runs leave no partial CSV presented as complete.
4. Confirm which components represent mould sand and casting. Compare all-node coverage and result units against the expected model domain before mapping a plane or cavity wall.
5. If 2024.1 cannot create a suitable H3D, evaluate documented text, sensor or solver-postprocessor outputs. Do not parse undocumented binaries as a production path.
6. When 2025.1 is available, test the API script inside Cast and verify requested stages, H3D preference behaviour and manifest contents independently.

## 6.2 Solver reliability work

1. Add manufactured-solution tests for zero mobile water, isothermal equilibrium, closed water boundaries and analytical pure-conduction limits.
2. Check local and global water balances, signed cavity exchange, boundary heat and latent-energy terms on hand-countable grids.
3. Run grid and time-step refinement on representative low, nominal and high permeability cases. Record changes in peak temperature, evaporation, vented mass and condensation-band position.
4. Add a preflight warning for estimated internal steps, expected run time and output size; profile and vectorise hotspots before replacing numerical methods.
5. If an implicit transport method is introduced, compare it with the explicit method using manufactured cases and retain a reproducible benchmark set.
6. Exercise import edge cases: ambiguous units, missing frames, repeated IDs, mismatched coordinates, sparse wall planes and non-temperature results.

## 6.3 Experimental validation

A first physical benchmark should use a documented sand recipe with moisture, density, porosity, grain-size distribution, shape, compactibility and permeability test conditions. Record the alloy and pour conditions, interface temperature, mould dimensions, vent locations, outside temperature and relative humidity. Measure temperatures at multiple known distances from a planar interface and compare with predicted histories at locations not used to set the boundary conditions. Where feasible, measure water redistribution or outlet gas flow and composition independently. Temperature agreement alone is insufficient to validate moisture or steam output.

After the planar case, use a curved or core-like geometry. Keep calibration runs separate from validation runs. Report sensor uncertainty, mapping tolerance, residual metrics, mass and energy closure, and grid/time-step sensitivity. Do not claim broad transfer to another sand recipe or casting geometry from one test.

## 6.4 User-interface and release work

Continue to keep the first screen task-oriented: choose data, review units and coverage, record sand properties, then choose an analysis. Keep advanced numerical inputs behind an advanced section and explain terms next to the control that uses them. The previously fixed startup and scrolling issues should be rechecked on the packaged application on a normal Windows desktop. The current executable was built with manual Tcl/Tk bundling; a successful PyInstaller build does not by itself confirm startup on another machine.

The result import screen should continue to show the evidence it has checked and what remains user-confirmed. In particular, report raw frame labels separately from mapped seconds, display result type, component identity and unit assumptions, and show coverage against both imported data and the user-entered expected schedule. Do not imply that these checks establish Cast’s expected mesh coverage.

## 6.5 Longer-term development

A later solver should include at least water-vapour and dry-air mass conservation, mixture pressure, temperature-dependent transport data, capillary or bound-water storage where evidence requires it, improved vent and cavity gas balances, and geometry mapped from the actual casting/mould mesh. It should distinguish gross evaporation, condensation, pore inventory and vented water. A coupled casting-side heat-flux boundary is preferable to imposing the same full-field mould temperature that the solver is intended to predict.

AI interpretation should remain a later decision-support layer. It can help explain evidence and point to inconsistencies, but only after the underlying data are traceable and the numerical model has passed validation. It should not select a defect verdict or turn an uncertain screen into a claim of process causation.

| Stage | Required evidence | Release decision |
|---|---|---|
| A. Cast acquisition | Successful 2024.1 H3D or documented fallback; correct fields, time, units, coordinates and domain coverage. | Only then claim repeatable full-field Temperature import for that route. |
| B. Numerical verification | Manufactured heat, water and phase-change tests; balance closure; grid/time-step refinement. | Only then describe the solver as numerically verified for stated cases. |
| C. Physical validation | Independent thermocouple, moisture and gas-flow comparison on documented sand and casting conditions. | Only then state accuracy for the tested validity range. |
| D. Production evaluation | Repeated blind cases, usability review, failure handling and runtime assessment. | Only then consider process recommendations for production use. |

# CHAPTER SEVEN: CONCLUSION

This project has expanded the original vent-efficiency calculator into a foundry analysis workbench with structured Cast-data handling, material and geometry records, a 1D moisture prototype, an experimental 3D model, validation comparisons, regional reports and optional solver and AI review links. The application now includes a generated HyperView 2024.1 Tcl route that is designed to export all nodal Temperature frames from an already loaded H3D and to inventory other available result types. The 2025.1 script supports run control and H3D file inventory. These routes establish useful integration work, but neither proves that all Cast data are available to the application.

The physical models use conservative heat and water bookkeeping, IF97 saturation pressure, local equilibrium and Darcy vapour flow. They make assumptions that are too strong for general production prediction, including pure-steam pore gas, constant permeability, mobile water only, instantaneous phase change and simplified geometry. The current unit tests and balance checks support code development, but no representative Cast H3D or independent green-sand validation experiment has been used. The explicit solver also needs performance work before larger routine cases are practical.

The next stage should focus on one real Cast data path and one measured planar sand benchmark. If the extracted data, units and component mapping agree with HyperView and the numerical solution passes manufactured cases and measured comparisons, the workbench can be extended with more confidence. Until then, its results should be treated as engineering research estimates and not as validated operating instructions.

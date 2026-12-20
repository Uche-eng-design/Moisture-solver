# Volume mesh and coupled liquid transport

## Using the volume mesh

Open **Set conditions & run → Volume mesh · experimental**. Select the Cast heat history and sand reference in the usual steps first. Export the sand volume from your CAD or meshing tool as a Gmsh 2.2 ASCII mesh with linear tetrahedra. Assign physical surface groups to the metal contact and outside-air faces. Export the physical volume as well as the surface groups. Choose millimetres or metres in the app before importing.

Enter the physical surface tag numbers separated by commas. Metal contact tags use the selected Cast temperature history. Outside-air tags use the ambient convection input. Vapour-open tags use the outside humidity and temperature. All remaining faces are insulated and sealed. Each boundary condition applies to the entire tagged face group. The app reports mesh volume, surface tags and maximum nonorthogonality after import.

For liquid flow, enable **Include coupled Richards liquid flow**. Enter measured residual water content, van Genuchten alpha and n, and saturated hydraulic conductivity in Advanced. The volume mesh currently accepts isotropic conductivity, so Kx, Ky and Kz must be equal. The structured solver supports directional conductivity. Save the volume fields as NPZ to obtain cell centres, volumes, connectivity and time dependent fields.

## Numerical method

The independently written Python implementation uses cell-centred finite volumes. Each internal face contributes equal and opposite fluxes to adjacent cells. The tetrahedral solver reconstructs gradients by weighted least squares and applies a nonorthogonal correction to face-normal gradients. Boundary heat transfer uses a half-cell conduction resistance in series with convection or contact resistance. Heat and vapour use implicit time steps. The vapour model uses a pure water-vapour Darcy pressure gradient.

Richards transport uses the mixed water-content form with van Genuchten retention and Mualem conductivity. A BDF solve advances liquid content on internal faces. After each transport step, local liquid/vapour equilibrium updates temperature and phase inventories. This liquid state enters the next heat/steam step. The structured cavity pressure loop also uses the updated liquid state on every iteration.

Liquid sensible-heat advection is omitted. The sequential coupling has time-splitting error. The model assumes local phase equilibrium, fixed porosity and hydraulic properties, no ice and no liquid flow through boundary faces. The tetrahedral solver has no cavity pressure network or spatial dry-air/binder transport. Strongly skewed meshes can produce nonphysical values. Faces above 80° nonorthogonality are rejected and some lower-quality meshes can still fail. Least-squares gradients near boundaries can be rank deficient. Refine the mesh and timestep and inspect conservation residuals before interpreting results.

## Comparing with OpenFOAM

Run an independently configured OpenFOAM case with equivalent geometry, boundary conditions, properties and units. Export sampled temperatures into a CSV with `time_s,x_m,y_m,z_m,temperature_c` columns. In the Volume mesh tab, enter the maximum acceptable sample distance and select **Compare external temperature CSV** after running. The comparison uses the nearest tetrahedron centre and linear time interpolation. It reports bias, mean absolute error and root mean square error. Samples outside the distance or time limits stop the comparison. A close match is useful evidence and does not validate the physical model by itself. The existing OpenFOAM adapter can launch a separately prepared case when OpenFOAM is installed.

## References

- [OpenFOAM finite volume schemes](https://doc.openfoam.com/2606/tools/processing/numerics/schemes/)
- [OpenFOAM mesh description](https://www.openfoam.com/documentation/user-guide/4-mesh-generation-and-conversion/4.1-mesh-description)
- [van Genuchten, 1980, hydraulic conductivity](https://doi.org/10.2136/sssaj1980.03615995004400050002x)
- [Mass-conservative finite volume methods for Richards equation](https://www.sciencedirect.com/science/article/pii/S0309170804001204)
- [Nonorthogonal cell-centred finite volume diffusion](https://arxiv.org/abs/1806.09180)
- [OpenFOAM licence](https://openfoam.org/licence/)

No OpenFOAM source is included in these new modules. The implementation is experimental and has not been independently validated against a casting experiment or an OpenFOAM case.

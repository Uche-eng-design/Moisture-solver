# Metal specific-heat reference entries

## Scope

The Materials screen contains a small reference aid for casting-metal specific heat (`Cp`). It is separate from the green-sand thermal-property fields and does not currently feed the sand or moisture solvers. A selected value is editable. For user-supplied inputs, record alloy chemistry/temper, source, and validity interval in the custom source field.

## Source data

The entries are transcribed from Table 4 in Juan J. Valencia and Peter N. Quested, “Thermophysical Properties,” *ASM Handbook, Volume 15: Casting* (ASM International, 2008), pp. 468–481, DOI: <https://doi.org/10.1361/asmhba0005240>. The chapter identifies the entries as compiled data and advises evaluating source reliability rather than using literature values indiscriminately.

| Entry | Composition printed in source | Implemented data | Limits |
|---|---|---|---|
| A319 / LM4 | Al-3Cu-5Si-1Zn-0.35Ni-0.4Mn-0.1Mg (wt%) | The printed equation `Cp = 0.7473 + 2e-4 T + 5e-7 T²` (J/g·K, `T` in K), evaluated only from 298 to 780 K and converted to J/kg·K. The software displays the range of this equation over that interval. | Composition-specific compiled data, not a guaranteed value for every A319 melt. It is not extrapolated to the listed solidus or liquidus and does not describe latent heat or mushy/liquid enthalpy. The source's separately tabulated Cp-at-25°C value differs from evaluation at 298 K; verify against cited Ref. 16 before engineering use. |
| A356 / LM25 | Al-7Si-0.5Fe-0.4Mg-0.3Mn-0.2Cu-0.1Ni-0.2Ti (wt%) | Only the source's two tabulated Cp anchors: 880 J/kg·K at 25°C and 1160 J/kg·K at its listed liquidus of 887 K (613.85°C). | The source also prints a polynomial whose direct evaluation at 298 K does not reproduce its listed 25°C Cp. To avoid encoding a conflicting curve, the app accepts only those two exact anchor temperatures and does not interpolate or extrapolate. Verify the original cited Ref. 16 before broadening this entry. |

The displayed Cp span is not a statistical uncertainty range. It only summarizes a polynomial's output span or the listed point values. It must not be used as a general min/max interval for a different chemistry, temper, casting temperature, or phase.

## Not supplied by these entries

Neither entry provides the complete property set needed for casting simulation. The app does not infer alloy density, conductivity, viscosity, surface tension, latent heat, solid fraction, or a self-consistent enthalpy curve from this Cp panel. The handbook's listed latent heat and phase temperatures are not yet wired into the app's casting thermal model. These values are reference context only; a solver-ready property set should come from the actual alloy specification, measurements, or a validated database with matching chemistry and phase coverage.

## Sand structure and permeability records

The Materials workspace records binder/sand system, median grain diameter, grain-shape method, compactibility/compaction, measured permeability and its test conditions, and clay/binder/moisture notes in project files. The free-text record is provenance only. An additional numeric input can be explicitly applied to the moisture solver as intrinsic permeability in m² or converted from an AFS permeability number using the same conversion implemented in the legacy vent calculator:

`k = P_AFS × μ_air(293.15 K) × (0.01 m/min ÷ 60) ÷ (98.0665 Pa ÷ 0.01 m)`

The conversion assumes the AFS number follows its stated air-flow definition and uses dry-air viscosity at 20 °C. It does not correct for moisture, anisotropy, compaction, pressure dependence, or temperature. Preserve the original value, test gas and conditions; confirm the test method is compatible before applying the converted result. The run sidecar records the actual solver permeability and whether it matches the numeric Materials-tab value. This unit conversion is not a green-sand empirical correlation and does not replace measurement.

Do not use the modified Kozeny estimate from Sundaram et al. (2024) as a green-sand default. The reported calibration used five 2% furan-resin bonded samples; the study's porosity applicability interval of 0.26–0.60 does not establish transferability to bentonite green sand. Its reported agreement is a useful research lead for furan systems, not validation for this workbench or for green sand. [Primary article](https://doi.org/10.24425/afe.2024.149256).

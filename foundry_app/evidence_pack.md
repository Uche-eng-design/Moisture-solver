# Foundry review evidence pack

This is a compact routing index for AI review. It contains original short summaries, source identifiers, and a paraphrased Campbell checklist; it does not reproduce copyrighted books or papers.

## Included high-level findings

- **FUKUSAKO-1978:** Green-sand heating forms mobile dry, evaporation/saturated, condensation, and relatively unaffected regions. Conduction and steam transport/condensation both matter; interface curvature changes condensation-layer width. Fukusako et al. (1978), DOI `10.11279/imono.50.5_310`.
- **KATASHIMA-1973-1979:** Steam movement through mould sand is pressure driven and unlike air-only flow; measured gas pressure and moisture conditions change with time. Katashima & Matsuura (1973), DOI `10.11279/imono.45.10_865`; Katashima et al. (1979), DOI `10.11279/imono.51.5_265`.
- **SCHIEBEL-2018:** Neutron radiography gives direct evidence of water transport and links moisture/temperature states to wet tensile strength for one bentonite-bonded recipe and test geometry. Do not universalize its numbers. DOI `10.1007/s11242-017-0968-z`.
- **KHALIFA-MZALI-2024:** Green-sand conductivity depends on moisture, active clay, compactibility and permeability for the tested recipes/method. Use measured recipe-specific values. DOI `10.1186/s44147-024-00493-9`.
- **SUNDARAM-PERMEABILITY-2024:** Foundry core permeability can vary regionally; micro-CT/Kozeny-derived routes need measured local material inputs and applicability checks. DOI `10.24425/afe.2024.149256`.
- **VERGNANO-2024:** Thermal property identification can use inverse fitting to measured temperature histories; virgin/reused sand differences matter. DOI `10.3390/machines12060414`.
- **SUNDARAM-GAS-2025:** Sand mixtures emit gases beyond steam; thermal analysis plus measured gas evolution provides a validation route. The study does not identify all gas chemistry/decomposition mechanisms. DOI `10.1007/s40962-024-01417-2`.
- **WIELGOSZ-2025:** Gas composition can be sampled in situ, but sampling requires conditioning and cross-checks. DOI `10.1016/j.mex.2025.103366`.
- **SERTUCHA-LACAZE-2022:** Sand-mould cast-iron defects have interacting sand-, mould/geometry-, and alloy-related origins. Visual similarity can mislead; distinguish mechanisms using morphology, location, metallurgy, and process records. DOI `10.3390/met12030504`.
- **CAMPBELL-RULES-2004-2008:** Brief original paraphrase of Campbell's ten rule topics for issue-spotting, not a substitute for his book and not an automated rule verdict: (1) check melt quality/cleanliness; (2) screen for turbulent surface-film entrainment; (3) screen for laminar film folding when a front stops or reverses; (4) check bubble entrapment; (5) check core gas generation and escape; (6) check shrinkage feeding; (7) check convection-related damage; (8) check segregation; (9) check residual stress and quench-like cooling; (10) define location points for process/design control. These prompts require the relevant measurements and foundry context. The topic list is supported by Campbell, *Castings Practice: The Ten Rules of Castings* (Elsevier, 2004), and the ASM Handbook abstract “Casting Practice: Guidelines for Effective Production of Reliable Castings” (2008), DOI `10.31399/asm.hb.v15.a0005277`.
- **IAPWS-IF97:** Use a recognized water/steam formulation and account for water-vapour partial pressure in non-condensable gas mixtures. IAPWS official release: `https://iapws.org/technical-guidance/release/IF97-Rev`.

## Product-specific advisory checks

Ask whether the data represent mould sand, casting, core, coating, or air. Check units and timestamp coverage; temperature alone does not determine heat flux or steam source. Do not infer a defect from one scalar. Review filling continuity, free-surface/turbulence indicators, air and oxide-film entrainment risk, solidification/feeding, gas-pressure, thermal gradients, and venting only when the relevant result fields exist. Report alternative mechanisms and a measurement that could distinguish them. Keep defect classification separate from root-cause confidence and customer acceptance criteria.

## Source boundary

The Campbell list above is a brief paraphrased index of the rule topics, not the book text. The app must not generate quotations, page-specific claims, or detailed interpretations of the book unless the user supplies licensed source material. All literature values remain recipe- and method-specific; no universal sand properties are implied.

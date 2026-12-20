# Release 5.0.3 — validate vent inputs and restore sand flow

- Added field-specific ranges to the Qt vent calculator. Gas temperature fraction is restricted to 0–1; sand moisture is restricted to 0–15% on a dry-sand basis for this screening model. Typical production green-sand targets are lower and depend on the foundry's process.
- Added validation in the calculation layer as well as widget limits, so invalid values cannot be passed through by editing/importing data outside the normal controls.
- Restored the permeable-sand path contribution: users can specify the fraction of cavity surface exposed to sand and the sand path length. A zero path length requests a geometry-based estimate; AFS permeability zero disables this contribution.
- Split results into vent-opening capacity and sand-path capacity so the permeability contribution is visible.
- Restored the safety margin/factor of safety and allowable/required pressure display: allowable back-pressure divided by required back-pressure, matching the legacy result.
- Put the calculate action before the result it updates and display unexpected calculation errors in the window.
- Kept the model labelled as a quasi-steady average-rate screen. These checks improve input safety and transparency; they do not validate the simplified physical model.

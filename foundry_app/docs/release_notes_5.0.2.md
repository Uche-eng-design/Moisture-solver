# Release 5.0.2 — restore vent safety margin

- Restored the vent result's safety margin (factor of safety), calculated as allowable back-pressure divided by required back-pressure, matching the legacy vent results.
- The result now shows allowable and required back-pressure beside the factor. It reports when no added pressure is required or when required pressure is above the model limit instead of showing a misleading numeric factor.
- The evacuation efficiency percentage remains capped at 100%; the safety margin retains its uncapped pressure ratio.

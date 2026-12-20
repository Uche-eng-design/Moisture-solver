# Release notes: 3.9.53-dev

## Inspire Cast sand properties and friendlier interaction

- Materials automatically load the Green-Sand record on startup, then can discover and read other local Inspire Cast `materials.xml` entries without modifying vendor files. Green-Sand, Silica-Sand, and Furan-Sand density, specific heat, and conductivity tables are imported in their listed temperature ranges.
- Scalar fields load at 25 °C or the lowest common valid temperature where a table does not cover 25 °C. The experimental 1D and 3D moisture models receive paired, linearly interpolated Cp/k(T) rows from the selected Cast material table. Dry density remains a scalar reference property.
- When no local Cast database is installed, the app has a published Green-Sand database fallback. The UI identifies the source and says values are not measurements of the user's prepared sand. Measured batch values can replace them.
- Start Here includes an optional three-step progress path for Cast data, sand properties, and a first calculation. It has no streaks, deadlines, or loss mechanics.
- Buttons are rounded and show a moving gold perimeter glint on pointer hover, with a visible keyboard-focus ring and keyboard activation.

## Limits

- Cast's material library values describe Cast's named material records, not necessarily the user's sand grain distribution, binder/clay, moisture, compaction, or mould density. Check the recipe and validate against measurements before using for engineering decisions.
- The app does not yet solve a fully coupled multi-phase liquid-water/steam/air transport model. The moisture models remain research prototypes with their documented assumptions and validation gaps.

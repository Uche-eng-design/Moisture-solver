# Release 5.1.1 — point-file handoff and typeset Level One equations

- Corrected the Cast point-file guidance: Inspire Cast 2024.1 can export/import sensor locations as CSV/TXT from **Run Analysis → Advanced → Sensors**. This file contains sparse sensor IDs and coordinates, not the sensor temperature time histories or a full mould surface mesh.
- Added a visible PySide action to join an imported sensor-temperature history to the separate Cast sensor-location file by ID, with coordinate-unit normalization and unmatched-ID rejection.
- Added rendered math equations to the Level One tab for triangle area, the heat/latent-energy balance, and the per-triangle gross-steam rate. The app uses mathematical typesetting rather than literal formula text.
- Added Matplotlib as a declared runtime dependency for equation typesetting.
- The app remains a file handoff: it does not attach to a running Inspire Cast process or pull files out of Cast automatically. Sensor exports, copied histories, full-field H3D, and mesh connectivity remain separate data routes.

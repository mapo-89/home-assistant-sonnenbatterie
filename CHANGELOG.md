# Changelog

## 0.1.0

### Added

- Local JSON API v2 integration for sonnenBatterie, with setup through the Home Assistant UI in English and German.
- Sensors for state of charge, power, energy counters, charging limits and device diagnostics.
- Optional controls for grid charging, discharge hold and resuming the automatic mode configured for each battery.
- A grid charging setpoint based on the inverter rating and capped by the configured power limit.
- A dedicated action and button to stop grid charging while keeping discharge on hold, plus feedback sensors for the grid charging request and discharge hold.

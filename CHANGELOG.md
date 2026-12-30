# Changelog

## v0.1.3 - 2026-12-30

### 🔧 Chores
- Automate validated GitHub releases
- Review release changes before version preparation
- Prepare approved releases automatically

## v0.1.2 - 2026-12-30

### ✨ Features
- Add battery device information and diagnostics

### 🐛 Fixes
- Keep device diagnostics from delaying telemetry
- Restrict version commits to generated metadata

### 📦 Dependencies
- Enable Dependabot version updates
- Bump actions/setup-python from 5 to 7 (#5)
- Bump actions/checkout from 4 to 7 (#6)

### 🔧 Chores
- Add release preparation and validation

## 0.1.1

### Fixed

- Retry temporary HTTP 401 and 403 responses during polling after 1, 5 and 10 minutes, automatically resuming when authentication succeeds.
- Request reauthentication after repeated rejection and reliably reload the integration even when the same API token is supplied again.
- Avoid optional API requests when the primary authenticated request fails and include HTTP status codes or connection error types in diagnostic messages.

## 0.1.0

### Added

- Local JSON API v2 integration for sonnenBatterie, with setup through the Home Assistant UI in English and German.
- Sensors for state of charge, power, energy counters, charging limits and device diagnostics.
- Optional controls for grid charging, discharge hold and resuming the automatic mode configured for each battery.
- A grid charging setpoint based on the inverter rating and capped by the configured power limit.
- A dedicated action and button to stop grid charging while keeping discharge on hold, plus feedback sensors for the grid charging request and discharge hold.

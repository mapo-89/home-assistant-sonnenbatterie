# Home Assistant sonnenBatterie

[![Version](https://img.shields.io/badge/version-0.1.1-03a9f4.svg)](custom_components/sonnenbatterie/manifest.json)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-Custom%20Integration-41BDF5.svg?logo=homeassistant&logoColor=white)](https://www.home-assistant.io/)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/)
[![GitHub issues](https://img.shields.io/github/issues/mapo-89/home-assistant-sonnenbatterie.svg)](https://github.com/mapo-89/home-assistant-sonnenbatterie/issues)
[![GitHub stars](https://img.shields.io/github/stars/mapo-89/home-assistant-sonnenbatterie.svg?style=flat)](https://github.com/mapo-89/home-assistant-sonnenbatterie/stargazers)
[![Last commit](https://img.shields.io/github/last-commit/mapo-89/home-assistant-sonnenbatterie.svg)](https://github.com/mapo-89/home-assistant-sonnenbatterie/commits/main)

[![Open Home Assistant and add this repository to the Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=mapo-89&repository=home-assistant-sonnenbatterie&category=integration)

<a href="https://buymeacoffee.com/mapo"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy Me a Coffee" height="60"></a>

An unofficial Home Assistant custom integration for monitoring and controlling a sonnenBatterie through its local JSON API v2.

## Features

- Live readings for state of charge, battery power, solar production, household consumption and grid power.
- Separate charge and discharge power sensors and persistent kWh counters for the Energy dashboard.
- System status, backup reserve and diagnostic sensors where supported by the battery firmware.
- Optional controls for operating modes and charge or discharge setpoints, with a configurable power limit.
- Setup, reconfiguration and options in the Home Assistant UI in English and German.

## Requirements

- Home Assistant 2026.11.3 or newer.
- A sonnenBatterie reachable on the local network with JSON API v2.
- A local API token from **Software Integration** in the battery dashboard. Enable read access there. Enable write access if you plan to control the battery.

## Installation

### Home Assistant Marketplace

Use the Marketplace button above to add this repository as a custom **Integration**, then install **sonnenBatterie**. Restart Home Assistant and go to **Settings → Devices & services → Add integration** to set it up. [Home Assistant Marketplace documentation](https://www.home-assistant.io/integrations/marketplace/)

### Manual installation

1. Download `sonnenbatterie.zip` from the [latest GitHub release](https://github.com/mapo-89/home-assistant-sonnenbatterie/releases/latest).
2. Extract the archive into your Home Assistant configuration directory so that `custom_components/sonnenbatterie/manifest.json` is in place.
3. Restart Home Assistant.
4. Go to **Settings → Devices & services → Add integration** and select **sonnenBatterie**.

## Configuration

| Setting | Description |
| --- | --- |
| Address | Local IP address or hostname. You can include a port and an `http://` or `https://` scheme. |
| API token | Token from the battery dashboard. |
| Polling interval | Defaults to 15 seconds. The permitted range is 5 to 300 seconds. |
| Device control | Off by default. |
| Power limit | Required when device control is enabled. Choose a limit in watts that suits your battery and installation. |

Use **Reconfigure** to update the address or token and **Configure** to edit the other settings. Home Assistant reloads the config entry after you save.

## Entities

| Group | Readings |
| --- | --- |
| Battery | Usable and raw state of charge, remaining energy, full charge energy, battery power, charge power and discharge power. |
| Energy dashboard | Charged and discharged energy in kWh. Each counter integrates the corresponding AC power since setup and skips extended gaps in measurements. |
| Home and grid | Solar production, household consumption, grid power, grid import and grid export in W. |
| Status | Operating mode, system status, charging, discharging and discharge lockout. |
| Diagnostics | Backup reserve, frequency, voltages, current, temperatures, state of health and charge cycles, depending on firmware. |

Signed battery power is negative while charging and positive while discharging. In the Energy dashboard, use **Charged energy** for energy going into the battery and **Discharged energy** for energy coming out. These counters estimate AC energy from power readings. Missing samples or longer polling intervals can cause them to differ from the battery's own readings.

When supported by the firmware, the device information panel displays the reported software version and serial number. The **Installed battery modules** diagnostic sensor reports the module count. These configuration values are refreshed hourly.

The diagnostic sensors **Maximum inverter power** and **Inverter AC import limit** report separate limits in watts. **Battery charge current limit** is reported in amperes. Availability depends on firmware. The configured power limit still governs write actions.

For external controllers, **Grid charging request active** and **Manual discharge hold active** reflect the requested control state from the battery's operating mode and reported setpoint. They remain distinct from the measured charging and discharging states. In manual mode they are unavailable if the battery provides no setpoint or is set to forced discharge.

## Actions

Enable device control in the integration options and write access in the battery dashboard. The **Operating mode** select entity appears when device control is enabled. Supported modes depend on the battery model and firmware. Set **Automatic mode to resume** per battery in the integration options. Stop grid charging and resume discharge use that mode unless the action specifies an override.

```yaml
action: sonnenbatterie.set_operating_mode
data:
  mode: manual
```

Accepted values are `manual`, `self_consumption`, `extension`, `time_of_use` and `automatic_optimization`.

```yaml
action: sonnenbatterie.set_power
data:
  direction: charge
  watts: 500
```

Nonzero setpoints require manual mode. Use `discharge` to discharge the battery. The integration sends the setpoint once. The battery firmware determines how long it remains active.

```yaml
action: sonnenbatterie.stop
```

This action sends a 0 W setpoint in both directions. You can then select the desired operating mode on the device or through an action.

```yaml
action: sonnenbatterie.refresh
```

If you have more than one battery configured, include `config_entry_id`. When migrating an existing setup, compare the sensor readings and check which automations already set operating modes or power setpoints.

### Grid charging and discharge

With device control enabled, the sonnenBatterie device page shows buttons to start or stop grid charging and to resume or stop discharge. Set **Grid charging setpoint** before pressing **Start grid charging**. It defaults to the reported inverter rating, capped by the configured power limit. If the battery provides no rating, the default is 500 W or the configured limit if lower. Home Assistant remembers manual selections. Changing the setpoint field alone does not send a command to the battery. The **Stop grid charging** and **Resume automatic discharge** buttons return the battery to its configured automatic mode. Use **Stop grid charging and keep discharge hold** to end manual charging while keeping discharge on hold.


| Action | Behavior |
| --- | --- |
| `sonnenbatterie.start_grid_charging` | Switch to manual mode and request the required `watts` setpoint, up to the lower of the inverter rating and the configured power limit. The charger may also use available solar power. |
| `sonnenbatterie.stop_grid_charging` | End manual charging and return to automatic operation. |
| `sonnenbatterie.stop_grid_charging_keep_hold` | End manual charging at zero watts while keeping the discharge hold. If the battery is already in a supported automatic mode, its mode and setpoint are left as they are. |
| `sonnenbatterie.start_discharge` | Return to automatic operation so the battery can discharge on demand. |
| `sonnenbatterie.stop_discharge` | Switch to manual mode and send a 0 W discharge setpoint. |

Both actions that return to automatic operation accept an optional `mode` override. The initial setting for each battery is `self_consumption`. Choose `automatic_optimization` in the device options if that is the normal mode for your battery.

```yaml
action: sonnenbatterie.start_grid_charging
data:
  watts: 500
```

## Security

Protect your API token and Home Assistant backups. Keep access to the battery API on your local network. See [SECURITY.md](SECURITY.md) for reporting guidance.

## Troubleshooting

- **Connection failed.** Check that Home Assistant can reach the battery, that JSON API v2 read access is enabled and that the token is correct. During normal operation, temporary authentication rejections are retried after 1, 5 and 10 minutes before requesting reauthentication. Readings remain unavailable while the API cannot be reached; successful polling resumes automatically if the saved token works again during the retry window.
- **Missing diagnostic reading.** In **Settings → Devices & services → Entities**, check whether the entity is disabled and whether your firmware provides the reading.
- **Write command rejected.** Check write access, the operating mode and the configured power limit. Active sonnen services can restrict the write API.
- **More detail needed.** Temporarily enable debug logging for `custom_components.sonnenbatterie` and redact credentials before sharing logs.

## Development validation

```bash
python -m compileall -q custom_components/sonnenbatterie
python -m unittest discover -s tests -v
```

GitHub Actions checks Python, JSON and YAML and tests setup and write actions against a simulated battery.

## License

MIT. See [LICENSE](LICENSE). sonnen and sonnenBatterie are trademarks of their respective owners.

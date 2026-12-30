"""Exercise Home Assistant against a local simulated sonnenBatterie."""

import asyncio
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp import web
from homeassistant import config_entries, loader
from homeassistant.bootstrap import async_from_config_dict
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "sonnenbatterie"


class SonnenIntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        shutil.copytree(
            ROOT / "custom_components", Path(directory) / "custom_components"
        )
        self.addCleanup(sys.modules.pop, "custom_components", None)
        self.mode = "2"
        self.writes = []
        self.failure = None
        self.read_failure = None
        self.device_information = {}
        self.power = -500
        self.inverter_rating = 4600
        self.setpoint = 0
        app = web.Application()
        app.router.add_route("*", "/api/v2/{path:.*}", self.respond)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        self.address = f"127.0.0.1:{runner.addresses[0][1]}"

        self.hass = HomeAssistant(directory)
        loader.async_setup(self.hass)
        self.addAsyncCleanup(self.hass.async_stop, force=True)
        self.assertIsNotNone(await async_from_config_dict({}, self.hass))
        await self.hass.async_start()

    async def respond(self, request):
        path = request.match_info["path"]
        if request.headers.get("Auth-Token") != "fixture-token":
            return web.Response(status=401)
        if request.method == "GET":
            if path == "latestdata" and self.read_failure:
                return web.Response(status=self.read_failure)
            if path in ("latestdata", "status"):
                return web.json_response(
                    {
                        "USOC": 42,
                        "RSOC": 50,
                        "BackupBuffer": 0,
                        "Pac_total_W": self.power,
                        "GridFeedIn_W": -100,
                        "OperatingMode": self.mode,
                        "SetPoint_W": self.setpoint,
                        "BatteryCharging": True,
                        "RemainingCapacity_Wh": 4200,
                    }
                )
            if path == "configurations/IC_InverterMaxPower_w":
                return web.json_response(
                    {"IC_InverterMaxPower_w": str(self.inverter_rating)}
                )
            if path.startswith("configurations/"):
                field = path.removeprefix("configurations/")
                if field in self.device_information:
                    return web.json_response(self.device_information[field])
            if path == "site/limits":
                return web.json_response({"p_bess_inv_max_import_limit": 3200})
            if path == "battery":
                return web.json_response(
                    {"chargecurrentlimit": "14.5", "stateofhealth": 95}
                )
            return web.Response(status=404)
        if path == self.failure:
            return web.Response(status=403)
        if path == "configurations" and request.method == "PUT":
            self.mode = (await request.json())["EM_OperatingMode"]
        if request.method == "POST" and path.startswith("setpoint/"):
            _, direction, watts = path.split("/")
            self.setpoint = int(watts) * (-1 if direction == "charge" else 1)
        self.writes.append((request.method, path))
        return web.Response(status=204)

    async def create_entry(self):
        result = await self.hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_USER},
        )
        flow_id = result["flow_id"]
        wrong_token = await self.hass.config_entries.flow.async_configure(
            flow_id,
            {"host": self.address, "token": "wrong"},
        )
        self.assertEqual(wrong_token["errors"], {"token": "invalid_auth"})
        result = await self.hass.config_entries.flow.async_configure(
            flow_id,
            {"host": self.address, "token": "fixture-token"},
        )
        self.assertEqual(result["type"], "create_entry")
        await self.hass.async_block_till_done()
        return result["result"]

    async def action(self, action, **data):
        await self.hass.services.async_call(DOMAIN, action, data, blocking=True)

    async def test_device_information_updates_existing_device(self):
        self.device_information = {
            "DE_Software": {"DE_Software": "1.40.5"},
            "DE_Ticket_Number": "001234",
            "IC_BatteryModules": {"IC_BatteryModules": "4"},
        }
        entry = await self.create_entry()
        await entry.runtime_data._device_info_task
        registry = dr.async_get(self.hass)
        device = registry.async_get_device_by_identifier(
            (DOMAIN, entry.entry_id), entry.entry_id
        )
        self.assertEqual(device.sw_version, "1.40.5")
        self.assertEqual(device.serial_number, "001234")
        self.assertEqual(device.manufacturer, "sonnen")
        module = next(
            row.entity_id
            for row in er.async_entries_for_config_entry(
                er.async_get(self.hass), entry.entry_id
            )
            if row.unique_id == f"{entry.entry_id}_battery_modules"
        )
        self.assertEqual(float(self.hass.states.get(module).state), 4)
        self.device_information = {"DE_Software": "1.40.6", "IC_BatteryModules": 5}

        # The additional endpoints are not read on every telemetry poll.
        await entry.runtime_data.async_refresh()
        self.assertEqual(registry.async_get(device.id).sw_version, "1.40.5")
        entry.runtime_data._next_device_info = 0
        await entry.runtime_data.async_refresh()
        await entry.runtime_data._device_info_task
        updated = registry.async_get(device.id)
        self.assertEqual(updated.sw_version, "1.40.6")
        self.assertEqual(updated.serial_number, "001234")
        self.assertEqual(float(self.hass.states.get(module).state), 5)

        self.device_information = {"DE_Software": [], "IC_BatteryModules": -1}
        entry.runtime_data._next_device_info = 0
        await entry.runtime_data.async_refresh()
        await entry.runtime_data._device_info_task
        self.assertTrue(entry.runtime_data.last_update_success)
        self.assertEqual(registry.async_get(device.id).sw_version, "1.40.6")
        self.assertEqual(float(self.hass.states.get(module).state), 5)

    async def test_pending_device_information_does_not_block_telemetry(self):
        entry = await self.create_entry()
        coordinator = entry.runtime_data
        await coordinator._device_info_task
        coordinator._next_device_info = 0
        started = asyncio.Event()
        release = asyncio.Event()

        async def delayed_information():
            started.set()
            await release.wait()
            return {"IC_BatteryModules": 4}

        with patch.object(coordinator.client, "device_information", delayed_information):
            try:
                await asyncio.wait_for(coordinator.async_refresh(), timeout=1)
                await asyncio.wait_for(started.wait(), timeout=1)
                task = coordinator._device_info_task
                self.assertFalse(task.done())
                self.power = -700
                await asyncio.wait_for(coordinator.async_refresh(), timeout=1)
                self.assertEqual(coordinator.data["telemetry"]["Pac_total_W"], -700)
                self.assertIs(coordinator._device_info_task, task)
                self.assertFalse(task.done())
            finally:
                release.set()
            await coordinator._device_info_task
        self.assertEqual(coordinator.data["device_information"]["IC_BatteryModules"], 4)

    async def test_only_usable_soc_has_battery_device_class(self):
        entry = await self.create_entry()
        registry = er.async_get(self.hass)
        rows = {
            row.unique_id: row.entity_id
            for row in er.async_entries_for_config_entry(registry, entry.entry_id)
        }
        expected = {
            "state_of_charge": 42,
            "raw_state_of_charge": 50,
            "backup_buffer": 0,
            "state_of_health": 95,
        }
        for key in expected:
            registry.async_update_entity(
                rows[f"{entry.entry_id}_{key}"],
                disabled_by=None,
                original_device_class="battery",
            )
        await self.hass.config_entries.async_reload(entry.entry_id)
        await self.hass.async_block_till_done()
        for key, value in expected.items():
            state = self.hass.states.get(rows[f"{entry.entry_id}_{key}"])
            self.assertEqual(float(state.state), value)
            self.assertEqual(state.attributes["unit_of_measurement"], "%")
            device_class = "battery" if key == "state_of_charge" else None
            self.assertEqual(state.attributes.get("device_class"), device_class)
            self.assertEqual(
                registry.async_get(state.entity_id).original_device_class,
                device_class,
            )

    async def test_authentication_rejection_recovers_before_reauth(self):
        from homeassistant.exceptions import ConfigEntryAuthFailed
        from homeassistant.helpers.update_coordinator import UpdateFailed

        entry = await self.create_entry()
        coordinator = entry.runtime_data
        self.read_failure = 503
        await coordinator.async_refresh()
        self.assertFalse(coordinator.last_update_success)
        self.assertIsInstance(coordinator.last_exception, UpdateFailed)

        for status, delay in ((401, 60), (403, 300)):
            self.read_failure = status
            await coordinator.async_refresh()
            self.assertFalse(coordinator.last_update_success)
            self.assertIsInstance(coordinator.last_exception, UpdateFailed)
            self.assertEqual(coordinator.last_exception.retry_after, delay)
        self.read_failure = None
        await coordinator.async_refresh()
        self.assertTrue(coordinator.last_update_success)

        self.read_failure = 401
        for delay in (60, 300, 600):
            await coordinator.async_refresh()
            self.assertIsInstance(coordinator.last_exception, UpdateFailed)
            self.assertEqual(coordinator.last_exception.retry_after, delay)
        await coordinator.async_refresh()
        self.assertIsInstance(coordinator.last_exception, ConfigEntryAuthFailed)

        await self.hass.async_block_till_done()
        flow = next(
            flow
            for flow in self.hass.config_entries.flow.async_progress()
            if flow["handler"] == DOMAIN and flow["context"]["source"] == "reauth"
        )
        self.read_failure = None
        result = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"token": "fixture-token"}
        )
        self.assertEqual(result["type"], "abort")
        await self.hass.async_block_till_done()
        self.assertIsNot(entry.runtime_data, coordinator)
        self.assertTrue(entry.runtime_data.last_update_success)

    async def test_setup_read_control_and_reload(self):
        entry = await self.create_entry()
        self.assertEqual(entry.state, config_entries.ConfigEntryState.LOADED)
        for mode, setpoint, charging, blocked in (
            ("2", -4600, "off", "off"),
            ("1", -4600, "on", "on"),
            ("1", 0, "off", "on"),
            ("1", 500, "unavailable", "unavailable"),
            ("1", None, "unavailable", "unavailable"),
            ("2", 0, "off", "off"),
        ):
            self.mode, self.setpoint = mode, setpoint
            await entry.runtime_data.async_refresh()
            rows = {
                e.unique_id: e.entity_id
                for e in er.async_entries_for_config_entry(
                    er.async_get(self.hass), entry.entry_id
                )
            }
            for key, expected in (
                ("grid_charge_requested", charging),
                ("discharge_hold_requested", blocked),
            ):
                self.assertEqual(
                    self.hass.states.get(rows[f"{entry.entry_id}_{key}"]).state,
                    expected,
                )
        sensors = {
            state.attributes.get("friendly_name", "").lower(): state
            for state in self.hass.states.async_all("sensor")
        }
        charge = next(
            v
            for k, v in sensors.items()
            if k.endswith("charge power") and not k.endswith("discharge power")
        )
        remaining = next(
            v for k, v in sensors.items() if k.endswith("remaining energy")
        )
        self.assertEqual(float(charge.state), 500)
        self.assertEqual(float(remaining.state), 4.2)
        for name, value, unit in (
            ("maximum inverter power", 4600, "W"),
            ("inverter ac import limit", 3200, "W"),
            ("battery charge current limit", 14.5, "A"),
        ):
            reading = next(
                sensor for key, sensor in sensors.items() if key.endswith(name)
            )
            self.assertEqual(float(reading.state), value)
            self.assertEqual(reading.attributes["unit_of_measurement"], unit)
        with self.assertRaisesRegex(HomeAssistantError, "Write access is disabled"):
            await self.action("set_operating_mode", mode="manual")
        with self.assertRaisesRegex(HomeAssistantError, "Write access is disabled"):
            await self.action("start_grid_charging", watts=500)
        self.assertEqual(self.writes, [])
        self.assertFalse(self.hass.states.async_all("button"))
        self.assertFalse(self.hass.states.async_all("number"))

        options = await self.hass.config_entries.options.async_init(entry.entry_id)
        result = await self.hass.config_entries.options.async_configure(
            options["flow_id"],
            {"enable_write": True, "power_limit": 0, "scan_interval": 15},
        )
        self.assertEqual(result["errors"], {"power_limit": "power_limit_required"})
        await self.hass.config_entries.options.async_configure(
            options["flow_id"],
            {"enable_write": True, "power_limit": 700, "scan_interval": 15},
        )
        await self.hass.async_block_till_done()

        with self.assertRaisesRegex(HomeAssistantError, "manual operating mode"):
            await self.action("set_power", direction="charge", watts=500)
        await self.action("set_operating_mode", mode="manual")
        self.assertEqual(self.mode, "1")
        with self.assertRaisesRegex(HomeAssistantError, "700 W"):
            await self.action("set_power", direction="charge", watts=701)
        await self.action("set_power", direction="charge", watts=500)
        self.failure = "setpoint/charge/0"
        with self.assertRaisesRegex(
            HomeAssistantError, "Could not clear all setpoints"
        ):
            await self.action("stop")
        self.failure = None
        await self.action("stop")
        self.assertEqual(
            self.writes,
            [
                ("PUT", "configurations"),
                ("POST", "setpoint/charge/500"),
                ("POST", "setpoint/discharge/0"),
                ("POST", "setpoint/charge/0"),
                ("POST", "setpoint/discharge/0"),
            ],
        )
        self.writes.clear()
        await self.action("stop_grid_charging")
        self.assertEqual(self.mode, "2")
        with self.assertRaisesRegex(HomeAssistantError, "700 W"):
            await self.action("start_grid_charging", watts=701)
        self.assertEqual(self.mode, "2")
        await self.action("start_grid_charging", watts=550)
        self.assertEqual(self.mode, "1")
        await self.action("stop_grid_charging", mode="automatic_optimization")
        self.assertEqual(self.mode, "11")
        await self.action("stop_discharge")
        self.assertEqual(self.mode, "1")
        await self.action("start_discharge")
        self.assertEqual(self.mode, "2")
        self.failure = "setpoint/charge/500"
        with self.assertRaisesRegex(HomeAssistantError, "access denied"):
            await self.action("start_grid_charging", watts=500)
        self.assertEqual(self.mode, "2")
        self.assertEqual(
            self.writes,
            [
                ("PUT", "configurations"),
                ("PUT", "configurations"),
                ("POST", "setpoint/charge/550"),
                ("PUT", "configurations"),
                ("PUT", "configurations"),
                ("POST", "setpoint/discharge/0"),
                ("PUT", "configurations"),
                ("PUT", "configurations"),
                ("PUT", "configurations"),
            ],
        )
        self.assertTrue(await self.hass.config_entries.async_reload(entry.entry_id))
        self.assertEqual(entry.state, config_entries.ConfigEntryState.LOADED)

        entities = er.async_entries_for_config_entry(
            er.async_get(self.hass), entry.entry_id
        )
        keys = (
            "start_grid_charging",
            "stop_grid_charging",
            "start_discharge",
            "stop_discharge",
        )
        controls = {
            key: next(
                row for row in entities if row.unique_id == f"{entry.entry_id}_{key}"
            )
            for key in (*keys, "grid_charging_setpoint")
        }
        self.assertEqual(len({row.device_id for row in controls.values()}), 1)
        self.assertIsNotNone(controls["start_grid_charging"].device_id)
        setpoint = controls["grid_charging_setpoint"].entity_id
        self.assertEqual(float(self.hass.states.get(setpoint).state), 700)
        self.assertEqual(self.hass.states.get(setpoint).attributes["max"], 700)

        self.inverter_rating = 9900
        self.hass.config_entries.async_update_entry(
            entry,
            options={**entry.options, "power_limit": 12000},
        )
        await self.hass.async_block_till_done()
        self.assertEqual(float(self.hass.states.get(setpoint).state), 9900)
        self.assertEqual(self.hass.states.get(setpoint).attributes["max"], 9900)
        self.writes.clear()
        with self.assertRaisesRegex(HomeAssistantError, "9900 W"):
            await self.action("start_grid_charging", watts=9901)
        self.assertEqual(self.writes, [])

        await self.hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": setpoint, "value": 475},
            blocking=True,
        )
        self.assertEqual(self.writes, [])
        self.assertTrue(await self.hass.config_entries.async_reload(entry.entry_id))
        self.assertEqual(float(self.hass.states.get(setpoint).state), 475)
        for key in keys:
            await self.hass.services.async_call(
                "button",
                "press",
                {"entity_id": controls[key].entity_id},
                blocking=True,
            )
        self.assertEqual(
            self.writes,
            [
                ("PUT", "configurations"),
                ("POST", "setpoint/charge/475"),
                ("PUT", "configurations"),
                ("PUT", "configurations"),
                ("PUT", "configurations"),
                ("POST", "setpoint/discharge/0"),
            ],
        )

    async def test_stop_charging_with_hold_and_resume_selected_mode(self):
        entry = await self.create_entry()
        with self.assertRaisesRegex(HomeAssistantError, "Write access is disabled"):
            await self.action("stop_grid_charging_keep_hold")

        flow = await self.hass.config_entries.options.async_init(entry.entry_id)
        result = await self.hass.config_entries.options.async_configure(
            flow["flow_id"],
            {
                "enable_write": True,
                "power_limit": 4600,
                "scan_interval": 15,
                "automatic_mode": "automatic_optimization",
            },
        )
        self.assertEqual(result["type"], "create_entry")
        await self.hass.async_block_till_done()

        await self.action("stop_grid_charging_keep_hold")
        self.assertEqual(self.mode, "2")
        self.assertEqual(self.writes, [])

        await self.action("start_grid_charging", watts=4500)
        self.writes.clear()
        await self.action("stop_grid_charging_keep_hold")
        self.assertEqual(self.mode, "1")
        self.assertEqual(self.writes, [("POST", "setpoint/charge/0")])
        self.assertEqual(self.setpoint, 0)
        await self.action("start_discharge")
        self.assertEqual(self.mode, "11")

        controls = {
            row.unique_id.removeprefix(f"{entry.entry_id}_"): row.entity_id
            for row in er.async_entries_for_config_entry(
                er.async_get(self.hass), entry.entry_id
            )
            if row.domain == "button"
        }
        await self.action("start_grid_charging", watts=4500)
        await self.hass.services.async_call(
            "button",
            "press",
            {"entity_id": controls["stop_grid_charging_keep_hold"]},
            blocking=True,
        )
        self.assertEqual(self.mode, "1")
        self.assertEqual(self.setpoint, 0)
        for action in ("stop_grid_charging", "start_discharge"):
            await self.action("stop_discharge")
            await self.hass.services.async_call(
                "button",
                "press",
                {"entity_id": controls[action]},
                blocking=True,
            )
            self.assertEqual(self.mode, "11")

        await self.action("stop_discharge")
        await self.action("stop_grid_charging")
        self.assertEqual(self.mode, "11")
        await self.action("start_discharge", mode="self_consumption")
        self.assertEqual(self.mode, "2")

    async def test_energy_direction_and_missing_samples(self):
        from custom_components.sonnenbatterie.energy import EnergyTotals, number

        energy = EnergyTotals()
        for value, at in [
            (-1200, 0),
            (600, 15),
            (None, 30),
            (600, 45),
            (600, 90),
            (0, 105),
        ]:
            energy.sample(value, at, max_gap=30)
        self.assertEqual(energy.as_dict(), {"charged_wh": 5, "discharged_wh": 2.5})
        for value in (None, True, "nan", float("inf"), "invalid"):
            self.assertIsNone(number(value))

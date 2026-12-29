"""Asynchronous client for the local sonnen JSON API v2."""

import asyncio
from typing import Any

import aiohttp
from yarl import URL


class SonnenError(Exception):
    """The battery rejected a request or returned unusable data."""


class SonnenAuthError(SonnenError):
    """The read token or write permission was rejected."""


def parse_address(address: str) -> URL:
    """Accept an address with an optional port and HTTP(S) scheme."""
    address = address.strip()
    url = URL(address if "://" in address else f"http://{address}")
    if (
        url.scheme not in {"http", "https"}
        or not url.host
        or url.user
        or url.password
        or url.path != "/"
        or url.query_string
        or url.fragment
    ):
        raise ValueError("Invalid battery address")
    _ = url.port
    return url.origin()


class SonnenClient:
    """Communicate with one battery using Home Assistant's HTTP session."""

    def __init__(self, session: aiohttp.ClientSession, address: str, token: str):
        self.session = session
        self.address = parse_address(address)
        self._headers = {"Auth-Token": token}

    async def _request(
        self,
        method: str,
        endpoint: str,
        *,
        payload: dict | None = None,
        read_json: bool = True,
    ) -> Any:
        url = self.address.with_path(f"/api/v2/{endpoint}")
        try:
            async with self.session.request(
                method,
                url,
                headers=self._headers,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=5),
                allow_redirects=False,
            ) as response:
                if response.status in (401, 403):
                    raise SonnenAuthError(
                        f"{endpoint}: access denied (HTTP {response.status})"
                    )
                if not 200 <= response.status < 300:
                    raise SonnenError(f"{endpoint}: HTTP {response.status}")
                if read_json:
                    return await response.json(content_type=None)
                await response.read()
        except (aiohttp.ClientError, TimeoutError, ValueError, UnicodeError) as err:
            raise SonnenError(
                f"{endpoint}: invalid response or connection failed ({type(err).__name__})"
            ) from err

    async def get(self, endpoint: str) -> dict:
        """Read an object from the API."""
        data = await self._request("GET", endpoint)
        if not isinstance(data, dict):
            raise SonnenError(f"{endpoint}: expected a JSON object")
        return data

    async def latest(self) -> dict:
        """Validate the protected read endpoint and check for battery data."""
        data = await self.get("latestdata")
        if not {"Pac_total_W", "USOC", "RSOC"}.intersection(data):
            raise SonnenError("latestdata: no battery measurements")
        return data

    async def _optional(self, endpoint: str) -> dict:
        try:
            return await self.get(endpoint)
        except SonnenError:
            return {}

    async def _configuration_value(self, field: str) -> object:
        """Read one optional configuration value without retaining the full config."""
        try:
            result = await self._request("GET", f"configurations/{field}")
        except SonnenError:
            return None
        return result.get(field) if isinstance(result, dict) else result

    async def device_information(self) -> dict:
        """Read only the device metadata supported by this firmware."""
        fields = ("DE_Software", "DE_Ticket_Number", "IC_BatteryModules")
        values = await asyncio.gather(
            *(self._configuration_value(field) for field in fields)
        )
        return dict(zip(fields, values, strict=True))

    async def _inverter_rating(self) -> dict:
        field = "IC_InverterMaxPower_w"
        return {field: await self._configuration_value(field)}

    async def snapshot(self) -> dict:
        """Fetch core telemetry and any available diagnostic endpoints."""
        # Validate the authenticated endpoint before requesting optional data.
        latest = await self.latest()
        status, battery, inverter, rating, site_limits = await asyncio.gather(
            self._optional("status"),
            self._optional("battery"),
            self._optional("inverter"),
            self._inverter_rating(),
            self._optional("site/limits"),
        )
        return {
            "telemetry": {**status, **latest},
            "status": status,
            "battery": battery,
            "inverter": inverter,
            "rating": rating,
            "site_limits": site_limits,
        }

    async def set_mode(self, mode: str) -> None:
        """Set the operating mode with the documented configuration endpoint."""
        await self._request(
            "PUT",
            "configurations",
            payload={"EM_OperatingMode": mode},
            read_json=False,
        )

    async def set_power(self, direction: str, watts: int) -> None:
        """Send a single charge or discharge setpoint."""
        await self._request("POST", f"setpoint/{direction}/{watts}", read_json=False)

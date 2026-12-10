"""Shared fixtures for tesla-cli tests."""

from __future__ import annotations

import re
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from tesla_cli.cli.app import app
from tesla_cli.core.backends.fleet import FleetBackend

MOCK_VIN = "5YJ3E1EA1PF000001"

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_runner = CliRunner()


class CliResult:
    """Wrapper around typer Result with ANSI-stripped output."""

    def __init__(self, result):
        self._result = result
        self.output = _ANSI_RE.sub("", result.output)
        self.exit_code = result.exit_code
        self.exception = result.exception


_LOOPBACK = {"localhost", "127.0.0.1", "::1", "testserver", "0.0.0.0", "", None}


@pytest.fixture(autouse=True)
def _no_real_network(request, monkeypatch):
    """Unit tests must not reach the network (CLAUDE.md: "No real API calls").

    Any non-loopback DNS lookup fails like an offline machine would, and the test
    then fails with the host it tried, so a missing mock is found instead of
    silently depending on (and slowing down on) the internet. Tests marked
    ``integration`` are exempt. pytest-httpx and TestClient never resolve
    hosts, so they are unaffected.
    """
    if request.node.get_closest_marker("integration"):
        yield
        return
    import socket

    # With a proxy configured, HTTP clients resolve only the (local) proxy and the
    # real host would slip past the check below.
    for var in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy"):
        monkeypatch.delenv(var, raising=False)
    real = socket.getaddrinfo
    attempted: list[str] = []

    def guarded(host, *args, **kwargs):
        name = host.decode() if isinstance(host, bytes) else host
        if name in _LOOPBACK or str(name).startswith("127."):
            return real(host, *args, **kwargs)
        attempted.append(str(name))
        raise socket.gaierror(socket.EAI_NONAME, f"network disabled in unit tests: {name}")

    monkeypatch.setattr(socket, "getaddrinfo", guarded)
    yield
    if attempted:
        pytest.fail(
            "unit test tried to reach the network: "
            + ", ".join(sorted(set(attempted)))
            + " — mock it, or mark the test @pytest.mark.integration",
            pytrace=False,
        )


def run_cli(*args: str) -> CliResult:
    """Invoke the tesla CLI and return ANSI-stripped result."""
    return CliResult(_runner.invoke(app, list(args)))


MOCK_VEHICLE_DATA = {
    "vin": MOCK_VIN,
    "display_name": "Test Tesla",
    "vehicle_name": "Test Tesla",
    "state": "online",
    "charge_state": {
        "battery_level": 72,
        "battery_range": 220.5,
        "charging_state": "Disconnected",
        "charge_limit_soc": 80,
        "charge_rate": 0.0,
        "charger_voltage": 0,
        "charger_actual_current": 0,
        "charge_amps": 16,
        "charger_power": 0,
        "time_to_full_charge": 0.0,
        "charge_port_door_open": False,
        "charge_port_latch": "Engaged",
        "scheduled_charging_pending": False,
        "scheduled_charging_start_time": "",
    },
    "climate_state": {
        "inside_temp": 22.5,
        "outside_temp": 18.0,
        "driver_temp_setting": 21.0,
        "passenger_temp_setting": 21.0,
        "is_climate_on": False,
        "is_preconditioning": False,
        "fan_status": 0,
        "seat_heater_left": 0,
        "seat_heater_right": 0,
        "seat_heater_rear_left": 0,
        "seat_heater_rear_center": 0,
        "seat_heater_rear_right": 0,
        "steering_wheel_heater": False,
        "is_front_defroster_on": False,
        "is_rear_defroster_on": False,
    },
    "drive_state": {
        "latitude": 4.6097,
        "longitude": -74.0817,
        "heading": 180,
        "speed": None,
        "power": 0,
        "shift_state": None,
    },
    "vehicle_state": {
        "locked": True,
        "sentry_mode": False,
        "valet_mode": False,
        "car_version": "2025.2.6",
        "odometer": 150.5,
    },
    "vehicle_config": {
        "car_type": "modely",
    },
}

MOCK_COMMAND_OK = {"result": True, "reason": ""}


@pytest.fixture
def mock_config():
    """Patch load_config and resolve_vin to return test defaults."""
    with (
        patch("tesla_cli.core.config.load_config") as mock_load,
        patch("tesla_cli.core.config.resolve_vin", return_value=MOCK_VIN),
    ):
        cfg = MagicMock()
        cfg.general.backend = "fleet"
        cfg.general.default_vin = MOCK_VIN
        cfg.fleet.region = "na"
        mock_load.return_value = cfg
        yield cfg


@pytest.fixture
def mock_fleet_backend():
    """Return a mocked FleetBackend with common responses."""
    backend = MagicMock(spec=FleetBackend)
    backend.get_vehicle_data.return_value = MOCK_VEHICLE_DATA
    backend.get_charge_state.return_value = MOCK_VEHICLE_DATA["charge_state"]
    backend.get_climate_state.return_value = MOCK_VEHICLE_DATA["climate_state"]
    backend.get_drive_state.return_value = MOCK_VEHICLE_DATA["drive_state"]
    backend.get_vehicle_state.return_value = MOCK_VEHICLE_DATA["vehicle_state"]
    backend.get_vehicle_config.return_value = MOCK_VEHICLE_DATA["vehicle_config"]
    backend.get_nearby_charging_sites.return_value = {
        "superchargers": [],
        "destination_charging": [],
    }
    backend.get_release_notes.return_value = {"release_notes": []}
    backend.get_recent_alerts.return_value = {"recent_alerts": []}
    backend.get_charge_history.return_value = {
        "screen_title": "Charging History",
        "total_charged": {"title": "Total", "value": "0", "after_adornment": "kWh"},
        "charging_history_graph": {"data_points": []},
        "total_charged_breakdown": {},
    }
    backend.get_invitations.return_value = []
    backend.list_vehicles.return_value = [MOCK_VEHICLE_DATA]
    backend.command.return_value = MOCK_COMMAND_OK
    backend.create_invitation.return_value = {"id": "inv-123", "state": "pending"}
    backend.revoke_invitation.return_value = {"result": True}
    backend.wake_up.return_value = True
    return backend


@pytest.fixture(autouse=True)
def _testclient_host_is_loopback(monkeypatch):
    """Starlette's TestClient sends ``Host: testserver``; treat it as loopback.

    The API's DNS-rebinding guard only admits loopback Host headers when no API
    key is configured. Tests that exercise that guard override the Host header.
    """
    try:
        from tesla_cli.api import auth as _auth
    except ImportError:  # serve extra not installed
        return
    monkeypatch.setattr(_auth, "_LOOPBACK_HOSTS", _auth._LOOPBACK_HOSTS | {"testserver"})


@pytest.fixture(autouse=True)
def _isolated_token_file_store(tmp_path, monkeypatch):
    """Never let the encrypted token fallback touch the real ~/.tesla-cli."""
    from tesla_cli.core.auth import file_store

    store_dir = tmp_path / "token-store"
    monkeypatch.setattr(file_store, "_config_dir", lambda: store_dir)
    monkeypatch.delenv("TESLA_CLI_TOKEN_STORE", raising=False)
    monkeypatch.delenv("TESLA_CLI_MASTER_KEY_FILE", raising=False)


@pytest.fixture(autouse=True)
def _isolated_audit_log(tmp_path, monkeypatch):
    """The API audit log covers every mutating call; keep test writes out of ~/.tesla-cli."""
    try:
        from tesla_cli.api import audit as _audit
    except ImportError:  # serve extra not installed
        return
    monkeypatch.setattr(_audit, "AUDIT_FILE", tmp_path / "audit.jsonl")

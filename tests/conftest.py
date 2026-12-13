"""Fixtures: a fake Supervisor and a fake bridge API, so the flow runs without either."""
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.franklinwh_direct_connect import DOMAIN

CFG_ON = {"host": "abc-franklinwh-local-bridge", "port": 8101, "https_port": 8102,
          "security": True, "token": "t0k", "fingerprint_sha256": "AB:" + ":".join(["00"] * 31),
          "version": "0.5.88"}
SLUG = "abc12345_franklinwh_local_bridge"
REPO = "https://github.com/david2069/franklinwh-direct-connect-bridge"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


class FakeSupervisor:
    """The calls the flow makes, with what Home Assistant's own client returns."""

    def __init__(self):
        self.installed: list[str] = ["core_mosquitto"]
        self.repos: list[str] = []
        self.store_apps = [SLUG]
        self.announced: dict | None = CFG_ON
        self.install_error: Exception | None = None
        self.addons = MagicMock()
        self.addons.list = AsyncMock(side_effect=lambda: [NS(slug=s) for s in self.installed])
        self.addons.addon_info = AsyncMock(side_effect=self._info)
        self.addons.start_addon = AsyncMock()
        self.store = MagicMock()
        self.store.repositories_list = AsyncMock(
            side_effect=lambda: [NS(source=r) for r in self.repos])
        self.store.add_repository = AsyncMock(side_effect=lambda r: self.repos.append(r.repository))
        self.store.addons_list = AsyncMock(
            side_effect=lambda: [NS(slug=s) for s in self.store_apps] if self.repos else [])
        self.store.install_addon = AsyncMock(side_effect=self._install)
        self.discovery = MagicMock()
        self.discovery.list = AsyncMock(side_effect=lambda: [
            NS(service=DOMAIN, config=self.announced)] if self.announced and SLUG in self.installed
            else [])

    async def _info(self, slug):
        if slug not in self.installed:
            raise RuntimeError(f"Addon {slug} does not exist")
        return NS(slug=slug)

    async def _install(self, slug):
        if self.install_error:
            raise self.install_error
        self.installed.append(slug)


@pytest.fixture
def supervisor():
    sv = FakeSupervisor()
    with patch("custom_components.franklinwh_direct_connect.config_flow.get_supervisor_client",
               return_value=sv), \
         patch("custom_components.franklinwh_direct_connect.config_flow.is_hassio",
               return_value=True), \
         patch("custom_components.franklinwh_direct_connect.config_flow.asyncio.sleep",
               new=AsyncMock()):
        yield sv


class FakeBridge:
    """The bridge's REST API: /api/gateways, its scan, and adding a gateway."""

    def __init__(self):
        self.gateways: list[dict] = []
        self.candidates = [
            {"host": "192.0.2.10", "port": 9000, "serial": "SN-TEST-0001", "confirmed": True},
            {"host": "192.0.2.11", "port": 9000, "serial": "SN-TEST-0002", "confirmed": True},
            {"host": "192.0.2.12", "port": 9000, "serial": "", "confirmed": False}]
        self.posted: list[dict] = []
        self.down = False
        self.scan_error = False

    async def call(self, method, path, body=None, timeout=60):
        if self.down:
            raise ConnectionError("refused")
        if (method, path) == ("GET", "/api/gateways"):
            return self.gateways
        if (method, path) == ("POST", "/api/gateways/scan"):
            if self.scan_error:
                raise RuntimeError("HTTP 400")
            assert body == {}     # the bridge's default: port 9000 on its own subnet
            return {"subnet": "192.0.2.0/24", "candidates": self.candidates}
        if (method, path) == ("POST", "/api/gateways"):
            self.posted.append(body)
            return {"id": len(self.posted)}
        raise AssertionError(f"unexpected {method} {path}")


@pytest.fixture
def bridge():
    b = FakeBridge()
    with patch("custom_components.franklinwh_direct_connect.config_flow.BridgeAPI.call",
               new=lambda self, *a, **k: b.call(*a, **k)):
        yield b

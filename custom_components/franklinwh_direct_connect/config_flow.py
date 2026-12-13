"""Set up FranklinWH Direct Connect: find or install the bridge app, then add aGates through it.

Supervisor calls are Home Assistant's own client (``hassio.get_supervisor_client``), the
calls core uses for its own apps. The bridge's API is called over HTTPS with the token the
app announces through Supervisor discovery, pinned to the certificate fingerprint it
announces with it.
"""
from __future__ import annotations

import asyncio
import binascii
import logging
from typing import Any

import aiohttp
import voluptuous as vol
import homeassistant.helpers.config_validation as cv
from aiohasupervisor.models import StoreAddRepository
from homeassistant.components.hassio import get_supervisor_client
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.hassio import is_hassio
from homeassistant.helpers.service_info.hassio import HassioServiceInfo
from homeassistant.helpers.system_info import async_get_system_info

from . import DOMAIN

_LOGGER = logging.getLogger(__name__)
REPO = "https://github.com/david2069/franklinwh-direct-connect-bridge"
APP = "franklinwh_local_bridge"          # the app's slug in its config.yaml


class BridgeAPI:
    """The bridge's REST API, with the announced token and pinned certificate."""

    def __init__(self, hass, cfg: dict) -> None:
        self._session = async_get_clientsession(hass, verify_ssl=False)
        self._cfg = cfg
        if cfg.get("security"):
            self._base = f"https://{cfg['host']}:{cfg['https_port']}"
            fp = binascii.unhexlify((cfg.get("fingerprint_sha256") or "").replace(":", ""))
            self._ssl = aiohttp.Fingerprint(fp)
            self._headers = {"Authorization": f"Bearer {cfg['token']}"}
        else:
            self._base = f"http://{cfg['host']}:{cfg['port']}"
            self._ssl, self._headers = None, {}

    async def call(self, method: str, path: str, body: dict | None = None, timeout: float = 60):
        async with self._session.request(method, self._base + path, json=body, ssl=self._ssl,
                                         headers=self._headers,
                                         timeout=aiohttp.ClientTimeout(total=timeout)) as r:
            data = await r.json(content_type=None)
            if r.status >= 400:
                raise RuntimeError(f"HTTP {r.status}: {data}")
            return data


class CompanionFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._mq_task: asyncio.Task | None = None
        self._slug: str | None = None
        self._cfg: dict | None = None
        self._found: list[dict] = []
        self._error = ""

    # ── the app ────────────────────────────────────────────────────────────────
    async def _installed_slug(self) -> str | None:
        # The published app first; a local copy (``local_franklinwh_local_bridge``, a test
        # build) counts too.
        mine = [a.slug for a in await get_supervisor_client(self.hass).addons.list()
                if a.slug.endswith("_" + APP)]
        return next((s for s in mine if not s.startswith("local_")), mine[0] if mine else None)

    async def _announced(self, wait_s: int = 60) -> dict | None:
        """The app's discovery config, waiting for it after a start."""
        for _ in range(wait_s // 2):
            for m in await get_supervisor_client(self.hass).discovery.list():
                if m.service == DOMAIN:
                    return dict(m.config)
            await asyncio.sleep(2)
        return None

    async def async_step_hassio(self, discovery_info: HassioServiceInfo) -> ConfigFlowResult:
        """The app announced itself (at its start, or replayed at Home Assistant's start)."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured(updates={"bridge": dict(discovery_info.config)})
        self._cfg = dict(discovery_info.config)
        try:     # finding 1: a card for an app that has since been uninstalled
            await get_supervisor_client(self.hass).addons.addon_info(discovery_info.slug)
        except Exception:  # noqa: BLE001
            return self.async_abort(reason="app_gone")
        self._slug = discovery_info.slug
        return await self.async_step_hassio_confirm()

    async def async_step_hassio_confirm(self, user_input=None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="hassio_confirm")
        try:     # the card may have waited while the app was uninstalled: check again now
            await get_supervisor_client(self.hass).addons.addon_info(self._slug)
        except Exception:  # noqa: BLE001
            return self.async_abort(reason="app_gone")
        return await self.async_step_mqtt()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN, raise_on_progress=False)
        self._abort_if_unique_id_configured()
        kind = (await async_get_system_info(self.hass)).get("installation_type")
        _LOGGER.info("Installation type: %s; Supervisor: %s", kind, is_hassio(self.hass))
        if not is_hassio(self.hass):
            return self.async_abort(reason="not_hassio")
        self._slug = await self._installed_slug()
        if self._slug:
            self._cfg = await self._announced(10)
            if self._cfg:
                return await self.async_step_mqtt()
            return self.async_abort(reason="no_announcement")
        return self.async_show_menu(step_id="user", menu_options=["install"])

    async def _install(self) -> None:
        sv = get_supervisor_client(self.hass)
        if not any(r.source == REPO for r in await sv.store.repositories_list()):
            _LOGGER.info("Adding the app repository %s", REPO)
            await sv.store.add_repository(StoreAddRepository(repository=REPO))
        store = [a for a in await sv.store.addons_list() if a.slug.endswith("_" + APP)
                 and not a.slug.startswith("local_")]
        if not store:
            raise RuntimeError("the repository has no FranklinWH Direct Connect Bridge app")
        slug = store[0].slug
        _LOGGER.info("Installing %s", slug)
        await sv.store.install_addon(slug)
        _LOGGER.info("Starting %s", slug)
        await sv.addons.start_addon(slug)
        self._slug = slug
        self._cfg = await self._announced(90)
        if not self._cfg:
            raise RuntimeError("the app started but didn't announce itself")

    async def async_step_install(self, user_input=None) -> ConfigFlowResult:
        if self._task is None:
            self._task = self.hass.async_create_task(self._install())
        if not self._task.done():
            return self.async_show_progress(step_id="install", progress_action="install",
                                            progress_task=self._task)
        try:
            self._task.result()
        except Exception as e:  # noqa: BLE001 — shown in the dialog
            _LOGGER.warning("Install failed: %s: %s", type(e).__name__, e)
            self._error = f"{type(e).__name__}: {e}"
            return self.async_show_progress_done(next_step_id="failed")
        return self.async_show_progress_done(next_step_id="mqtt")

    async def async_step_failed(self, user_input=None) -> ConfigFlowResult:
        return self.async_abort(reason="install_failed",
                                description_placeholders={"error": self._error})

    # ── MQTT (optional; owner 2026-12-12) ──────────────────────────────────────
    async def async_step_mqtt(self, user_input=None) -> ConfigFlowResult:
        apps = {a.slug: a for a in await get_supervisor_client(self.hass).addons.list()}
        if "core_mosquitto" in apps:
            _LOGGER.info("MQTT: the Mosquitto broker app is installed; the bridge uses it")
            return await self.async_step_gateway()
        return self.async_show_menu(step_id="mqtt", menu_options=["mqtt_install", "gateway"])

    async def _install_mosquitto(self) -> None:
        sv = get_supervisor_client(self.hass)
        _LOGGER.info("Installing core_mosquitto")
        await sv.store.install_addon("core_mosquitto")
        await sv.addons.start_addon("core_mosquitto")

    async def async_step_mqtt_install(self, user_input=None) -> ConfigFlowResult:
        if self._mq_task is None:
            self._mq_task = self.hass.async_create_task(self._install_mosquitto())
        if not self._mq_task.done():
            return self.async_show_progress(step_id="mqtt_install", progress_action="mqtt",
                                            progress_task=self._mq_task)
        try:
            self._mq_task.result()
        except Exception as e:  # noqa: BLE001
            self._error = f"{type(e).__name__}: {e}"
            return self.async_show_progress_done(next_step_id="failed")
        return self.async_show_progress_done(next_step_id="gateway")

    # ── the aGate ──────────────────────────────────────────────────────────────
    async def async_step_gateway(self, user_input=None) -> ConfigFlowResult:
        """Every aGate the bridge's scan finds and hasn't added: tick any number to add."""
        api = BridgeAPI(self.hass, self._cfg)
        if not user_input or "then" not in user_input:   # not an answer to this form (HA passes
            # a menu choice on when the progress step before finished at once)
            try:
                gws = await api.call("GET", "/api/gateways")
            except Exception as e:  # noqa: BLE001 — a clear message, never a 500
                _LOGGER.warning("The bridge didn't answer: %s: %s", type(e).__name__, e)
                return self.async_abort(reason="bridge_unreachable")
            real = [g for g in gws if not g.get("is_mock")]
            try:     # each aGate answers on its own address, port 9000 (the scan's default)
                scan = await api.call("POST", "/api/gateways/scan", {}, timeout=120)
            except Exception as e:  # noqa: BLE001
                _LOGGER.warning("The bridge's scan failed: %s: %s", type(e).__name__, e)
                scan = {}
            cands = [c for c in scan.get("candidates", []) if c.get("confirmed")]
            self._found = [c for c in cands if not c.get("already_added")]
            _LOGGER.info("Scan of %s: %d confirmed, %d already in the bridge, %d already set up",
                         scan.get("subnet"), len(cands), len(cands) - len(self._found), len(real))
            agates = {str(i): f"aGate …{(c.get('serial') or '')[-4:]} at {c['host']}:{c['port']}"
                      for i, c in enumerate(self._found)}
            return self.async_show_form(
                step_id="gateway",
                data_schema=vol.Schema({
                    vol.Optional("agates", default=list(agates)): cv.multi_select(agates),
                    vol.Required("then", default="add" if agates else "later"): vol.In(
                        {"add": "Add the ticked aGates", "address": "Enter an address",
                         "demo": "Demo mode (no aGate)", "later": "Later, in the bridge"})}),
                description_placeholders={"found": str(len(self._found)),
                                          "already": str(len(cands) - len(self._found)),
                                          "subnet": scan.get("subnet", "")})
        then = user_input["then"]
        if then == "add":
            added = []
            for i in user_input.get("agates", []):
                c = self._found[int(i)]
                # found_by (bridge #1189): how it was found, for the bridge's log and
                # Support info. Older bridges ignore it.
                await api.call("POST", "/api/gateways", {"label": f"aGate {(c.get('serial') or '')[-4:]}",
                                                         "host": c["host"], "port": c["port"],
                                                         "found_by": "scan"})
                added.append(f"{c['host']}:{c['port']}")
            return self._finish(f"added {len(added)} aGate(s): {', '.join(added)}")
        if then == "address":
            return await self.async_step_address()
        if then == "demo":
            await api.call("POST", "/api/gateways", {"label": "Demo aGate", "is_mock": True})
            return self._finish("demo mode: a mock aGate, with no Home Assistant entities")
        return self._finish("no aGate yet: add one in the bridge")

    async def async_step_address(self, user_input=None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="address", data_schema=vol.Schema(
                {vol.Required("host"): str, vol.Required("port", default=9000): int}))
        api = BridgeAPI(self.hass, self._cfg)
        await api.call("POST", "/api/gateways", {"label": "aGate", "host": user_input["host"],
                                                 "port": user_input["port"],
                                                 "found_by": "address"})
        return self._finish(f"added the aGate at {user_input['host']}:{user_input['port']}")

    def _finish(self, what: str) -> ConfigFlowResult:
        _LOGGER.info("Set up: %s", what)
        return self.async_create_entry(title="FranklinWH Direct Connect Bridge",
                                       data={"app": self._slug, "bridge": self._cfg,
                                             "result": what})

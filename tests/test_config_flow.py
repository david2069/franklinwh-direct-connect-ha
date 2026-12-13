"""The setup flow: install the app, MQTT, then the aGates (design: the bridge repo's
docs/developers/marketplace-companion.md, measured on a HAOS test VM 2026-12-12)."""
from unittest.mock import patch

import aiohttp
import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.hassio import HassioServiceInfo
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.franklinwh_direct_connect import DOMAIN
from custom_components.franklinwh_direct_connect.config_flow import BridgeAPI

from .conftest import CFG_ON, REPO, SLUG


async def _start(hass):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER})


async def _step(hass, r, data=None):
    return await hass.config_entries.flow.async_configure(r["flow_id"], data)


async def _through_progress(hass, r):
    """A progress step: let its task finish, then take the next step."""
    while r["type"] == FlowResultType.SHOW_PROGRESS:
        await hass.async_block_till_done()
        r = await _step(hass, r)
    return r


# ── where it can run ─────────────────────────────────────────────────────────────

async def test_without_a_supervisor_it_says_where_to_go(hass, supervisor):
    with patch("custom_components.franklinwh_direct_connect.config_flow.is_hassio",
               return_value=False):
        r = await _start(hass)
    assert r["type"] == FlowResultType.ABORT and r["reason"] == "not_hassio"
    supervisor.store.install_addon.assert_not_called()


async def test_only_one_entry(hass, supervisor):
    MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN).add_to_hass(hass)
    r = await _start(hass)
    assert r["type"] == FlowResultType.ABORT and r["reason"] == "already_configured"


# ── installing the app ───────────────────────────────────────────────────────────

async def test_it_offers_to_install_and_does_nothing_until_asked(hass, supervisor, bridge):
    r = await _start(hass)
    assert r["type"] == FlowResultType.MENU and r["menu_options"] == ["install"]
    supervisor.store.add_repository.assert_not_called()
    supervisor.store.install_addon.assert_not_called()


async def test_install_adds_the_repository_installs_and_starts_the_app(hass, supervisor, bridge):
    r = await _step(hass, await _start(hass), {"next_step_id": "install"})
    r = await _through_progress(hass, r)
    assert supervisor.repos == [REPO]
    supervisor.store.install_addon.assert_awaited_once_with(SLUG)
    supervisor.addons.start_addon.assert_awaited_once_with(SLUG)
    assert r["type"] == FlowResultType.FORM and r["step_id"] == "gateway"   # Mosquitto present


async def test_a_repository_already_added_is_not_added_again(hass, supervisor, bridge):
    supervisor.repos.append(REPO)
    r = await _step(hass, await _start(hass), {"next_step_id": "install"})
    await _through_progress(hass, r)
    supervisor.store.add_repository.assert_not_called()
    supervisor.store.install_addon.assert_awaited_once_with(SLUG)


async def test_a_failed_install_is_shown_with_its_reason(hass, supervisor, bridge):
    supervisor.install_error = RuntimeError("not enough disk space")
    r = await _step(hass, await _start(hass), {"next_step_id": "install"})
    r = await _through_progress(hass, r)
    assert r["type"] == FlowResultType.ABORT and r["reason"] == "install_failed"
    assert "not enough disk space" in r["description_placeholders"]["error"]
    supervisor.addons.start_addon.assert_not_called()


async def test_an_app_that_never_announces_is_a_failure_not_a_hang(hass, supervisor, bridge):
    supervisor.announced = None
    r = await _step(hass, await _start(hass), {"next_step_id": "install"})
    r = await _through_progress(hass, r)
    assert r["reason"] == "install_failed" and "announce" in r["description_placeholders"]["error"]


async def test_an_installed_app_skips_the_install(hass, supervisor, bridge):
    supervisor.installed.append(SLUG)
    r = await _start(hass)
    assert r["step_id"] == "gateway"
    supervisor.store.install_addon.assert_not_called()


async def test_an_installed_app_that_hasnt_announced(hass, supervisor, bridge):
    supervisor.installed.append(SLUG)
    supervisor.announced = None
    r = await _start(hass)
    assert r["type"] == FlowResultType.ABORT and r["reason"] == "no_announcement"


async def test_the_published_app_is_preferred_over_a_local_build(hass, supervisor, bridge):
    supervisor.installed += ["local_franklinwh_local_bridge", SLUG]
    r = await _start(hass)
    r = await _step(hass, r, {"agates": [], "then": "later"})
    assert r["data"]["app"] == SLUG


# ── MQTT is optional ─────────────────────────────────────────────────────────────

async def test_without_a_broker_it_offers_mosquitto_or_skip(hass, supervisor, bridge):
    supervisor.installed = [SLUG]
    r = await _start(hass)
    assert r["type"] == FlowResultType.MENU and r["menu_options"] == ["mqtt_install", "gateway"]
    r = await _step(hass, r, {"next_step_id": "gateway"})                 # skip
    assert r["step_id"] == "gateway"
    assert "core_mosquitto" not in supervisor.installed


async def test_install_mosquitto(hass, supervisor, bridge):
    supervisor.installed = [SLUG]
    r = await _step(hass, await _start(hass), {"next_step_id": "mqtt_install"})
    r = await _through_progress(hass, r)
    assert "core_mosquitto" in supervisor.installed
    supervisor.addons.start_addon.assert_awaited_with("core_mosquitto")
    assert r["step_id"] == "gateway"


async def test_install_the_app_and_then_mosquitto(hass, supervisor, bridge):
    """Two installs in one flow: the second must not reuse the first one's finished task."""
    supervisor.installed = []
    r = await _step(hass, await _start(hass), {"next_step_id": "install"})
    r = await _through_progress(hass, r)
    assert r["step_id"] == "mqtt"
    r = await _through_progress(hass, await _step(hass, r, {"next_step_id": "mqtt_install"}))
    supervisor.store.install_addon.assert_awaited_with("core_mosquitto")
    assert r["step_id"] == "gateway"


# ── the aGates ───────────────────────────────────────────────────────────────────

@pytest.fixture
async def gateway_form(hass, supervisor, bridge):
    supervisor.installed.append(SLUG)
    r = await _start(hass)
    assert r["step_id"] == "gateway"
    return r


async def test_only_confirmed_aGates_not_yet_added_are_listed(hass, gateway_form, bridge):
    r = gateway_form
    assert r["description_placeholders"] == {"found": "2", "already": "0",
                                             "subnet": "192.0.2.0/24"}


async def test_add_the_ticked_aGates(hass, gateway_form, bridge):
    r = await _step(hass, gateway_form, {"agates": ["0", "1"], "then": "add"})
    assert r["type"] == FlowResultType.CREATE_ENTRY
    assert [(g["host"], g["port"]) for g in bridge.posted] == [("192.0.2.10", 9000),
                                                               ("192.0.2.11", 9000)]
    assert r["data"]["bridge"] == CFG_ON and r["data"]["app"] == SLUG
    assert {g["found_by"] for g in bridge.posted} == {"scan"}           # bridge #1189


async def test_add_only_the_one_ticked(hass, gateway_form, bridge):
    await _step(hass, gateway_form, {"agates": ["1"], "then": "add"})
    assert [g["host"] for g in bridge.posted] == ["192.0.2.11"]


async def test_an_aGate_already_in_the_bridge_is_not_offered(hass, supervisor, bridge):
    supervisor.installed.append(SLUG)
    bridge.candidates[0]["already_added"] = True
    r = await _start(hass)
    assert r["description_placeholders"]["found"] == "1"
    assert r["description_placeholders"]["already"] == "1"


async def test_demo_mode_adds_a_mock_aGate(hass, gateway_form, bridge):
    r = await _step(hass, gateway_form, {"agates": [], "then": "demo"})
    assert r["type"] == FlowResultType.CREATE_ENTRY
    assert bridge.posted == [{"label": "Demo aGate", "is_mock": True}]


async def test_enter_an_address(hass, gateway_form, bridge):
    r = await _step(hass, gateway_form, {"agates": [], "then": "address"})
    assert r["step_id"] == "address"
    r = await _step(hass, r, {"host": "192.0.2.50", "port": 9000})
    assert r["type"] == FlowResultType.CREATE_ENTRY
    assert bridge.posted[-1]["host"] == "192.0.2.50"
    assert bridge.posted[-1]["found_by"] == "address"                   # bridge #1189


async def test_later_adds_nothing(hass, gateway_form, bridge):
    r = await _step(hass, gateway_form, {"agates": ["0"], "then": "later"})
    assert r["type"] == FlowResultType.CREATE_ENTRY and bridge.posted == []


async def test_a_failed_scan_still_offers_address_demo_and_later(hass, supervisor, bridge):
    supervisor.installed.append(SLUG)
    bridge.scan_error = True
    r = await _start(hass)
    assert r["type"] == FlowResultType.FORM and r["description_placeholders"]["found"] == "0"


async def test_a_bridge_that_doesnt_answer_is_a_clear_message(hass, supervisor, bridge):
    supervisor.installed.append(SLUG)
    bridge.down = True
    r = await _start(hass)
    assert r["type"] == FlowResultType.ABORT and r["reason"] == "bridge_unreachable"


# ── Discovered (the app's announcement) ──────────────────────────────────────────

def _announcement():
    return HassioServiceInfo(config=CFG_ON, name="FranklinWH Direct Connect Bridge",
                             slug=SLUG, uuid="u1")


async def test_the_announcement_asks_before_doing_anything(hass, supervisor, bridge):
    supervisor.installed.append(SLUG)
    r = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_HASSIO}, data=_announcement())
    assert r["type"] == FlowResultType.FORM and r["step_id"] == "hassio_confirm"
    assert bridge.posted == []
    r = await _step(hass, r, {})
    assert r["step_id"] == "gateway"


async def test_an_announcement_from_an_app_since_removed(hass, supervisor, bridge):
    r = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_HASSIO}, data=_announcement())
    assert r["type"] == FlowResultType.ABORT and r["reason"] == "app_gone"


async def test_the_app_removed_while_the_card_waited(hass, supervisor, bridge):
    supervisor.installed.append(SLUG)
    r = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_HASSIO}, data=_announcement())
    supervisor.installed.remove(SLUG)
    r = await _step(hass, r, {})
    assert r["type"] == FlowResultType.ABORT and r["reason"] == "app_gone"


async def test_a_new_announcement_updates_the_entry(hass, supervisor, bridge):
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, data={"bridge": {"token": "old"}})
    entry.add_to_hass(hass)
    r = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_HASSIO}, data=_announcement())
    assert r["reason"] == "already_configured"
    assert entry.data["bridge"]["token"] == "t0k"           # each app start makes a new token


async def test_set_up_by_hand_while_a_card_waits(hass, supervisor, bridge):
    """Finding 2 of the design: a waiting Discovered card must not block setting up by hand."""
    supervisor.installed.append(SLUG)
    await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_HASSIO}, data=_announcement())
    r = await _start(hass)
    assert r["type"] == FlowResultType.FORM and r["step_id"] == "gateway"


# ── calling the bridge ──────────────────────────────────────────────────────────

async def test_with_security_on_it_uses_https_the_token_and_the_pinned_certificate(hass):
    api = BridgeAPI(hass, CFG_ON)
    assert api._base == "https://abc-franklinwh-local-bridge:8102"
    assert api._headers == {"Authorization": "Bearer t0k"}
    assert isinstance(api._ssl, aiohttp.Fingerprint)


async def test_with_security_off_it_uses_plain_http(hass):
    api = BridgeAPI(hass, {"host": "h", "port": 8101, "security": False})
    assert api._base == "http://h:8101" and api._headers == {} and api._ssl is None

"""Download diagnostics (bridge #1189): the entry with the token, fingerprint and every
address redacted, plus the bridge's own redacted Support info."""
from unittest.mock import patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.franklinwh_direct_connect import DOMAIN
from custom_components.franklinwh_direct_connect.diagnostics import (
    async_get_config_entry_diagnostics)

FP = ":".join(["AB"] * 32)
ENTRY = {"app": "abc_franklinwh_local_bridge", "result": "added 1 aGate(s): 192.0.2.10:9000",
         "bridge": {"host": "abc-franklinwh-local-bridge", "port": 8101, "https_port": 8102,
                    "security": True, "token": "secret-token", "fingerprint_sha256": FP}}
INFO = {"gateways": [{"index": 1, "model": "aGate X", "identity": {"found_by": "scan"}}]}


async def _diag(hass, answer):
    e = MockConfigEntry(domain=DOMAIN, data=ENTRY)
    e.add_to_hass(hass)

    async def call(self, method, path, body=None, timeout=60):
        assert (method, path) == ("GET", "/api/support-info")
        if isinstance(answer, Exception):
            raise answer
        return answer
    with patch("custom_components.franklinwh_direct_connect.diagnostics.BridgeAPI.call", new=call):
        return await async_get_config_entry_diagnostics(hass, e)


async def test_secrets_and_addresses_are_redacted(hass):
    d = await _diag(hass, INFO)
    text = repr(d)
    for secret in ("secret-token", FP, "192.0.2.10", "abc-franklinwh-local-bridge"):
        assert secret not in text
    assert d["entry"]["app"] == "abc_franklinwh_local_bridge"
    assert d["bridge_support_info"] == INFO


async def test_a_bridge_that_doesnt_answer_still_downloads(hass):
    d = await _diag(hass, ConnectionError("refused"))
    assert d["bridge_support_info"] == "not read: ConnectionError"

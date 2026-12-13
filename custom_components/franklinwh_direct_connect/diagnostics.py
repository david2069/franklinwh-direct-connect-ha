"""Home Assistant's Download diagnostics for the companion (bridge #1189).

The config entry, with the bridge's token, certificate fingerprint and every address
redacted, and the bridge's own Support info: already redacted by the bridge (models,
firmware, how each aGate was found; no serials, hosts or credentials). A bridge that
doesn't answer is reported as such, never as an error.
"""
from __future__ import annotations

import re
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .config_flow import BridgeAPI

TO_REDACT = {"token", "fingerprint_sha256", "host", "password", "serial", "ip", "mac"}
#: IPv4 addresses in free text (the setup result names the aGates it added).
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


def _scrub(text: str) -> str:
    return _IPV4.sub("**REDACTED**", text)


async def async_get_config_entry_diagnostics(hass: HomeAssistant,
                                             entry: ConfigEntry) -> dict[str, Any]:
    data = dict(entry.data)
    if isinstance(data.get("result"), str):
        data["result"] = _scrub(data["result"])
    out: dict[str, Any] = {"entry": async_redact_data(data, TO_REDACT)}
    try:
        info = await BridgeAPI(hass, dict(entry.data.get("bridge") or {})).call(
            "GET", "/api/support-info", timeout=30)
        out["bridge_support_info"] = async_redact_data(info, TO_REDACT)
    except Exception as e:  # noqa: BLE001 — diagnostics must still download
        out["bridge_support_info"] = f"not read: {type(e).__name__}"
    return out

# FranklinWH Direct Connect

Sets up the [FranklinWH Direct Connect Bridge](https://github.com/david2069/franklinwh-direct-connect-bridge)
in Home Assistant, from the Marketplace.

The bridge talks to your FranklinWH aGate on your own network and publishes it to Home
Assistant over MQTT. This integration is its installer:

1. **Installs the bridge app** for you, after one confirmation: it adds the bridge's app
   repository, installs the app and starts it.
2. **MQTT is optional.** Your aGate's entities in Home Assistant need an MQTT broker. If none
   is installed, you can install the Mosquitto broker app too, or skip it and use the bridge
   on its own.
3. **Finds your aGates.** The bridge scans your network and lists every aGate it finds. Tick
   any number to add them, enter an address, try Demo mode with no aGate, or add one later
   in the bridge.

If the bridge app is already running, Home Assistant shows it under **Discovered** and the
same steps start from there.

## Install

1. **Settings → Marketplace**, find **FranklinWH Direct Connect** and install it. Until the
   Marketplace lists it, use **Add from link** with
   `https://github.com/david2069/franklinwh-direct-connect-ha` (the Marketplace asks you to
   connect GitHub first).
2. Restart Home Assistant.
3. **Settings → Devices & services → Add integration → FranklinWH Direct Connect**, and follow
   the steps.

Step by step, with pictures:
[Installing → From the Home Assistant Marketplace](https://david2069.github.io/franklinwh-direct-connect-bridge/guide/installing/#from-the-home-assistant-marketplace).

## Requirements

- **Home Assistant OS or Supervised.** The bridge runs as a Home Assistant app, and only these
  installations have apps. On Home Assistant Container or Core, run the bridge yourself:
  see [Installing](https://david2069.github.io/franklinwh-direct-connect-bridge/guide/installing/)
  (Docker or Python), then add it to Home Assistant over MQTT.
- Home Assistant 2026.11 or later. Tested on 2026.12.0 (Home Assistant OS, aarch64).
- Bridge app 0.5.88 or later: earlier versions don't announce themselves.

## Issues

Problems with setup: [this repository's issues](https://github.com/david2069/franklinwh-direct-connect-ha/issues).
Problems with the bridge itself: [the bridge's issues](https://github.com/david2069/franklinwh-direct-connect-bridge/issues).

## License

MIT: see [LICENSE](LICENSE). Use of this software is also subject to the [Additional terms](ADDITIONAL-TERMS.md): it is unofficial and not affiliated with FranklinWH, keep your system compliant with the settings made through the FranklinWH app and FleetView, and use it at your own risk.

## Reporting a problem

On the integration's page, **⋮ → Download diagnostics** gives a file to attach to an issue: the setup result with the bridge's token, certificate and every address removed, and the bridge's own Support info (models, firmware, how each aGate was found; never serials).

# Sony HiFi

Home Assistant custom integration for a Sony CMT-GP7 retrofitted with a Raspberry Pi, Shairport Sync (AirPlay 2), and an MQTT-connected controller.

**Version 0.2.0 — early test version.** Unified AirPlay 2 and optional Bluetooth media player. It does not replace the original Sony amplifier or its controls.

## Voraussetzungen / Prerequisites

- Home Assistant with a working MQTT integration.
- Raspberry Pi with Shairport Sync compiled with AirPlay 2, metadata and MQTT support.
- Shairport Sync MQTT settings: `topic = "sony-hifi/airplay";`, `publish_parsed = "yes";`, `publish_cover = "yes";`, `enable_remote = "yes";`. Enable metadata and cover art as well.
- The existing Pi controller publishes retained `online` / `offline` to `sony-hifi/availability`. The integration uses that **controller** availability; it does not independently verify the amplifier or Shairport service.
- Routes/ACLs must permit Home Assistant to subscribe to the namespace and publish to its `/airplay/remote` and (if used) `/bluetooth/media/set` topics. Keep MQTT private; protect credentials and use a separate user/appropriate ACLs.

## Installation (Deutsch)

1. Einstellungen → Marketplace → Aus Link hinzufügen (in älteren HA-Versionen: HACS → Benutzerdefinierte Repositories).
2. `https://github.com/rr-cube/sony-hifi` als Integration hinzufügen und installieren. Wähle die aktuelle stabile GitHub-Version (Release) aus.
3. Home Assistant neu starten, falls dazu aufgefordert.
4. Einstellungen → Geräte & Dienste → Integration hinzufügen → **Sony HiFi**.
5. MQTT-Basistopic `sony-hifi` bestätigen (ohne `/airplay`). Keine zusätzlichen MQTT-Zugangsdaten erforderlich.
6. AirPlay-Verbindung am iPhone neu starten. Die Media-Player-Entität sollte beim Gerät Sony CMT-GP7 erscheinen (die konkrete Entity-ID kann variieren).

Die bisherigen MQTT-Discovery-Entitäten bleiben erhalten. Bei Verwendung des Standardtopics wird die Media-Player-Entität nach Möglichkeit dem vorhandenen Gerät mit MQTT-Identifier `sony_cmt_gp7` zugeordnet. Bluetooth-Kopplung bleibt wie bisher über den vorhandenen MQTT-Schalter steuerbar.

## Installation (English)

Add the GitHub URL to Marketplace (or custom repositories in older HACS), install the latest stable release as an integration, restart if prompted, then add **Sony HiFi** in Settings → Devices & services. Keep the default base topic `sony-hifi` unless your Pi uses another namespace. Reconnect AirPlay to populate the player. No extra MQTT account is needed.

## Optional Bluetooth bridge (Raspberry Pi)

Install on the Pi that already receives Bluetooth audio via BlueALSA. The existing
`sony-bt` pairing helper, Bluetooth agent, audio service and Shairport Sync are unchanged.
The bridge requires Python 3, `python3-dbus`, `python3-paho-mqtt` (Paho 2.x), BlueZ and
BlueALSA v4.3.1. It reads the existing `/etc/sony-hifi-mqtt.conf` configuration, including
`[MQTT]` host, port, username, password and base_topic; keep this file root-readable only.
No MQTT credentials are stored in the repository.

From the checked-out release source on your Pi (or the extracted source archive):

```bash
sudo apt install python3-dbus python3-paho-mqtt
sudo install -d /opt/sony-hifi
sudo install -o root -g root -m 644 pi/bluetooth_bridge.py /opt/sony-hifi/bluetooth-bridge.py
sudo install -o root -g root -m 644 pi/sony-hifi-bt-bridge.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now sony-hifi-bt-bridge
sudo systemctl restart sony-hifi-bt-bridge
sudo systemctl status sony-hifi-bt-bridge --no-pager
```

The service publishes retained JSON to `sony-hifi/bluetooth/media/state` and online/offline
to `sony-hifi/bluetooth/media/availability`. It accepts non-retained, session-scoped commands
on `sony-hifi/bluetooth/media/set`. Allow those topics in MQTT ACLs. Use an authenticated,
private broker; do not make it publicly accessible. Listen to the state and availability
topics from Home Assistant's MQTT integration to diagnose the bridge. To disable only the
bridge, use `sudo systemctl disable --now sony-hifi-bt-bridge`.

## Features and limitations

- Native media player, AirPlay session/playback status, title, artist, album and track ID.
- Cover artwork delivered locally through Home Assistant's media-player image proxy (bounded to 5 MiB, recognized raster formats only).
- Play, pause, stop, next/previous track, relative volume up/down via Shairport Sync MQTT remote commands. Pause, next/previous, relative volume and direct MQTT play were verified on the original project; commands depend on the sender. Commands are never retained.
- Read-only approximate AirPlay input volume from the first dB field, not physical receiver volume. No absolute volume slider or physical power control.
- Idle is **not** physical standby. Active session without playback is treated as paused after a stop-playing event. A session ending normally clears displayed metadata.
- Since v0.1.2: a local pause updates the media player immediately after successful MQTT publication; the provisional display waits up to 20 seconds for playback confirmation, then reverts to the last observed state if none arrives. The `airplay_pause_pending` attribute identifies provisional state. MQTT publication does not prove that the sender accepted the command.
- Since v0.1.1: a pause requested via this media player preserves its controls and metadata for up to 15 minutes even when Shairport reports no recent audio activity. Verified direct MQTT playback can be resumed in this condition. Resume, stop, expiry, or loss of availability releases the hold. MQTT does not reliably distinguish an external pause from disconnection; physically disconnecting AirPlay while already on a locally requested pause can leave the display paused until the hold expires or Stop is pressed. A pause initiated exclusively on the iPhone may still become idle.
- With `publish_retain = "no"`, HA cannot recover already-published metadata/status after a reload or broker loss. Reconnect AirPlay to obtain fresh state. The player starts unknown until a state event is received. Existing Shairport discovery can stay enabled.
- With the optional bridge, Bluetooth title, artist, album, play/pause state and codec are read from BlueZ and BlueALSA. AVRCP pause takes precedence over an active PCM transport. The bridge polls once per second; device updates may arrive later.
- Play/pause, stop, next/previous and relative volume use the Bluetooth player/PCM when available. Sender support and audible volume behavior still need live testing. The volume is BlueALSA's input volume, not the physical Sony knob.
- Automatic selection uses the newest source entering playback, then playing > paused > idle. This controls the Home Assistant display and command target only; it does not switch the amplifier or prevent simultaneous audio. Bluetooth artwork is not provided. CD/tape/radio/IR control is not implemented.
- v0.1.0 and the v0.1.1 pause fix were tested on a live Home Assistant instance; the v0.1.2 responsive UI and v0.2.0 Bluetooth bridge still need live validation. Run the acceptance checklist below before relying on automation.

## Acceptance checklist

- Install/add/reload integration, confirm player and existing controller entities appear.
- Start streaming from Apple Music, confirm title/artist, cover and playing status.
- Pause in Home Assistant: the Play control should appear immediately, before the sender confirms pause. Confirm that it remains correct after the confirmation timeout. Wait until Shairport reports inactive (previously the controls disappeared); verify that Play, title and cover stay visible, then resume via Play. Check next/previous and volume step at low volume.
- Test Stop during a held pause; the assumed paused state must clear. Allow 15 minutes for a pause hold to expire if the AirPlay connection was removed while paused.
- Disconnect AirPlay during playback (without first pausing via HA): player becomes idle, metadata/cover clear.
- Connect Bluetooth, play and pause from the phone; verify metadata and pause even when PCM is still running. Test Play/Pause, next/previous and volume steps from HA at low volume.
- Disconnect Bluetooth; confirm idle or fallback to an existing AirPlay session. Start AirPlay after Bluetooth, and vice versa, to verify source and control routing. Stop the bridge and verify AirPlay still works.
- Restart Home Assistant and reconnect AirPlay; observe fresh status and confirm Bluetooth still works.
- Stop Pi controller or disconnect MQTT: player becomes unavailable (MQTT last will may take time).
- Remove the integration: only its media player/subscriptions are removed; existing MQTT entities and Pi services are untouched.

## Changelog

See [CHANGELOG.md](CHANGELOG.md) and [GitHub Releases](https://github.com/rr-cube/sony-hifi/releases). Each new manifest version on main is published as a tagged release after tests succeed. Versions that already have a release are never republished.

## Development

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q custom_components pi
```

Unit tests exercise observed message order, volume parsing, input validation, artwork handling, and session changes without Home Assistant. For live validation, use a test HA instance.

## Roadmap

Bluetooth artwork exploration, audio-source arbitration, automatic power and source switching (IR hardware), physical volume control and safe standby logic.

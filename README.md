# Sony HiFi

Home Assistant custom integration for a Sony CMT-GP7 retrofitted with a Raspberry Pi, Shairport Sync (AirPlay 2), and an MQTT-connected controller.

**Version 0.1.2 — early test version.** AirPlay media player only. It does not replace the original Sony amplifier or its controls.

## Voraussetzungen / Prerequisites

- Home Assistant with a working MQTT integration.
- Raspberry Pi with Shairport Sync compiled with AirPlay 2, metadata and MQTT support.
- Shairport Sync MQTT settings: `topic = "sony-hifi/airplay";`, `publish_parsed = "yes";`, `publish_cover = "yes";`, `enable_remote = "yes";`. Enable metadata and cover art as well.
- The existing Pi controller publishes retained `online` / `offline` to `sony-hifi/availability`. The integration uses that **controller** availability; it does not independently verify the amplifier or Shairport service.
- Routes/ACLs must permit Home Assistant to subscribe to the namespace and publish to its `/airplay/remote` topic. Keep MQTT private; protect credentials and use a separate user/appropriate ACLs.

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

## Features and limitations

- Native media player, AirPlay session/playback status, title, artist, album and track ID.
- Cover artwork delivered locally through Home Assistant's media-player image proxy (bounded to 5 MiB, recognized raster formats only).
- Play, pause, stop, next/previous track, relative volume up/down via Shairport Sync MQTT remote commands. Pause, next/previous, relative volume and direct MQTT play were verified on the original project; commands depend on the sender. Commands are never retained.
- Read-only approximate AirPlay input volume from the first dB field, not physical receiver volume. No absolute volume slider or physical power control.
- Idle is **not** physical standby. Active session without playback is treated as paused after a stop-playing event. A session ending normally clears displayed metadata.
- Since v0.1.2: a local pause updates the media player immediately after successful MQTT publication; the provisional display waits up to 20 seconds for playback confirmation, then reverts to the last observed state if none arrives. The `airplay_pause_pending` attribute identifies provisional state. MQTT publication does not prove that the sender accepted the command.
- Since v0.1.1: a pause requested via this media player preserves its controls and metadata for up to 15 minutes even when Shairport reports no recent audio activity. Verified direct MQTT playback can be resumed in this condition. Resume, stop, expiry, or loss of availability releases the hold. MQTT does not reliably distinguish an external pause from disconnection; physically disconnecting AirPlay while already on a locally requested pause can leave the display paused until the hold expires or Stop is pressed. A pause initiated exclusively on the iPhone may still become idle.
- With `publish_retain = "no"`, HA cannot recover already-published metadata/status after a reload or broker loss. Reconnect AirPlay to obtain fresh state. The player starts unknown until a state event is received. Existing Shairport discovery can stay enabled.
- Bluetooth playback and CD/tape/radio/IR control are not represented in this first player. The existing Bluetooth audio and pairing services are unaffected.
- v0.1.0 and the v0.1.1 pause fix were tested on a live Home Assistant instance; the v0.1.2 responsive UI still needs live validation. Run the acceptance checklist below before relying on automation.

## Acceptance checklist

- Install/add/reload integration, confirm player and existing controller entities appear.
- Start streaming from Apple Music, confirm title/artist, cover and playing status.
- Pause in Home Assistant: the Play control should appear immediately, before the sender confirms pause. Confirm that it remains correct after the confirmation timeout. Wait until Shairport reports inactive (previously the controls disappeared); verify that Play, title and cover stay visible, then resume via Play. Check next/previous and volume step at low volume.
- Test Stop during a held pause; the assumed paused state must clear. Allow 15 minutes for a pause hold to expire if the AirPlay connection was removed while paused.
- Disconnect AirPlay during playback (without first pausing via HA): player becomes idle, metadata/cover clear.
- Restart Home Assistant and reconnect AirPlay; observe fresh status and confirm Bluetooth still works.
- Stop Pi controller or disconnect MQTT: player becomes unavailable (MQTT last will may take time).
- Remove the integration: only its media player/subscriptions are removed; existing MQTT entities and Pi services are untouched.

## Changelog

See [CHANGELOG.md](CHANGELOG.md) and [GitHub Releases](https://github.com/rr-cube/sony-hifi/releases). Each new manifest version on main is published as a tagged release after tests succeed. Versions that already have a release are never republished.

## Development

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q custom_components
```

Unit tests exercise observed message order, volume parsing, input validation, artwork handling, and session changes without Home Assistant. For live validation, use a test HA instance.

## Roadmap

Bluetooth playback metadata and control, unified streaming status, automatic power and source switching (IR hardware), physical volume control and safe standby logic.

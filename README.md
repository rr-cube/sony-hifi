# Sony HiFi

Home Assistant custom integration for a Sony CMT-GP7 retrofitted with a Raspberry Pi, Shairport Sync (AirPlay 2), and an MQTT-connected controller.

**Version 0.6.0 — IR development preview (not released; use v0.5.0 without IR hardware).** Unified AirPlay 2 and optional Bluetooth media player. It does not replace the original Sony amplifier or its controls.

## Installation & Dokumentation

- **[Schritt-für-Schritt-Anleitung: Raspberry Pi und Home Assistant](docs/INSTALLATION.de.md)** — frische SD-Karte, MQTT, AirPlay 2, Bluetooth, Marketplace, Test, Update und Rollback.
- **[Hardware-Anforderungen und IR-Komponenten](docs/HARDWARE.de.md)**
- **[IR-Entwicklungsstand: Einlernen, Testen, Aktivieren und interner Einbau](docs/IR.de.md)**
- **[Projekt-Roadmap](ROADMAP.md)**
- [GitHub Releases](https://github.com/rr-cube/sony-hifi/releases)

### Existing installations / Bestehende Installation

Do not reinstall Shairport, BlueALSA or the existing pairing/controller scripts. Check out a published release (or an explicitly verified commit) of this repository, then on the Pi:

```bash
sudo /usr/bin/python3 pi/install.py update --dry-run
sudo /usr/bin/python3 pi/install.py update
sudo /usr/bin/python3 pi/install.py status
```

Use `install` instead of `update` if the optional bridge services have not already been installed. If the update fails, the installer attempts to restore the previous files and systemd service states. Manual recovery:

```bash
sudo /usr/bin/python3 pi/install.py rollback
```

Normal updates manage only the three bridge/device-manager services, with checksummed payloads, local backups and root-protected program files. Existing credentials, Bluetooth pairings and audio configuration are not changed. Home Assistant must be updated separately through Marketplace, then restarted. A fresh Pi requires the upstream AirPlay/BlueALSA setup first; see the full installation guide. v0.4.0 update and rollback passed live tests on the original Pi 4; fresh installation is still unverified. v0.5.0 has automated tests but needs live acceptance.

### Home Assistant

Requires a configured private MQTT broker and Home Assistant 2026.3+ for local brand PNGs. Add the repository URL via Marketplace → Add from link as an integration. Install the selected version, restart Home Assistant, then add **Sony HiFi** under Settings → Devices & services using base topic `sony-hifi`. The current integration has its own original HiFi icon under `custom_components/sony_hifi/brand/`.

The Pi MQTT settings are in root-only `/etc/sony-hifi-mqtt.conf`. The service availability topic is `sony-hifi/availability`. AirPlay uses `sony-hifi/airplay`; Bluetooth commands and state use `sony-hifi/bluetooth/media/`; diagnostics publish retained snapshots every 30 seconds. Device management uses `sony-hifi/bluetooth/devices/{state,availability,set}`. Use distinct AirPlay and Bluetooth display names on the iPhone without changing MQTT topics.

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
- Play/pause, stop, next/previous and relative volume use the Bluetooth player/PCM when available. The original iPhone/Pi setup passed live playback and volume control tests; other senders may behave differently. The volume is BlueALSA's input volume, not the physical Sony knob.
- Automatic selection uses the newest source entering playback, then playing > paused > idle. This controls the Home Assistant display and command target only; it does not switch the amplifier or prevent simultaneous audio. Bluetooth artwork is not provided. CD/tape/radio/IR control is not implemented.
- Optional IR control (v0.6.0 development): learn Sony SIRC commands twice, verify actual device response locally, and expose only verified actions as separate HA buttons. No IR service or GPIO configuration is enabled by default. No automatic power/source switching or physical state feedback; actual hardware tests are pending. See [IR setup](docs/IR.de.md).
- Bluetooth device management (v0.5.0): see connected device names, paired device count, and pairing countdown. Select a specific Bluetooth device, disconnect without unpairing, or explicitly prepare and confirm removal within 20 seconds. The existing pairing switch opens the 180-second window. Devices are selected by stable opaque identifiers, never by list position. Only authorize trusted MQTT clients; the two-step protocol prevents accidental removal, not malicious broker clients.
- v0.2.0 was validated on a live Pi 4 and Home Assistant (all eight Bluetooth metadata/control/source-switch checks passed); all seven existing services were active after reboot. The v0.3.0 diagnostic readings were then confirmed live. v0.4.0 update and rollback and all five live acceptance checks passed on the original Pi. A fresh install and v0.5.0 live acceptance remain outstanding. Run the acceptance checklist below before relying on automation.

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
- With the diagnostics bridge installed, verify all six sensors, including seven active services and individual service attributes. Compare temperature, uptime and WLAN signal to Pi commands. Disconnect/stop only the diagnostics bridge and verify its sensors become unavailable while audio remains usable, then restart it.
- Verify Bluetooth inventory, pairing countdown, disconnect/reconnect, prepare/cancel and expiration; remove only an explicitly expendable test device, then pair it again. Stop the device-management service and verify it becomes unavailable while audio remains usable.
- Remove the integration: only its native entities and subscriptions are removed; existing MQTT entities and Pi services are untouched.

## Changelog

See [CHANGELOG.md](CHANGELOG.md) and [GitHub Releases](https://github.com/rr-cube/sony-hifi/releases). The release workflow publishes a tagged release and a checksummed Pi source archive after tests succeed. A queued workflow is not a published release. Versions that already have a release are never republished. If GitHub-hosted runners are unavailable, see the manual release procedure in [docs/RELEASING.md](docs/RELEASING.md).

## Development

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q custom_components pi
```

Unit tests exercise observed message order, volume parsing, input validation, artwork handling, and session changes without Home Assistant. For live validation, use a test HA instance.

## Roadmap

See [ROADMAP.md](ROADMAP.md).

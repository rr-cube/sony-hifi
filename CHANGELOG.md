# Changelog

## 0.6.0

- Development preview: optional GPIO IR transmitter/receiver service for Sony SIRC. Capture twice, require manual observation to verify, and publish only verified commands to Home Assistant.
- Separate physical IR control buttons distinct from stream controls. Session-scoped, bounded non-retained commands; no guessed codes, blind automatic power toggle, or assumed device state.
- Explicit installer flag `--with-ir` for preconfigured hardware, transactional rollback, preserved local learned-code file, optional service omitted by default.
- Internal optical emitter and MD audio-input concept documented; hardware and live acceptance still required. No stable release yet.

## 0.5.0

- Independent BlueZ Bluetooth device management service, with connected names, paired-device count and pairing timer.
- Native device selector and disconnect, prepare removal, confirm removal and cancel buttons. Removal requires the selected device and a short-lived matching confirmation; commands are not retained, and old state is invalidated on inventory changes or broker loss.
- Installer upgrade from v0.4.0 adds the new service without modifying existing pairings, audio configuration or base scripts; rollback removes the added service.
- German and English labels, MQTT protocol tests and updated documentation/roadmap.
- v0.4.0 update, rollback and all five acceptance checks passed on the original Pi 4. v0.5.0 has automated tests; live device management and fresh installation remain unverified.

## 0.4.0

- New transactional Pi installer with checksum validation, migration of managed bridge code to a root-protected location, backups, dry-run, automatic failure recovery and manual rollback.
- Fresh-install payload based on the original working controller, audio playback service, pairing agent and `sony-bt`; non-fresh updates deliberately preserve existing base scripts and paired devices.
- Step-by-step Raspberry Pi OS, NQPTP/Shairport Sync, MQTT, Bluetooth and Home Assistant setup, plus hardware requirements and roadmap.
- Document distinct AirPlay/Bluetooth display names; no unsupported iOS icon/device identity changes.
- Original HiFi Marketplace icon with a 512px high-resolution asset.
- Use one runner per workflow run, explicit Ubuntu 24.04 and per-revision concurrency; release includes checksummed Pi source archive.
- v0.3.0 diagnostic sensor readings confirmed on the original Pi. The new installer and fresh controller still need live acceptance tests.

## 0.3.0

- Add six native diagnostic sensors for CPU temperature, uptime, Wi-Fi signal, memory usage, disk usage and active service count with individual statuses.
- New optional read-only Raspberry Pi systemd diagnostics bridge sends a timestamped retained MQTT heartbeat every 30 seconds; it does not modify existing audio services.
- Reject stale or invalid telemetry and mark diagnostics unavailable on broker loss, bridge shutdown or a missing heartbeat.
- German and English sensor translations, installation instructions and automated protocol/lifecycle tests.
- v0.2.0 Bluetooth control, metadata and source switching passed all eight live acceptance checks; all seven existing services restarted successfully. v0.3.0 still needs live validation.

## 0.2.0

- Unified media player for AirPlay 2 and Bluetooth via an optional Pi-side MQTT bridge.
- Display Bluetooth AVRCP play/pause status, title, artist, album, codec and relative volume; pause remains visible even while the transport is still running.
- Automatically select the most recently started playing source, and route media commands to that source without disconnecting the other.
- Add a standalone systemd service for BlueZ and BlueALSA v4.3.1, with session-scoped non-retained MQTT commands and bridge availability.
- Preserve the existing AirPlay-only setup when the optional bridge is not installed. Bluetooth artwork and physical source switching are not implemented.
- Added unit tests for Bluetooth snapshots, source selection, command routing and volume handling. Live Bluetooth control validation is still required.

## 0.1.2

- Show the paused state and Play control immediately after a locally issued MQTT pause command is published.
- Reconcile the provisional display with Shairport Sync's status; revert to the last observed state if confirmation is missing after 20 seconds.
- Cancel the provisional state when the user resumes or stops, the controller becomes unavailable, or the integration unloads.
- Added regression tests for command latency, confirmation timing, timeout and rapid pause/resume.
- Publish versioned GitHub Releases after successful tests on the default branch.

## 0.1.1

- Preserve controls and artwork after an HA-initiated pause even when Shairport Sync reports no audio activity.
- Bound the assumed paused state to 15 minutes; clear on confirmed resume, stop, expiry or loss of availability.
- Regression tests for inactivity and the MQTT media-player command path.

## 0.1.0

- Initial native Home Assistant AirPlay media player with metadata, artwork, and playback/relative-volume commands.
- MQTT config flow, German and English translations, and HACS/Marketplace repository structure.

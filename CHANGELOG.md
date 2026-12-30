# Changelog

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

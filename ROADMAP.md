# Roadmap

Geplante Etappen, keine verbindlichen Veröffentlichungstermine. Hardwareabhängige Funktionen werden erst nach Tests auf realer Hardware freigegeben.

| Version | Schwerpunkt | Status |
|---|---|---|
| 0.1.x | AirPlay 2, Cover und Mediensteuerung in HA | Live getestet |
| 0.2.0 | Bluetooth und automatische Wahl der gesteuerten Quelle | 8/8 Live-Checks bestanden; 7 Dienste nach Pi-Neustart aktiv |
| 0.3.0 | CPU-Temperatur, Laufzeit, WLAN, RAM, Speicher, Dienststatus | Diagnosewerte live empfangen |
| 0.4.0 | Installer, Updates, Rollback, vollständige Installationsanleitung, Hardware-Anforderungen, Marketplace-Icon | Update und Rollback live erfolgreich; 5/5 Abnahmetests; Fresh-Install ausstehend |
| 0.5.0 | Bluetooth-Geräteverwaltung: Liste, Kopplungstimer, Trennen, bestätigtes Entfernen | 72/72 automatisierte Tests; 9/9 Live-Checks bestanden; endgültiges Entkoppeln noch nicht live getestet |
| 0.6.0 | IR-Prototyp: Aufnahme und Aussenden von Sony-Fernbedienungscodes; interner optischer Sender, Einbaukonzept für den Pi; Audio-Prioritätskonzept | Geplant, IR-Hardware erforderlich |
| 0.7.0 | Physische IR-Steuerung von Lautstärke/Eingang/Power, ohne blindes Toggle | Geplant, abhängig vom IR-Prototyp |
| 0.8.0 | Unterspannung, WLAN-Abbrüche, Health-Checks, optionale HA-Benachrichtigungen | Geplant |
| 0.9.0 | Automatisches Einschalten/Standby nur bei verlässlichem Zustandsfeedback; Upgrade- und Recovery-Tests | Geplant |
| 1.0.0 | Stabile, reproduzierbare Installation und dokumentierte Hardware-Optionen | Ziel |

## Nicht Teil der aktuellen Implementierung

- Keine Firmware-Änderung oder Eingriffe in die Netzspannungsversorgung der Sony.
- Kein echtes Umschalten zwischen CD, Kassette und Radio ohne IR-Hardware.
- Kein paralleler Stream-Mixer oder garantierter Audio-Mutex; aktuelle Quellenwahl steuert die HA-Entität.
- Kein eigenes AirPlay-Symbol im iOS-Ausgabemenü, keine Apple-Identitäts-Spoofing.
- Kein öffentlich erreichbarer MQTT- oder Home-Assistant-Zugang erforderlich.

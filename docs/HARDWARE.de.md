# Hardware-Anforderungen

## Basis (bereits mit Sony CMT-GP7 getestet)

| Teil | Empfehlung |
|---|---|
| Raspberry Pi | Pi 4 Model B mit 2 GB RAM (getestet) |
| Betriebssystem | Raspberry Pi OS Lite 64-bit, Debian 13/Trixie |
| Speicher | Zuverlässige microSD, 32 GB empfohlen |
| Stromversorgung | Geeignetes USB-C-Netzteil für Pi 4 (5 V, 3 A), am vorhandenen sicheren Stromanschluss; kein zusätzlicher Netzadapter für IR |
| Verbindung | LAN empfohlen oder stabiles WLAN, Bluetooth integriert |
| Audio | 3,5-mm-Stereo-auf-zwei-Cinch-Leitung in den Line-/Audio-Eingang der Sony |
| Home Assistant | Separate HA-Instanz mit MQTT-Broker, im privaten Netz |
| Optional | USB-DAC mit Linux-ALSA-Unterstützung; dann Audio-Gerätenamen anpassen |

Pi und Sony werden über Line-Pegel verbunden. Der Pi wird aktuell separat mit seiner sicheren USB-C-Stromversorgung gespeist. Ein interner 5-V-Abgriff in der Sony ist **nicht** Bestandteil dieses Projekts; keine Arbeiten an netzspannungsführenden Teilen. Für eine spätere interne Montage elektrische Sicherheit, Temperatursituation, Platz, WLAN-Empfang und Stromversorgung fachgerecht prüfen lassen.

## Geplante IR-Steuerung (Software-Prototyp; Hardware noch nicht getestet)

Die Sony verwendet voraussichtlich eine Variante des Sony-SIRC-Protokolls mit 40 kHz Trägerfrequenz. Der konkrete CMT-GP7-Befehlssatz muss mit einer Originalfernbedienung gelernt und getestet werden.

| Bauteil | Konkrete Empfehlung |
|---|---|
| IR-Sende-LED | **Vishay TSAL4400**, 940 nm, 3 mm für verdeckten Nahbereich; TSAL6200 (5 mm) oder andere passende 940-nm-LED ebenfalls möglich |
| IR-Empfänger | **Vishay TSOP38S40**, 40 kHz, speziell für Sony 12-/15-/20-bit-IR-Codes; passend versorgt mit 3,3 V (TSOP38240 als Alternative) |
| Treiber | 3,3-V-logikkompatibler Transistor/MOSFET mit Strombegrenzungswiderstand(en); alternativ fertiges IR-Sendemodul mit Treiber und geeignetem 3,3-V-Steuereingang |
| Aufbau | Steckbrett, passende Widerstände, Dupont-Leitungen, gemeinsame Masse |
| Referenz | Originalfernbedienung der Sony, um Befehle zu erfassen |

Die IR-LED nicht direkt als Last an einen GPIO anschließen. GPIO nur als Steuersignal für den Treiber verwenden; Strom, Widerstand und Pinbelegung anhand des konkreten Bauteils dimensionieren. 5-V-Signale niemals direkt an einen 3,3-V-GPIO führen. Ein zusätzlicher Netzstecker ist für diese kleinen IR-Komponenten nicht erforderlich; Leistungsreserve des Pi-Netzteils beachten. Das IR-Modul wird außen am IR-Sensor positioniert, ohne das Gehäuse der Anlage öffnen zu müssen.

[IR-Entwickleranleitung mit Lernmodus, MD-Eingang und Installationsschritten](IR.de.md).

Datenblätter: [TSAL4400](https://www.vishay.com/docs/81006/tsal4400.pdf), [TSAL6200](https://www.vishay.com/docs/81010/tsal6200.pdf), [TSOP38S40](https://www.vishay.com/doc?82723). [Sony-SIRC-Referenz](https://www.nxp.com/docs/en/application-note/AN3053.pdf).

Später: IR-Codes lernen, zunächst einzelne Befehle bei niedriger Lautstärke testen. An-/Aus-Toggle bedeutet ohne separate Rückmeldung nicht, dass die Anlage wirklich an oder aus ist. Automatische Einschaltlogik erst mit zuverlässiger Zustandsrückmeldung oder nachweislich diskreten Befehlen umsetzen.

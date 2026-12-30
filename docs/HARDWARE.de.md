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

## Geplante IR-Steuerung (noch nicht implementiert/getestet)

Die Sony verwendet voraussichtlich eine Variante des Sony-SIRC-Protokolls mit 40 kHz Trägerfrequenz. Der konkrete CMT-GP7-Befehlssatz muss mit einer Originalfernbedienung gelernt und getestet werden.

| Bauteil | Konkrete Empfehlung |
|---|---|
| IR-Sende-LED | **Vishay TSAL6200**, 940 nm, 5 mm; alternativ 940-nm-LED mit passendem Stromtreiber |
| IR-Empfänger | **Vishay TSOP38S40**, 40 kHz, speziell für Sony 12-/15-/20-bit-IR-Codes; passend versorgt mit 3,3 V |
| Treiber | 3,3-V-logikkompatibler Transistor/MOSFET mit Strombegrenzungswiderstand(en); alternativ fertiges IR-Sendemodul mit Treiber und geeignetem 3,3-V-Steuereingang |
| Aufbau | Steckbrett, passende Widerstände, Dupont-Leitungen, gemeinsame Masse |
| Referenz | Originalfernbedienung der Sony, um Befehle zu erfassen |

Die IR-LED nicht direkt als Last an einen GPIO anschließen. GPIO nur als Steuersignal für den Treiber verwenden; Strom, Widerstand und Pinbelegung anhand des konkreten Bauteils dimensionieren. 5-V-Signale niemals direkt an einen 3,3-V-GPIO führen. Ein zusätzlicher Netzstecker ist für diese kleinen IR-Komponenten nicht erforderlich; Leistungsreserve des Pi-Netzteils beachten. Im ersten Prototyp wird das IR-Modul außen am IR-Sensor positioniert, ohne das Gehäuse der Anlage öffnen zu müssen.

Datenblätter: [TSAL6200](https://www.vishay.com/docs/81010/tsal6200.pdf), [TSOP38S40](https://www.vishay.com/doc?82723). [Sony-SIRC-Referenz](https://www.nxp.com/docs/en/application-note/AN3053.pdf).

### Perspektive: verdeckter Einbau\n\nNach einem erfolgreichen externen Prototyp ist ein optischer IR-Sender im Gehäuse vorgesehen. Laut [Service-Handbuch HCD-GP7](https://www.manualslib.com/manual/910782/Sony-Hcd-Gp7.html) befindet sich der Empfänger IC891 auf der Frontplatine. Die LED muss auf dessen optisch empfindliche Seite gerichtet werden, ohne den Empfang von außen zu blockieren oder den Empfänger zu übersteuern. Die konkrete mechanische Position ist noch nicht geprüft. Die vorhandene Elektronik soll unverändert bleiben. Für die GPIO-Sendung ist `gpio-ir-tx` vorgesehen, damit der analoge Pi-Audioausgang weiterhin verwendet werden kann. Interner Pi-Einbau und Stromversorgung sind wegen Platz, Wärme und elektrischer Sicherheit separat fachgerecht zu prüfen; keine Änderung an netzspannungsführenden Teilen durch den Benutzer.\n\nSpäter: IR-Codes lernen, zunächst einzelne Befehle bei niedriger Lautstärke testen. An-/Aus-Toggle bedeutet ohne separate Rückmeldung nicht, dass die Anlage wirklich an oder aus ist. Automatische Einschaltlogik erst mit zuverlässiger Zustandsrückmeldung oder nachweislich diskreten Befehlen umsetzen.

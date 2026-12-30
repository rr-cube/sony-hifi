# IR-Steuerung: v0.6.0 Entwicklungsstand

**Noch nicht auf der echten Sony CMT-GP7 getestet.** Solange keine IR-Hardware
vorhanden ist: nichts am laufenden Pi ändern, v0.5.0 weiterverwenden.
Dieser Entwicklungsstand wird nicht als stabiles Release veröffentlicht.
Es werden keine geratenen Sony-Codes und keine automatische Power-/Quellensteuerung implementiert.

## 1. Hardware zunächst außerhalb der Sony

Ziel: eine 3-mm-IR-LED in der späteren Frontblende, optisch zum Originalempfänger
IC891 ausgerichtet. Den Prototyp zuerst **außerhalb** des geschlossenen Gerätes
bei niedriger Lautstärke aufbauen und testen.

- Vishay TSAL4400 (940 nm, 3 mm) empfohlen; TSAL6200 (5 mm) ebenfalls möglich.
- TSOP38S40 (40 kHz, für Sony SIRC) zum Lernen; TSOP38240 ist ein möglicher Ersatz.
- BC337 oder geeigneter Logikpegel-MOSFET als Treiber; keine LED-Last direkt am GPIO.
- Strombegrenzungswiderstand: für den Nahbereich zunächst 1 kΩ bei 5 V (nur
  wenige mA LED-Strom), bei Bedarf mit konkreter Schaltung/Datenblatt anpassen.
  Bei BC337 etwa 1 kΩ Basiswiderstand und 10 kΩ Basis-Pulldown. Pinbelegung prüfen.
- Empfänger mit 3,3 V versorgen, Abblockkondensator gemäß Datenblatt; GPIO ist nicht 5-V-tolerant.
- Erst nach erfolgreichem Prototyp eine feste isolierte Montage planen; keine
  Breadboards oder losen Leitungen im Gehäuse. Arbeiten im Inneren sowie die
  Versorgung im Standby fachgerecht prüfen lassen. Keine selbstständigen
  Eingriffe an netzspannungsführenden Teilen.

Vorgesehene Pins (BCM-Nummern): TX GPIO23 (physischer Pin 16),
RX GPIO24 (physischer Pin 18). Geeignete Treiberschaltung und gemeinsame Masse
des Pi-Niederspannungsaufbaus vorausgesetzt. Vorher auf freie GPIOs prüfen.
Kein PWM-Overlay: der Pi verwendet seinen analogen Audioausgang für die Sony.

## 2. Kernel-IR einrichten (erst mit Hardware)

Auf Raspberry Pi OS Trixie:

```bash
sudo apt install ir-keytable v4l-utils
command -v ir-ctl
```

Backup von `/boot/firmware/config.txt` erstellen. Die folgenden beiden
Overlays nur einmal unter `[all]` ergänzen, sofern die Pins frei sind:

```ini
dtoverlay=gpio-ir-tx,gpio_pin=23
dtoverlay=gpio-ir,gpio_pin=24,rc-map-name=rc-empty
```

Nach sicherem Neustart:

```bash
ls -l /dev/lirc*
sudo ir-keytable
sudo ir-ctl -d /dev/lirc0 --features
sudo ir-ctl -d /dev/lirc1 --features
```

Tatsächliche Geräte anhand der Features identifizieren; die Nummern können
anders sein. Der Sender muss Pulsübertragung und einstellbare Trägerfrequenz,
der Empfänger Mode2-Empfang unterstützen. Die Software speichert die
physische sysfs-Identität, nicht die Nummer allein. Bei abweichendem sysfs-Layout
auf der realen Hardware bricht sie ab, statt an ein anderes Gerät zu senden.

## 3. Lokal konfigurieren, lernen und verifizieren

Mit einem ausdrücklich geprüften Checkout des IR-Entwicklungsstands:
**Beispiel** für TX auf lirc1 und RX auf lirc0; tatsächliche Zuordnung verwenden.

```bash
sudo /usr/bin/python3 pi/ir_bridge.py configure --tx /dev/lirc1 --rx /dev/lirc0
sudo /usr/bin/python3 pi/ir_bridge.py check
sudo /usr/bin/python3 pi/ir_bridge.py learn volume_down
sudo /usr/bin/python3 pi/ir_bridge.py test volume_down
sudo /usr/bin/python3 pi/ir_bridge.py list
```

Beim Lernen werden zwei kurze Tastendrücke der Originalfernbedienung
aufgenommen, als Sony-SIRC-12/15/20-Bit erkannt und nur bei Übereinstimmung
gespeichert. Unbekannte Formate werden abgewiesen. Beim Test wird die
gespeicherte Wellenform einmal gesendet (drei SIRC-Frames bei 40 kHz).
Erst wenn die Anlage exakt richtig reagiert, `VERIFIED` eintippen. Dies
aktiviert den Befehl für MQTT. Ein nicht bestätigter Test ist nicht freigegeben.
Bei versehentlich falsch gelernten Tasten `learn <action> --replace`;
`forget <action>` entfernt die lokale Zuordnung. Keine automatischen Retry-Sends.

Erlaubte Namen: `power_toggle`, `volume_up`, `volume_down`, `mute`,
`function` (Quelle weiterschalten), `md`, `cd`, `tape`, `tuner`, `play`,
`pause`, `stop`, `next`, `previous`. Nur tatsächlich vorhandene Tasten
lernen; keine diskreten Quellwechsel erfinden, falls die Originalfernbedienung
nur FUNCTION hat.

Die root-geschützte Datei `/var/lib/sony-hifi-ir/config.json` enthält die
Hardware-Identitäten sowie die lokal gelernten Befehle. Keine fremden
Konfigurationen blind importieren. Sie wird bei normalen Updates und Rollback
nicht gelöscht. Die Datei enthält keine MQTT-Zugangsdaten.

## 4. Dienst installieren (freiwillig)

```bash
sudo /usr/bin/python3 pi/install.py update --with-ir --dry-run
sudo /usr/bin/python3 pi/install.py update --with-ir
sudo /usr/bin/python3 pi/install.py status
```

Normales `update` ohne `--with-ir` aktiviert niemals den neuen Dienst. Ist
er bereits installiert, wird er ohne Flag nicht aktualisiert; bei späteren
IR-Updates erneut explizit `--with-ir` verwenden. Der Installer verweigert
die Aktivierung ohne konfigurierten erreichbaren Sender und erhält die
bisherigen Dienste bei einem fehlgeschlagenen Preflight. Die zusätzlichen
Projektdateien und systemd-Zustände sind in der Transaktion enthalten.
Lernmaterial bleibt unabhängig davon erhalten.

```bash
sudo journalctl -u sony-hifi-ir -n 40 --no-pager
# Bei Bedarf sofort deaktivieren, ohne AirPlay/Bluetooth anzutasten:
sudo systemctl disable --now sony-hifi-ir
```

## 5. Home Assistant

Die Integration ab v0.6.0 (nach Veröffentlichung) legt native IR-Buttons
nur für verifizierte Aktionen an, sobald das neue MQTT-Topic online ist.
Sie sind bei Dienst-/Broker-Ausfall und abgelaufenem Heartbeat nicht bedienbar.
Bei vergessenem Befehl bleibt die Entität im Register ggf. vorhanden, aber
nicht verfügbar. Ohne IR-Dienst erscheinen keine IR-Buttons auf einer
frischen Integration.

MQTT unter dem bestehenden Basistopic: `sony-hifi/ir/state`,
`sony-hifi/ir/availability`, `sony-hifi/ir/set`. Status und Verfügbarkeit
retained, Befehle nicht retained (QoS 0). Session-ID, Anforderungs-ID,
kurzes Zeitfenster, Allowlist und Sendeintervall begrenzen Wiederholungen.
Nur vertrauenswürdigen MQTT-Clients Zugang zum Befehls-Topic erteilen.

**Keine behauptete physische Rückmeldung:** „Power toggle“ ist ein Umschaltbefehl,
kein Zustand. Ein erfolgreicher Sendeprozess beweist keine Reaktion der Sony.
IR-Lautstärke betrifft den Verstärker, die Medienplayer-Lautstärke weiterhin
den Stream. Keine automatische Kopplung an AirPlay-/Bluetooth-Start.

## 6. MD-Eingang und späterer interner Pi

Der vorhandene MD (VIDEO)-Anschluss ist ein analoger Stereo-Eingang.
Das Service-Handbuch HCD-GP7 bezeichnet ihn als J301 (Verstärker-Block, S. 26).
Für den verdeckten Einbau wird der Pi weiterhin an diesem Signalpfad
angeschlossen, ohne CD-, Kassette-, Radio- oder Verstärker-Funktionen zu
entfernen. Vorgesehen ist eine möglichst kurze, abgeschirmte interne Leitung.
Falls die äußeren Cinch-Anschlüsse nutzbar bleiben sollen, eine elektrisch
geeignete Stereo-Umschaltung (break-before-make) vorsehen – nicht zwei
Audioausgänge parallel schalten. Anschlusspunkte, Masseführung, Brummfreiheit,
Wärme, Isolation, HF-Empfang und unabhängige Standby-Stromversorgung müssen
am konkreten Gerät fachgerecht geprüft werden. Keine Lötarbeiten an
netznahen oder unbekannten Anschlüssen.

Quellen: [Sony Service-Handbuch, AMP section](https://www.manualslib.com/manual/910782/Sony-Hcd-Gp7.html?page=26),
[Pi GPIO-Overlays](https://github.com/raspberrypi/firmware/blob/master/boot/overlays/README),
[Debian Trixie ir-ctl](https://manpages.debian.org/trixie/v4l-utils/ir-ctl.1.en.html),
[TSAL4400](https://www.vishay.com/docs/81006/tsal4400.pdf),
[TSOP38S40](https://www.vishay.com/docs/82723/tsop38s.pdf).

## Abnahme auf echter Hardware (ausstehend)

- Baseline AirPlay/Bluetooth und Analogton vor und nach dem GPIO-Overlay.
- Zwei Aufnahmen pro tatsächlich vorhandener Taste, nicht identische Aufnahmen abweisen.
- Einzelne lokale Befehle zuerst mit niedriger Lautstärke, anschließend HA-Buttons.
- Nicht verifizierte/vergessene Befehle sind nicht bedienbar; Stoppen des IR-Dienstes betrifft keine Audio-Dienste.
- Reboot, Zuordnung der IR-Geräte, MQTT-Ausfall, abgelaufene bzw. doppelte Befehle prüfen.
- Power-Toggle ausschließlich manuell, keine automatische Einschaltlogik.
- Erst danach Einbauprototyp und verlässlicher Empfang der Originalfernbedienung.

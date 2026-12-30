# Sony HiFi – Schritt-für-Schritt-Installation

Referenz: Raspberry Pi 4 mit 2 GB RAM, Raspberry Pi OS Lite 64-bit (Debian 13/Trixie), interne 3,5-mm-Audioausgabe, Sony CMT-GP7, Home Assistant mit MQTT. Die vorhandene Anlage und ihre CD-/Kassetten-/Radiofunktionen bleiben unverändert.

**Wichtig:** Wer bereits eine funktionierende Sony-HiFi-Installation hat, überspringt die Schritte 1–6 und verwendet [Update und Rollback](#8-update-und-rollback). Nicht erneut installieren oder vorhandene Audio-Konfigurationen überschreiben. Die vollständige Neuinstallation auf einer leeren SD-Karte ist als Referenzanleitung ausgearbeitet, aber noch nicht von Anfang bis Ende auf einem zweiten Pi getestet.

## 1. Raspberry Pi OS vorbereiten

1. [Raspberry Pi Imager](https://www.raspberrypi.com/software/) öffnen und Raspberry Pi OS Lite (64-bit) auswählen.
2. Ziel-SD-Karte sorgfältig prüfen – das Beschreiben löscht deren vorhandenen Inhalt.
3. Im Imager Hostname (z. B. `sony-hifi`), Benutzer, Zeitzone, WLAN und SSH konfigurieren. SSH-Schlüssel bevorzugen. Keinen Netz-Zugriff von außen freigeben.
4. Pi booten, im eigenen LAN per SSH verbinden:

```bash
ssh DEIN_BENUTZER@sony-hifi.local
sudo apt update
sudo apt upgrade
sudo reboot
```

Danach neu verbinden. Prüfen:

```bash
cat /etc/os-release
timedatectl
aplay -l
```

Der 3,5-mm-Ausgang sollte bei diesem Modell als `Headphones` erscheinen. Falls nicht, `sudo apt install alsa-utils` und in `/boot/firmware/config.txt` den bestehenden Audioparameter kontrollieren (`dtparam=audio=on`, danach Neustart). Bei anderen DACs müssen die ALSA-Gerätenamen in den Konfigurationen angepasst werden; der frische Installer verwendet den Pi-4-Kopfhörerausgang.

Pi per 3,5-mm-Stereo-auf-Cinch-Kabel mit dem Audio-Eingang der Anlage verbinden und den Eingang wählen. Lautstärke zunächst niedrig einstellen. Kein Lautsprecher-Ausgang an den Pi anschließen.

## 2. Home Assistant: MQTT vorbereiten

1. Bei HA OS: Einstellungen → Apps (früher Add-ons) → App-Store → **Mosquitto broker** installieren und starten. Automatischen Start aktivieren.
2. Einstellungen → Personen → Benutzer: einen separaten Nicht-Administrator für MQTT anlegen, z. B. `sony-hifi` (ggf. erweiterte Funktionen aktivieren). Alternativ lokale Broker-Logins gemäß der Mosquitto-App-Dokumentation einrichten.
3. Einstellungen → Geräte & Dienste → MQTT hinzufügen/konfigurieren. Bestehende MQTT-Integration nicht erneut einrichten.
4. Broker-IP im privaten LAN und Port notieren, Standard ohne TLS ist 1883. Zugangsdaten bleiben lokal. Keine MQTT-Ports ins Internet freigeben. Für segmentierte Netze gezielt nur erforderliche Verbindungen erlauben; für AirPlay mDNS/Multicast und PTP-Verkehr berücksichtigen.
5. Bei eigenen ACLs dem Pi das Schreiben/Lesen der benötigten `sony-hifi/#`-Topics und das Schreiben der eigenen Discovery-Topics unter `homeassistant/+/sony_gp7/+/config` ermöglichen; Home Assistant muss Statusdaten lesen und Befehle auf `sony-hifi/airplay/remote`, `sony-hifi/bluetooth/pairing/set` sowie `sony-hifi/bluetooth/media/set` und `sony-hifi/bluetooth/devices/set` senden können. Bei benutzerdefiniertem Basistopic ändern sich die Discovery-IDs.

Offizielle Anleitung: [MQTT-Integration](https://www.home-assistant.io/integrations/mqtt/).

## 3. Pi: Pakete und Projekt beziehen

```bash
sudo apt install --no-install-recommends \
  git curl alsa-utils iw bluez bluez-alsa-utils \
  python3-dbus python3-gi python3-paho-mqtt mosquitto-clients \
  build-essential autoconf automake libtool pkg-config xmltoman \
  libpopt-dev libconfig-dev libasound2-dev avahi-daemon libavahi-client-dev \
  libssl-dev libsoxr-dev libplist-dev libsodium-dev uuid-dev libgcrypt-dev \
  xxd libplist-utils libavutil-dev libavcodec-dev libavformat-dev libmosquitto-dev

# Erst prüfen: insbesondere bei systemd aus Backports darf nichts Wichtiges entfernt werden.
apt install --dry-run --no-install-recommends systemd-dev
# Nur wenn die Simulation unbedenklich ist:
sudo apt install --no-install-recommends systemd-dev
```

Das Projekt von GitHub beziehen. Auf der [Release-Seite](https://github.com/rr-cube/sony-hifi/releases) eine veröffentlichte Version wählen, z. B. v0.5.0 nach Veröffentlichung:

```bash
git clone https://github.com/rr-cube/sony-hifi.git ~/sony-hifi-project
cd ~/sony-hifi-project
git checkout --detach v0.5.0
```

Falls ein Release wegen GitHub Actions noch nicht existiert, nur eine explizit mitgeteilte geprüfte Commit-SHA anstelle des Tags auschecken. Nicht blind `main` als stabile Version behandeln. Automatisch erstellte Releases enthalten ein Pi-Quellarchiv mit SHA-256-Prüfsumme; bei manuellen Releases siehe [Release-Anleitung](RELEASING.md).

```bash
sudo /usr/bin/python3 pi/install.py configure
```

Host/IP, Port, dedizierten MQTT-Benutzer und Passwort eingeben (Passwort wird nicht angezeigt). Standard-Topic `sony-hifi`, Discovery-Präfix `homeassistant` beibehalten. Die Datei `/etc/sony-hifi-mqtt.conf` wird nur neu erstellt, wenn sie nicht bereits existiert; sie ist nur für root lesbar. Nicht in Git einchecken.

## 4. AirPlay 2 (NQPTP + Shairport Sync)

Das Projekt installiert Drittsoftware bewusst nicht automatisch. Die folgenden Schritte beziehen sich auf einen **frischen** Pi. Bei einer bestehenden Installation niemals ungeprüft über die laufenden Dienste installieren. Prüfe vor dem Build die Hinweise der Upstream-Projekte.

```bash
cd ~
git clone https://github.com/mikebrady/nqptp.git
cd nqptp
git checkout --detach ab8fb67483411640fd7f1e193889482f2421c37c
autoreconf -fi
./configure --with-systemd-startup && make -j2 && sudo make install
sudo systemctl daemon-reload
sudo systemctl enable --now nqptp

cd ~
git clone https://github.com/mikebrady/shairport-sync.git
cd shairport-sync
# Referenzrevision aus der funktionierenden Sony-CMT-GP7-Installation:
git checkout --detach a3d52b80aa6aad8f51626781fc584bf2823d8d2d
autoreconf -fi
./configure --sysconfdir=/etc --with-alsa --with-soxr --with-avahi \
  --with-ssl=openssl --with-systemd-startup --with-airplay-2 \
  --with-metadata --with-mqtt-client && make -j2 && sudo make install
shairport-sync -V
```

Die Ausgabe muss AirPlay2, ALSA, metadata und mqtt enthalten. Bei Fehlern nicht mit unvollständigem Build fortfahren. Die NQPTP-Version 1.2.9 ist hier gepinnt; die Kombination muss auf einem frischen Pi noch verifiziert werden.

```bash
sudo systemctl daemon-reload
sudo nano /etc/shairport-sync.conf
```

Die **vorhandenen** Abschnitte anpassen (nicht doppelt hinzufügen). Die Angaben sind Beispiele – Host, Benutzer, Passwort bzw. Basistopic durch eigene Werte ersetzen:

```text
general =
{
    name = "Sony CMT-GP7 - AirPlay";
    output_backend = "alsa";
};
alsa =
{
    output_device = "plughw:CARD=Headphones,DEV=0";
};
metadata =
{
    enabled = "yes";
    include_cover_art = "yes";
};
mqtt =
{
    enabled = "yes";
    hostname = "DEIN_MQTT_BROKER";
    port = 1883;
    username = "sony-hifi";
    password = "DEIN_MQTT_PASSWORT";
    topic = "sony-hifi/airplay";
    publish_parsed = "yes";
    publish_cover = "yes";
    publish_raw = "no";
    publish_retain = "no";
    enable_remote = "yes";
    enable_autodiscovery = "no";
};
```

Sonderzeichen wie Anführungszeichen und Backslashes in Passworten müssen korrekt als libconfig-String escaped werden. Datei vor unbefugtem Zugriff schützen, ohne dem (von Upstream angelegten) Dienstbenutzer das Lesen zu verwehren:

```bash
sudo chown root:shairport-sync /etc/shairport-sync.conf
sudo chmod 640 /etc/shairport-sync.conf
sudo systemctl enable --now avahi-daemon nqptp shairport-sync
systemctl status shairport-sync nqptp --no-pager
```

Im iPhone den AirPlay-Empfänger wählen und Audio testen. Bei leerem Ton zuerst Audio-Ausgabe, Verkabelung und Eingang prüfen. Bei Fehlern `journalctl -u shairport-sync -n 40 --no-pager` benutzen, keine Passwörter posten.

Upstream: [Shairport Sync BUILD](https://github.com/mikebrady/shairport-sync/blob/a3d52b80aa6aad8f51626781fc584bf2823d8d2d/BUILD.md), [MQTT](https://github.com/mikebrady/shairport-sync/blob/a3d52b80aa6aad8f51626781fc584bf2823d8d2d/MQTT.md), [NQPTP](https://github.com/mikebrady/nqptp/tree/1.2.9). Auf Sicherheitsupdates der Upstream-Projekte achten; bewusst und nach Backup aktualisieren.

## 5. Bluetooth-Audio

Auf dem frischen Lite-System darf kein zweiter Desktop-Audioserver mit BlueALSA um das A2DP-Profil konkurrieren.

```bash
bluealsa --version
sudo systemctl enable --now bluetooth
sudo systemctl edit bluealsa.service
```

In den Override-Bereich einfügen (nicht die Herstellerdatei bearbeiten):

```ini
[Service]
ExecStart=
ExecStart=/usr/bin/bluealsa -S --keep-alive=5 -p a2dp-sink
```

Speichern und ausführen:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now bluealsa
sudo systemctl restart bluealsa
sudo bluetoothctl power on
sudo bluetoothctl system-alias "Sony CMT-GP7 - Bluetooth"
sudo bluetoothctl discoverable off
sudo bluetoothctl pairable off
bluetoothctl show
```

Nur A2DP-Sink sollte für Audio bereitstehen. Für den frischen Installer wird BlueALSA 4.3.1 vorausgesetzt (Debian Trixie-Paket). Nicht neben einer bestehenden PipeWire/PulseAudio-Konfiguration blind aktivieren.

## 6. Projekt-Dienste installieren

```bash
cd ~/sony-hifi-project
sudo /usr/bin/python3 pi/install.py install --fresh --dry-run
sudo /usr/bin/python3 pi/install.py install --fresh
sudo /usr/bin/python3 pi/install.py status
```

`--fresh` installiert den Base-Controller, BlueZ-Agent, den Audio-Playback-Service, `sony-bt` sowie Bluetooth-, Diagnose- und Geräteverwaltungs-Bridge. Es verweigert die Übernahme eines bestehenden Controllers. NQPTP, Shairport, Avahi, BlueALSA und Bluetooth müssen vorher aktiv sein. Der Statusbefehl sollte alle elf Dienste als aktiv anzeigen. Der Installer prüft Payload-Checksummen und legt vor jeder Änderung ein lokales Backup der verwalteten Dateien und Service-Zustände an.

```bash
sudo sony-bt pair
```

Innerhalb von 180 Sekunden am iPhone in den Bluetooth-Einstellungen verbinden. In diesem bewusst geöffneten Fenster wird Just Works-Pairing eingesetzt; nur in vertrauenswürdiger Umgebung öffnen. Nach Kopplung bzw. Zeitablauf nicht mehr sichtbar/koppelbar. Bei Bedarf `sudo sony-bt stop`. Gekoppelte Geräte werden nicht durch spätere Updates gelöscht.

## 7. Home Assistant: Sony HiFi hinzufügen

1. Einstellungen → Marketplace → Aus Link hinzufügen.
2. URL `https://github.com/rr-cube/sony-hifi` als **Integration** hinzufügen.
3. Gewünschte veröffentlichte Version installieren (oder die ausdrücklich freigegebene Revision). Home Assistant neu starten.
4. Einstellungen → Geräte & Dienste → Integration hinzufügen → Sony HiFi.
5. MQTT-Basistopic `sony-hifi` (oder das tatsächlich konfigurierte Topic).
6. Das Gerät Sony CMT-GP7 öffnen. Player, Bluetooth-Kopplungsschalter, sechs native Diagnosesensoren und die neue Geräteverwaltung sollten erscheinen.

Test: AirPlay und Bluetooth nacheinander starten, Titel und Status vergleichen, Play/Pause, vorher/nächster Titel und Lautstärke bei niedriger Lautstärke testen. Bluetooth trennen. Beide Quellen erneut wechseln. Diagnosewerte und Dienststatus prüfen. Abschließend den Pi neu starten und `sudo /usr/bin/python3 pi/install.py status` ausführen. Die physische Anlage lässt sich ohne IR-Hardware noch nicht fernsteuern; die automatische Quellenwahl betrifft nur den Media Player.

### Bluetooth-Geräte verwalten (ab v0.5.0)

- Im Gerät **Sony CMT-GP7** den Kopplungsschalter aktivieren. „Kopplung Restzeit“ zeigt die verbleibenden Sekunden (bei unbekanntem Timer: unbekannt).
- „Verbundene Bluetooth-Geräte“ zeigt Namen; „Gekoppelte Bluetooth-Geräte“ zeigt die Anzahl sowie die Geräteliste in den Attributen.
- Bei „Bluetooth-Gerät auswählen“ das gewünschte Gerät per Namen auswählen. Gleiche Namen erhalten einen ID-Zusatz.
- „Gerät trennen“ beendet nur die Verbindung. Das Gerät bleibt gekoppelt und kann sich erneut verbinden; manche Telefone verbinden sich automatisch.
- Zum Vergessen „Gerät entfernen vorbereiten“ drücken. Erst danach wird „Entfernen bestätigen“ für maximal 20 Sekunden verfügbar. „Entfernen abbrechen“, eine neue Auswahl oder Zeitablauf verhindert eine Bestätigung über diese Auswahl. Nach endgültiger Entfernung muss das Telefon erneut gekoppelt werden (ggf. zuerst in den Bluetooth-Einstellungen vergessen).
- Die Geräteverwaltung verwendet `sony-hifi/bluetooth/devices/state`, `/availability` und `/set`. Bei MQTT-ACLs muss der Pi Status schreiben und Befehle lesen können, HA umgekehrt. Nur vertrauenswürdigen MQTT-Clients Schreibzugang zum Befehls-Topic geben: die Bestätigung schützt vor Bedienfehlern, nicht vor einem böswilligen berechtigten Client.
- Zum Testen zuerst vorbereiten/abbrechen und Zeitablauf prüfen; nur ein entbehrliches Testgerät wirklich entfernen. Wenn der Dienst ausfällt, sind die Entitäten spätestens nach 45 Sekunden nicht verfügbar. Die Audio-Dienste sind davon unabhängig.

## 8. Update und Rollback

Beim existierenden, funktionierenden Pi **kein** `--fresh` verwenden. Der Installer verwaltet bei normalen Updates lediglich die drei Projekt-Bridges, nicht alte Base-Skripte, BlueALSA, Shairport, NQPTP, MQTT-Konfiguration oder gepaarte Geräte. Neue Bridge-Programme werden in `/usr/local/lib/sony-hifi` (root-geschützt) installiert. Alte Skripte und Konfiguration in `/opt/sony-hifi` bleiben unberührt.

```bash
cd ~/sony-hifi-project
git fetch --tags
git checkout --detach v0.5.0  # oder ausdrücklich geprüfte Commit-SHA
sudo /usr/bin/python3 pi/install.py update --dry-run
sudo /usr/bin/python3 pi/install.py update
sudo /usr/bin/python3 pi/install.py status
```

Beim Upgrade von v0.4.0 wird der neue Dienst `sony-hifi-bt-devices.service` ergänzt; ein Rollback entfernt ihn wieder. Wenn die bisherigen Projekt-Bridges noch fehlen, statt `update` den Befehl `install` **ohne** `--fresh` verwenden. Ein maskierter oder leerer Dienst wird nicht stillschweigend übergangen. Zuerst klären, warum er maskiert wurde, und nur bei Absicht ausdrücklich unmaskieren (`sudo systemctl unmask <dienst>`).

Die verwalteten Dienste werden kurz gestoppt und wieder gestartet; Audio-Dienste selbst werden bei einem normalen Update nicht neugestartet. Die Installer-Prüfung bestätigt nur systemd-Aktivität, nicht MQTT-Daten oder tatsächlichen Ton. Im Fehlerfall versucht der Installer automatisch, die vorherigen Dateien und aktiven/aktivierten Dienste wiederherzustellen. Ein manuelles Rollback (auch nach unterbrochenem Update):

```bash
sudo /usr/bin/python3 pi/install.py rollback
sudo /usr/bin/python3 pi/install.py status
```

Backups liegen owner-only unter `/var/lib/sony-hifi-installer/backups`. Bei einem fehlgeschlagenen Recovery zuerst das dort vermerkte Backup und die Fehlermeldung prüfen, nicht von Hand Einträge löschen. Bei einer frischen Erstinstallation entfernt Rollback nur die gerade installierten Projektdateien/Dienste; die vorgelagerten Pakete, MQTT-Konfiguration und Upstream-Programme bleiben bestehen. Der normale Installer nimmt keine OS-Updates vor.

Home Assistant separat im Marketplace auf eine ältere Revision/Release zurücksetzen und neu starten, falls nötig. HA wird vom Pi-Installer nicht verändert. Vor Produktiv-Updates HA-Backup und SD-Karten-Backup erstellen. Das Rollback der Pi-Bridges ist kein vollständiges System-Backup.

## 9. Namen auf dem iPhone unterscheiden

Bluetooth und AirPlay sind zwei separate Funkprotokolle; HA zeigt trotzdem eine einzige Player-Entität. Bei einem vorhandenen Pi nur in einer Wiedergabepause umbenennen:

- AirPlay: `sudo nano /etc/shairport-sync.conf`, im vorhandenen `general`-Block nur `name = "Sony CMT-GP7 - AirPlay";` ändern. Das MQTT-Topic muss `sony-hifi/airplay` bleiben. Danach `sudo systemctl restart shairport-sync`.
- Bluetooth: `sudo bluetoothctl system-alias "Sony CMT-GP7 - Bluetooth"`. iOS kann den bisherigen Namen zwischenspeichern. Erst neu verbinden, notfalls am iPhone umbenennen; entkoppeln nur wenn wirklich nötig.
- Das generische AirPlay-Lautsprecher-Symbol wird vom iOS-Frontend bestimmt. Die getestete Shairport-Version bietet keine dokumentierte Einstellung für ein eigenes AirPlay-Icon; keine Apple-Geräteidentität vortäuschen. Das eigene Marketplace-Icon ist davon getrennt.

## 10. Fehlersuche

```bash
sudo /usr/bin/python3 pi/install.py status
sudo journalctl -u sony-hifi-controller -n 40 --no-pager
sudo journalctl -u sony-hifi-bt-bridge -n 40 --no-pager
sudo journalctl -u sony-hifi-diagnostics -n 40 --no-pager
sudo journalctl -u sony-hifi-bt-devices -n 40 --no-pager
timedatectl
aplay -l
bluetoothctl show
```

In der HA-MQTT-Integration Nachrichten auf `sony-hifi/diagnostics/#` sowie `sony-hifi/bluetooth/media/#` und `sony-hifi/bluetooth/devices/#` belauschen. Diagnosedaten kommen innerhalb von 30 Sekunden, und bei fehlendem Heartbeat werden sie nach höchstens 90 Sekunden ungültig. Keine Zugangsdaten in Issues/Screenshots teilen.

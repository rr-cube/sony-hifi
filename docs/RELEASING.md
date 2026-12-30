# Releases ohne GitHub Actions

Die GitHub-Release-Workflow-Jobs können auf einen Hosted Runner warten. Solange der Job in der Warteschlange ist, existiert noch kein Release. Für eine manuelle Veröffentlichung auf einem eigenen Rechner mit authentifizierter GitHub CLI:

1. Die **genaue getestete Revision** auschecken, nicht einfach den aktuellen `main`.
2. Lokale Tests und Prüfsummen ausführen.
3. Tag passend zur Manifest-Version und Release-Archiv aus genau diesem Commit erstellen. Existierende Tags nicht verschieben.

Beispiel für den auf dem ursprünglichen Raspberry Pi getesteten Stand 0.4.0:

```bash
git fetch origin --tags
git checkout --detach ad53ffc1e45bd37414b9b176353326775212cdb6
python3 -m unittest discover -s tests -v
python3 -m compileall -q custom_components pi
(cd pi && sha256sum -c SHA256SUMS)
```

Danach, auf demselben Checkout:

```bash
git archive --format=tar.gz --prefix=sony-hifi-v0.4.0/ \
  --output=sony-hifi-pi-v0.4.0.tar.gz HEAD pi docs ROADMAP.md README.md CHANGELOG.md LICENSE
sha256sum sony-hifi-pi-v0.4.0.tar.gz > sony-hifi-pi-v0.4.0.tar.gz.sha256
gh release create v0.4.0 sony-hifi-pi-v0.4.0.tar.gz sony-hifi-pi-v0.4.0.tar.gz.sha256 \
  --repo rr-cube/sony-hifi \
  --target ad53ffc1e45bd37414b9b176353326775212cdb6 \
  --title "Sony HiFi v0.4.0" \
  --notes "Installer, Update, Rollback, Anleitung, Hardware-Roadmap, Marketplace-Icon und getrennte Anzeigenamen. Update, Rollback und fünf Abnahmetests live auf Pi 4 bestanden. Fresh-Install noch nicht live getestet."
```

Nur ausführen, wenn Tag und Release noch nicht existieren. Falls ein Tag existiert, erst den Commit prüfen; einen falschen Tag nicht überschreiben. Alternativ auf der [Release-Seite](https://github.com/rr-cube/sony-hifi/releases/new) das Release mit dem exakten Commit als Target erstellen und die beiden Archive anhängen. Vorhandene Releases nicht erneut publizieren. Sobald ein neueres stabiles Release existiert, ältere Releases nicht als Latest markieren.

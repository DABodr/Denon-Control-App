# Denon Control App

Télécommande web du tuner DAB/FM de l'ampli Denon AVR-X2800H, utilisable sur iPhone et sur Windows depuis le réseau local.

Un petit serveur Python, sur une machine du réseau, garde une connexion au port `23` de l'ampli et sert la page. Toutes les pages ouvertes reçoivent l'état en direct, y compris les actions faites à la télécommande.

## Installer une version publiée

Les releases GitHub fournissent trois fichiers :

- `denon-control_<version>_amd64.deb` : Linux PC. `sudo apt install ./denon-control_<version>_amd64.deb`
- `denon-control_<version>_arm64.deb` : Raspberry Pi 64 bits. `sudo apt install ./denon-control_<version>_arm64.deb`
- `DenonControl-<version>-windows-x64.zip` : Windows, portable. Décompresser, puis double-cliquer sur « Denon Control.bat ».

Le paquet `.deb` installe l'app dans `/opt/denon-control` et un service systemd `denon-control` (utilisateur dynamique, données dans `/var/lib/denon-control`). Réglages du service : `/etc/default/denon-control` (port, adresse de l'ampli). Sous Windows, les données sont dans `%LOCALAPPDATA%\DenonControl`.

Au premier lancement, ouvrir la page, puis Réglages → Ampli → Rechercher : l'app trouve les amplis Denon et Marantz du réseau (SSDP).

## Publier une version

1. Changer `VERSION` dans `server/version.py`.
2. Construire et vérifier localement : `packaging/build.sh` (fichiers dans `dist/`).
3. Commiter, puis pousser une étiquette : `git tag v<version> && git push origin v<version>`. Le workflow `.github/workflows/release.yml` construit les trois fichiers et publie la release.

## Lancer

```
python3 server/app.py                      # page sur le port 8095, ampli réglé dans la page
python3 server/app.py --denon 192.168.1.156 --port 8095 --open
```

Puis ouvrir `http://<adresse du serveur>:8095/`. Sur iPhone, « Partager » puis « Sur l'écran d'accueil » l'installe comme une app.

Aucune dépendance hors de la bibliothèque standard (Python 3.9 ou plus).

Service permanent (démarrage automatique). Installé sur le Pi comme service utilisateur, sans root : le mode « linger » du compte le démarre au boot, sans session ouverte.

```
cp deploy/denon-control.user.service ~/.config/systemd/user/denon-control.service
systemctl --user daemon-reload
systemctl --user enable --now denon-control
systemctl --user status denon-control       # état ; restart pour relancer après une mise à jour
```

Si `loginctl show-user $USER -p Linger` ne répond pas `Linger=yes`, activer le mode avec `sudo loginctl enable-linger $USER`. Une variante en service système est dans `deploy/denon-control.service` (à copier dans `/etc/systemd/system/`, avec sudo).

## Ce que fait la page

- État de l'ampli, source (Tuner / TV), allumage et extinction de la zone principale (`ZMON` / `ZMOFF`).
- Station en cours : nom, multiplex, canal, genre, qualité de réception, état du calage (« Recherche… » tant que la station n'est pas calée, les valeurs provisoires sont masquées).
- Station précédente et suivante (les clics sont mis en file, un `TFANUP` à la fois), présélection précédente et suivante.
- Volume (curseur et pas de 0,5 dB) avec un plafond réglable, sourdine.
- Favoris propres à l'app, triables et renommables, partagés entre tous les appareils (présélections DAB et fréquences FM).
- Présélections avec leur vrai nom, appris à chaque rappel (les noms renvoyés par l'ampli ne sont pas fiables).
- Catalogue des services DAB, avec l'option « actifs seulement », mis à jour à chaque station calée. Chaque service se joue d'un clic : directement s'il est en présélection, sinon en partant de la présélection la plus proche puis pas à pas, d'après l'ordre réel des services relevé dans l'ampli (`data/dab_order.json`).
- FM : fréquence directe, recherche ou pas de 50 kHz, liste des stations reçues.
- Réglages audio de la source : Dynamic Volume, Dynamic EQ, Restorer.
- Maintien en éveil : sur le tuner, l'app empêche la mise en veille automatique (15 min) pendant une durée réglable après la dernière action.

Un clic sur une station depuis la TV passe d'abord sur le tuner. L'app n'allume jamais l'ampli d'elle-même, car l'allumage règle le volume à -50 dB.

## Fichiers

- `server/denon.py` : connexion à l'ampli, analyse des lignes reçues, règles de calage, file des clics.
- `server/app.py` : serveur HTTP, flux d'état (`/api/events`), actions (`/api/action`), stockage.
- `web/` : la page (style repris de DABcast).
- `data/seed.json` : présélections, catalogue DAB et stations FM relevés lors des essais (généré par `tools/seed_from_codex.py` depuis `CODEX.md`).
- `data/dab_order.json` : ordre réel des services DAB dans l'ampli, extrait des parcours de `data/walks/` par `tools/order_from_walks.py`.
- `data/store.json` : données de l'app (favoris, catalogue à jour, réglages), créé au premier lancement, non versionné.
- `tools/fake_denon.py` : simulateur de l'ampli pour développer sans le toucher (`python3 tools/fake_denon.py`, puis `python3 server/app.py --denon 127.0.0.1:2323`).

Les notes détaillées sur le protocole et les essais sont dans [CODEX.md](CODEX.md).

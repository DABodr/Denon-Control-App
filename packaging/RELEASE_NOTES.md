Télécommande web du tuner DAB/FM des amplis Denon (et Marantz), pour iPhone, Android et PC.

## Téléchargements

| Fichier | Pour |
| --- | --- |
| `denon-control_*_amd64.deb` | Linux PC (Debian, Ubuntu, Mint…) |
| `denon-control_*_arm64.deb` | Raspberry Pi 4 / 5 et autres cartes ARM 64 bits (Raspberry Pi OS 64 bits) |
| `DenonControl-*-windows-x64.zip` | Windows 10 / 11, version portable (Python inclus) |

## Installation

**Linux / Raspberry Pi** :

```
sudo apt install ./denon-control_*_arm64.deb     # ou _amd64
```

Le service `denon-control` démarre aussitôt. Ouvrez `http://<adresse de la machine>:8095/`, puis Réglages → Ampli → Rechercher. Port et adresse de l'ampli : `/etc/default/denon-control`.

**Windows** : décompressez le zip, double-cliquez sur « Denon Control.bat » et autorisez l'accès aux réseaux privés. La page s'ouvre dans le navigateur.

## Fonctions

- Station en cours avec multiplex, canal et qualité ; « Recherche… » pendant le calage.
- Présélections avec leur vrai nom, catalogue des services DAB avec filtre « actifs seulement », chaque service jouable d'un clic, même hors présélection.
- Favoris communs à tous les appareils, FM (fréquence directe, recherche, pas à pas), volume avec plafond, sourdine.
- Détection d'une recherche DAB faite à la télécommande et actualisation automatique de la liste.
- Maintien en éveil de l'ampli pendant l'écoute du tuner (réglable).

Testé sur Denon AVR-X2800H.

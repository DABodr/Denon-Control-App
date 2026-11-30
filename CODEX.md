# Notes de reprise du projet Denon Control App

## Objectif

Créer une interface web locale pour le tuner FM/DAB+ du Denon AVR‑X2800H DAB, utilisable sur iPhone et Windows. La priorité est de changer de station en un clic et d’afficher le multiplex et les informations de réception. L’app doit aussi pouvoir gérer ses propres favoris et utiliser les présélections du Denon.

## Appareil et réseau

- Ampli Denon AVR‑X2800H, variante FM/DAB. Le modèle a été confirmé par sa fiche UPnP.
- Dernière adresse observée sur le réseau local `192.168.1.156`. Prévoir une adresse configurable ou la redécouverte de l’appareil si le bail DHCP change.
- La découverte SSDP avec `M-SEARCH` sur `239.255.255.250:1900` a trouvé une annonce `Denon-Heos`. La fiche annoncée était accessible à `http://192.168.1.156:60006/upnp/desc/aios_device/aios_device.xml` et indiquait `modelName = Denon AVR-X2800H`.
- Le protocole AVR sur TCP `23` a répondu pendant la veille. Le manuel indique que **Réseau → Commande réseau → Toujours actif** maintient la communication réseau en veille. [Manuel Denon sur la commande réseau](https://manuals.denon.com/AVRX2800H/EU/FR/HJWMSYmehwmguq.php)
- Sur cet appareil, `GET /` sur le port HTTP `80` a renvoyé une redirection vers le port `11080`, où l’interface intégrée répondait. Une recherche de commandes tuner et de noms d’API dans son script principal n’a révélé aucun accès à la liste DAB. Le manuel décrit aussi l’accès Web via HTTPS `10443`. [Manuel Denon sur le contrôle Web](https://manuals.denon.com/AVRX2800H/EU/FR/pdf/AVRX2800H_EU_FR.pdf#page=159)

## Protocole AVR

Ouvrir une connexion TCP au port `23`. Envoyer les commandes en ASCII et les terminer par un retour chariot `\r` (`0x0D`). Délimiter les lignes reçues par `\r`. Les événements spontanés peuvent arriver entre les réponses et une requête peut renvoyer plusieurs lignes. Associer les lignes à l’état correspondant à partir de leur préfixe. La spécification demande au moins 50 ms entre commandes et au moins 1 seconde après `PWON` avant la commande suivante. [Spécification Denon, transport et format](https://allonis.com/media/kunena/attachments/814/DenonFY23-CY2022_AVR_PROTOCOL_V0221.pdf#page=2)

### Requêtes vérifiées sur l’ampli en veille

| Commande | Fonction | Réponse observée |
| --- | --- | --- |
| `PW?` | Alimentation de l’ampli | `PWSTANDBY` |
| `ZM?` | Alimentation de la zone principale | `ZMOFF` |
| `SI?` | Source de la zone principale | `SITV`, puis plusieurs événements distincts |
| `TMAN?` | Bande du tuner | `TMANDAB`, suivi des champs DAB |
| `DA ?` | Métadonnées de la station DAB courante | Champs ci-dessous |
| `DAODR ?` | Ordre de navigation des stations | `DAODR ALP` (alphabétique) |
| `DADRC ?` | Compression de la dynamique DAB | `DADRC OFF` |
| `TPAN?` | Présélection active | `TPANOFF` |

| Préfixe de `DA ?` | Champ | Valeur observée en veille |
| --- | --- | --- |
| `DASTN` | Nom long de la station | Vide, complété par des espaces |
| `DAPTY` | Genre du programme | `None` |
| `DAENL` | Nom du multiplex | Vide, complété par des espaces |
| `DAFRQ` | Fréquence | Vide |
| `DAQUA` | Qualité de réception | `100` en veille, valeur à interpréter après un essai en réception |
| `DAINF` | Informations audio | Vide |

Les essais étaient en lecture seule. La valeur `TPANOFF` décrit la présélection active pendant l’essai. Elle ne donne pas le contenu des mémoires.

### Commandes documentées à valider en réception

| Commande | Fonction |
| --- | --- |
| `PWON` / `PWSTANDBY` | Allumer ou mettre l’ampli en veille |
| `SITUNER` | Sélectionner la source Tuner |
| `TMANDAB` / `TMANFM` | Sélectionner la bande DAB ou FM |
| `TFANUP` / `TFANDOWN` | Passer à la station suivante ou précédente |
| `TPAN01` à `TPAN56` | Rappeler une présélection par numéro, selon la plage documentée |
| `DAODR ALP` / `DAODR MLT` | Trier les stations par ordre alphabétique ou par multiplex |

La syntaxe ci-dessus vient du tableau des commandes du PDF. Les espaces de `DA ?`, `DAODR ?` et `DADRC ?` ont été confirmés sur l’ampli. [Spécification Denon, commandes du tuner](https://allonis.com/media/kunena/attachments/814/DenonFY23-CY2022_AVR_PROTOCOL_V0221.pdf#page=8)

## Suite des essais et première version

1. Allumer l’ampli sur **Tuner → DAB**, puis capturer la réponse de `DA ?` sur une station audible. Relever les formats réels de la fréquence, de la qualité et des informations audio. [Manuel Denon sur l’écoute DAB](https://manuals.denon.com/AVRX2800H/EU/fr/ZHOBSYafpgmimi.php)
2. Vérifier les événements reçus lors d’un changement de station et l’effet d’un rappel de présélection connue. Le manuel distingue la liste des services issue de la recherche DAB et les présélections FM/DAB. [Manuel Denon sur le tuner](https://manuals.denon.com/AVRX2800H/EU/fr/ZHOBSYtabkmgxx.php)
3. Chercher un moyen de lire la liste complète des services et des présélections. Le protocole AVR consulté documente l’état de la station courante et la navigation, sans exposer de commande de liste identifiée. Si cette piste reste fermée, vérifier la possibilité de constituer un catalogue en parcourant les services déjà reçus, ce qui change temporairement la station écoutée. Convenir de cet essai avant de le lancer. Garder la recherche automatique et l’écriture des présélections pour des actions explicites.
4. Prévoir un petit serveur sur une machine du réseau local, qui dialogue avec le Denon en TCP et sert la page web à l’iPhone et à Windows. Commencer par l’état de l’ampli, la station courante, le multiplex et les boutons précédent et suivant. Ajouter les raccourcis vers les présélections validées et stocker les favoris de l’app localement. Afficher l’état de veille et les champs réellement disponibles.

Le port `1255` correspond à une interface HEOS distincte dans la documentation Denon. Aucun essai HEOS n’a été réalisé et son intérêt pour le tuner intégré reste à établir. [Spécification HEOS de Denon](https://assets.denon.com/documentmaster/us/heos_cli_protocolspecification-version.pdf#page=5)

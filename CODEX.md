# Notes de reprise du projet Denon Control App

## Objectif

Créer une interface web locale pour le tuner FM/DAB+ du Denon AVR‑X2800H DAB, utilisable sur iPhone et Windows. La priorité est de changer de station en un clic et d’afficher le multiplex et les informations de réception. L’app doit aussi pouvoir gérer ses propres favoris et utiliser les présélections du Denon.

## Appareil et réseau

- Ampli Denon AVR‑X2800H, variante FM/DAB. Le modèle a été confirmé par sa fiche UPnP.
- Dernière adresse observée sur le réseau local `192.168.1.156`. Prévoir une adresse configurable ou la redécouverte de l’appareil si le bail DHCP change.
- La découverte SSDP avec `M-SEARCH` sur `239.255.255.250:1900` a trouvé une annonce `Denon-Heos`. La fiche annoncée était accessible à `http://192.168.1.156:60006/upnp/desc/aios_device/aios_device.xml` et indiquait `modelName = Denon AVR-X2800H`.
- Le protocole AVR sur TCP `23` a répondu pendant la veille. Le manuel indique que **Réseau → Commande réseau → Toujours actif** maintient la communication réseau en veille. [Manuel Denon sur la commande réseau](https://manuals.denon.com/AVRX2800H/EU/FR/HJWMSYmehwmguq.php)
- Sur cet appareil, `GET /` sur le port HTTP `80` a renvoyé une redirection vers le port `11080`, où l’interface intégrée répondait. Une recherche de commandes tuner et de noms d’API dans son script principal n’a révélé aucun accès à la liste DAB. Le manuel décrit aussi l’accès Web via HTTPS `10443`. [Manuel Denon sur le contrôle Web](https://manuals.denon.com/AVRX2800H/EU/FR/pdf/AVRX2800H_EU_FR.pdf#page=159) Le 30/11/2026, ce port `10443` était fermé sur l’appareil. L’interface Web répond sur `11080`.
- Ports ouverts relevés le 30/11/2026 : `23`, `80`, `8080`, `11080`, `60006`, `1255`.
- Firmware relevé avec `SSINFFRM ?` : `AVR 3400-1000-9071-9731`, `DTS 3.90.50.82`. Le noter à chaque série d’essais, car le comportement du protocole peut changer d’une version à l’autre.
- Les Denon n’acceptent en général qu’un seul client à la fois sur le port `23`. À vérifier sur cet appareil. Si une autre application (Home Assistant, domotique) y est déjà connectée, il y aura conflit. Le serveur doit donc gérer la perte de connexion et se reconnecter.

### API HTTP sur le port `8080`

Ce port n’est pas décrit dans les documents consultés. C’est l’API utilisée par l’application Denon.

| Requête | Résultat |
| --- | --- |
| `GET /goform/Deviceinfo.xml` | Fiche complète : modèle, 2 zones, sources et capacités. Le bloc `TunerOperation` annonce `MaxPresets = 56`, les bandes `FM` et `DAB`, les modes `AUTO` et `MANUAL`, et les fonctions `GetPresetList`, `PresetCall`, `PresetUpDown`, `TuneUpDown`, `FreqDirect`, `SetPresetMemory`, `SetAutoPreset`, `SetPresetSkip`, `SetPresetName` |
| `GET /goform/formMainZone_MainZoneXmlStatusLite.xml` | Alimentation, source, volume (`-21.5`) et sourdine de la zone principale |
| `GET /goform/formTuner_TunerXml.xml`, `formTuner_PresetXml.xml`, `formTuner_HdXml.xml` | `403 Forbidden` |
| `POST /goform/AppCommand.xml` et `AppCommand0300.xml` (`GetAllZonePowerStatus`, `GetTunerStatus`, `GetPresetList`, `GetTunerInfo`) | `<rx></rx>` vide avec la syntaxe essayée |

Aucune commande exposant la liste des services DAB n’apparaît dans `Deviceinfo.xml`. Le port `23` reste la voie principale pour le tuner. Le port `8080` peut servir de complément pour lire l’état sans occuper la connexion TCP.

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
| `TPAN?` | Présélection active | `TPANOFF`, suivi d’un événement sans rapport `SYSDA PCM ZERO` |
| `OPTPN ?` | Noms des 56 présélections | `OPTPN01` à `OPTPN56`, voir plus bas |
| `OPTPSTUNER ?` | Indicateur par présélection, probablement le saut de présélection | `OPTPSTUNER01 OFF` … `OPTPSTUNER56 ON` |
| `TFAN?` | Fréquence FM | Aucune réponse en DAB et en veille |
| `TFANNAME?` | Nom RDS de la station FM | Aucune réponse en DAB et en veille |
| `MV?` | Volume principal | `MV585` (-21,5 dB), puis `MVMAX 80` |
| `MU?` | Sourdine | `MUOFF` |
| `SSINFFRM ?` | Versions du firmware | `SSINFFRMAVR 3400-1000-9071-9731`, `SSINFFRMDTS 3.90.50.82`, `SSINFFRM END` |

| Préfixe de `DA ?` | Champ | Valeur observée en veille |
| --- | --- | --- |
| `DASTN` | Nom long de la station | Vide, complété par des espaces |
| `DAPTY` | Genre du programme | `None` |
| `DAENL` | Nom du multiplex | Vide, complété par des espaces |
| `DAFRQ` | Fréquence | Vide |
| `DAQUA` | Qualité de réception | `100` en veille, valeur à interpréter après un essai en réception |
| `DAINF` | Informations audio | Vide |

Les essais étaient en lecture seule. La valeur `TPANOFF` décrit la présélection active pendant l’essai. Le contenu des mémoires se lit avec `OPTPN ?`.

Le volume `MVxxx` s’exprime en demi-décibels sur trois chiffres : `MV585` vaut 58,5 sur l’échelle de l’ampli, soit -21,5 dB (valeur - 80). Un volume entier s’écrit sur deux chiffres, par exemple `MV58`.

### Présélections (relevé du 30/11/2026)

`OPTPN ?` renvoie une ligne par présélection au format `OPTPNnn` suivi du nom, précédé d’espaces. Les noms sont tronqués à 8 caractères.

| N° | Nom | N° | Nom | N° | Nom |
| --- | --- | --- | --- | --- | --- |
| 01 | NOSTALGI | 13 | NRJ | 25 | Metropol |
| 02 | NOST6070 | 14 | RVM | 26 | RIRE |
| 03 | VIRGIN | 15 | INSIDE | 27 | SKYROCK |
| 04 | RTL2 DAB | 16 | EUROPE 2 | 28 | Tipik |
| 05 | CHANTE F | 17 | GENE | 29 | Contact |
| 06 | RTL2 DAB | 18 | FUN DAB | 30 | OUI FM |
| 07 | RFM | 19 | bel RTL | 31 | NRJ |
| 08 | NRJ+ | 20 | FIP | 32 | EUROPE 1 |
| 09 | Nosta+ | 21 | FG. | 33 | CHAMPAGN |
| 10 | NOVA | 22 | C MAX | 34 | Class 21 |
| 11 | Nosta | 23 | CHERIEFM | | |
| 12 | MELODY | 24 | Contact | | |

Les présélections 35 à 56 contiennent toutes `009010`, qui semble correspondre à un emplacement vide. `OPTPSTUNER ?` renvoie `OFF` pour 01 à 34 et `ON` pour 35 à 56. Il s’agit probablement du réglage « sauter cette présélection », puisque l’ampli déclare une fonction `SetPresetSkip`. À confirmer avant de s’en servir pour masquer les emplacements vides.

La bande (FM ou DAB) de chaque présélection n’apparaît pas dans `OPTPN ?`. Certains noms sont en double (`RTL2 DAB` en 04 et 06, `NRJ` en 13 et 31, `Contact` en 24 et 29), peut-être une version FM et une version DAB de la même station.

### Commandes documentées à valider en réception

| Commande | Fonction |
| --- | --- |
| `PWON` / `PWSTANDBY` | Allumer ou mettre l’ampli en veille |
| `SITUNER` | Sélectionner la source Tuner |
| `TMANDAB` / `TMANFM` | Sélectionner la bande DAB ou FM |
| `TFANUP` / `TFANDOWN` | Passer à la station suivante ou précédente |
| `TPAN01` à `TPAN56` | Rappeler une présélection par numéro. La plage est confirmée par `MaxPresets = 56` |
| `TPANUP` / `TPANDOWN` | Passer à la présélection suivante ou précédente |
| `TPANMEM` | Enregistrer la station courante dans une présélection. Action d’écriture, à réserver à une demande explicite |
| `MVUP` / `MVDOWN` / `MVxx` | Monter, baisser ou régler le volume |
| `MUON` / `MUOFF` | Activer ou couper la sourdine |
| `DAODR ALP` / `DAODR MLT` | Trier les stations par ordre alphabétique ou par multiplex |

La syntaxe ci-dessus vient du tableau des commandes du PDF. Les espaces de `DA ?`, `DAODR ?` et `DADRC ?` ont été confirmés sur l’ampli. [Spécification Denon, commandes du tuner](https://allonis.com/media/kunena/attachments/814/DenonFY23-CY2022_AVR_PROTOCOL_V0221.pdf#page=8)

## Suite des essais et première version

1. Allumer l’ampli sur **Tuner → DAB**, puis capturer la réponse de `DA ?` sur une station audible. Relever les formats réels de la fréquence, de la qualité et des informations audio. [Manuel Denon sur l’écoute DAB](https://manuals.denon.com/AVRX2800H/EU/fr/ZHOBSYafpgmimi.php) Faire de même en FM avec `TFAN?` et `TFANNAME?`.
2. Vérifier les événements reçus lors d’un changement de station et l’effet d’un rappel de présélection connue. Vérifier en particulier si le rappel d’une présélection change automatiquement la bande (FM ou DAB) et comment identifier la bande d’une présélection, ce que `OPTPN ?` n’indique pas. Le manuel distingue la liste des services issue de la recherche DAB et les présélections FM/DAB. [Manuel Denon sur le tuner](https://manuals.denon.com/AVRX2800H/EU/fr/ZHOBSYtabkmgxx.php)
3. Les présélections se lisent avec `OPTPN ?` (voir plus haut). Il reste à trouver la liste complète des services DAB. Ni le protocole AVR ni l’API HTTP du port `8080` n’exposent de commande pour la lire. Si cette piste reste fermée, vérifier la possibilité de constituer un catalogue en parcourant les services déjà reçus, ce qui change temporairement la station écoutée. Convenir de cet essai avant de le lancer. Garder la recherche automatique et l’écriture des présélections pour des actions explicites.
4. Prévoir un petit serveur sur une machine du réseau local, qui dialogue avec le Denon en TCP et sert la page web à l’iPhone et à Windows. Commencer par l’état de l’ampli, la station courante, le multiplex, le volume, la sourdine et les boutons précédent et suivant. Afficher les présélections lues avec `OPTPN ?` comme raccourcis, et stocker les favoris de l’app localement. Le serveur doit garder une seule connexion au port `23` et se reconnecter en cas de perte. Afficher l’état de veille et les champs réellement disponibles.

Le port `1255` correspond à une interface HEOS distincte dans la documentation Denon. Aucun essai HEOS n’a été réalisé et son intérêt pour le tuner intégré reste à établir. [Spécification HEOS de Denon](https://assets.denon.com/documentmaster/us/heos_cli_protocolspecification-version.pdf#page=5)

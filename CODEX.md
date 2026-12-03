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
- **Le port `23` accepte plusieurs clients en même temps** (vérifié le 30/11/2026 avec deux connexions). **Chaque client reçoit les réponses et les événements de tous les autres** : la réponse `ZMON` à un `ZM?` envoyé par le client 1 est aussi arrivée au client 2. L’app peut donc cohabiter avec une autre application, mais elle doit traiter chaque ligne reçue comme une mise à jour d’état, sans supposer qu’elle répond à sa propre requête. Le serveur doit quand même gérer la perte de connexion et se reconnecter.

### API HTTP sur le port `8080`

Ce port n’est pas décrit dans les documents consultés. C’est l’API utilisée par l’application Denon.

| Requête | Résultat |
| --- | --- |
| `GET /goform/Deviceinfo.xml` | Fiche complète : modèle, 2 zones, sources et capacités. Le bloc `TunerOperation` annonce `MaxPresets = 56`, les bandes `FM` et `DAB`, les modes `AUTO` et `MANUAL`, et les fonctions `GetPresetList`, `PresetCall`, `PresetUpDown`, `TuneUpDown`, `FreqDirect`, `SetPresetMemory`, `SetAutoPreset`, `SetPresetSkip`, `SetPresetName` |
| `GET /goform/formMainZone_MainZoneXmlStatusLite.xml` | Alimentation, source, volume (`-21.5`) et sourdine de la zone principale |
| `GET /goform/formTuner_TunerXml.xml`, `formTuner_PresetXml.xml`, `formTuner_HdXml.xml` | `403 Forbidden` |
| `POST /goform/AppCommand.xml` et `AppCommand0300.xml` (`GetAllZonePowerStatus`, `GetTunerStatus`, `GetPresetList`, `GetTunerInfo`) | `<rx></rx>` vide avec la syntaxe essayée |

Aucune commande exposant la liste des services DAB n’apparaît dans `Deviceinfo.xml`. Le port `23` reste la voie principale pour le tuner.

Essais complémentaires du 30/11/2026 et du 01/12/2026 :

- `AppCommand0300.xml` fonctionne avec la syntaxe `<tx><cmd id="3"><name>GetSoundMode</name><list><param name="movie"/><param name="music"/></list></cmd></tx>`, qui renvoie `<param name="movie" control="2">0</param>`… `GetTunerStatus` renvoie `<CMD ERR>` avec les paramètres essayés (`band`, `frequency`, `preset`).
- `AppCommand.xml` avec plusieurs `<cmd id="1">` sur des lignes séparées renvoie `<error>1</error>`.
- **Le service HTTP du port `8080` s’est arrêté** juste après une série de requêtes (`GetTunerStatus` en erreur, `formiPhoneAppDirect.xml?TPAN?`, puis des pages `formTuner_*`). Le port est resté fermé quelques minutes, puis il est revenu tout seul. Les autres ports répondaient normalement.
- Interroger `formMainZone_MainZoneXmlStatusLite.xml` toutes les 2 s pendant 1 minute : 29 réponses sur 30, un échec.

Conclusion : ne pas faire dépendre l’app du port `8080`. Le port `23` est plus rapide, plus fiable et suffit pour tout ce qui concerne le tuner.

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
| `TFAN?` | Fréquence FM | Aucune réponse en DAB. En FM : `TFAN008860` (88,60 MHz, sur six chiffres en centièmes de MHz) |
| `TFANNAME?` | Nom RDS de la station FM | Aucune réponse en DAB. En FM sur 88,60 MHz : `TFANNAME` suivi d’espaces, resté vide pendant 10 s (pas de RDS sur cette station, ou délai plus long) |
| `MV?` | Volume principal | `MV585` (-21,5 dB), puis `MVMAX 80`. Allumé sur le tuner : `MV00`, puis `MVMAX 785` |
| `MU?` | Sourdine | `MUOFF` |
| `SSINFFRM ?` | Versions du firmware | `SSINFFRMAVR 3400-1000-9071-9731`, `SSINFFRMDTS 3.90.50.82`, `SSINFFRM END` |

| Préfixe de `DA ?` | Champ | Valeur observée en veille | Valeur observée en réception |
| --- | --- | --- | --- |
| `DASTN` | Nom long de la station | Vide, complété par des espaces | `DASTN NOSTALGIE       `, complété par des espaces |
| `DAPTY` | Genre du programme | `None` | `None`, ou un genre comme `Oldies Music`, qui peut arriver plusieurs secondes après le calage |
| `DAENL` | Nom du multiplex | Vide, complété par des espaces | `DAENL M tropolitain 1 ` |
| `DAFRQ` | Canal et fréquence | Vide | `DAFRQ 9D:208.064MHz`, au format `canal:fréquenceMHz` |
| `DAQUA` | Qualité de réception | `100` | Entier de 0 à 100, variable d’une lecture à l’autre (par exemple 64, puis 70). Vaut `100` de façon trompeuse pendant le calage |
| `DAINF` | Informations audio | Vide | `STEREO` une fois le son décodé, vide pendant le calage ou sans réception. Peut aussi rester vide alors que le son joue, quand la réception est faible |

L’événement `SYSDA` décrit le signal audio numérique décodé. Il arrive sans requête, souvent après la réponse à une autre commande (`TPAN?`, `MV?`, `SD?`). Valeurs observées : `SYSDA PCM ZERO` en veille, `SYSDA AAC` quand une station DAB joue.

Les champs ne se lisent pas séparément : `DASTN ?`, `DAQUA ?`, `DAFRQ ?` et les autres variantes essayées ne répondent pas. Seul `DA ?` (ou `TMAN?`) renvoie le bloc complet. Les caractères accentués sont remplacés par un espace (`0x20`) : « Métropolitain » devient `M tropolitain`.

Les essais en veille étaient en lecture seule. La valeur `TPANOFF` décrit la présélection active pendant l’essai. Le contenu des mémoires se lit avec `OPTPN ?`.

Le volume `MVxxx` s’exprime en demi-décibels sur trois chiffres : `MV585` vaut 58,5 sur l’échelle de l’ampli, soit -21,5 dB (valeur - 80). Un volume entier s’écrit sur deux chiffres, par exemple `MV58`. `MVMAX` change selon l’état (`80` en veille, `785` allumé) : il faut le relire au lieu de le supposer fixe. L’API HTTP affiche `--` pour le volume minimal (`MV00`).

Autres requêtes de lecture essayées sans réponse : `DADLS ?`, `DARTX ?`, `DATXT ?`, `DABIT ?`, `DASTS ?`, `DALST ?`, `DASRV ?`, `TPANNAME?`, `OPTPN01 ?`, `SSTPN ?`, `NSE`, `NSA`, ainsi que `TMAN ?`, `TPAN ?` et `TFAN ?` avec espace. `SSFUN ?` renvoie les noms personnalisés des sources (`SSFUNBD Blu-ray`, `SSFUNGAME1 PlayStation 5`…), sans le tuner.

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

La bande (FM ou DAB) de chaque présélection n’apparaît pas dans `OPTPN ?`. Le parcours du 30/11/2026 (voir plus bas) montre que les 34 présélections remplies sont toutes en DAB.

**Les noms d’`OPTPN ?` ne sont pas fiables.** Pour environ 13 présélections sur 34, le nom ne correspond pas à la station réellement rappelée (par exemple 08 `NRJ+` donne RFI PARIS, 20 `FIP` donne RTL2 DAB+). Ces noms semblent être des étiquettes qui ne sont pas mises à jour quand la mémoire change. Le vrai nom de la station ne s’obtient qu’avec `DASTN` après un rappel.

### Essais avec le tuner allumé (30/11/2026)

État de départ : ampli allumé, source `SITUNER`, bande `TMANDAB`, station NOSTALGIE (`9D:208.064MHz`, `DAINF STEREO`), aucune présélection active (`TPANOFF`), volume `MV00`. Le volume au minimum a rendu tous les essais silencieux. Le volume, les mémoires, la recherche automatique et les réglages n’ont pas été modifiés. À la fin, l’ampli a été remis sur NOSTALGIE par la présélection 01 (`TPAN01`).

Aucun événement spontané n’est arrivé pendant 20 s d’écoute sans changement de station : pas de texte défilant (DLS), et la qualité ne se met pas à jour toute seule. L’interface doit relire `DA ?` régulièrement pour suivre `DAQUA`.

#### Calage d’une station

Après un changement de station, l’ampli envoie plusieurs blocs `DA…` successifs :

1. Un bloc vide (`DASTN` vide, `DAQUA 100`) dès la commande.
2. En moins d’une seconde, `DASTN` et `DAENL`, puis un `DAFRQ` **provisoire**, qui peut être faux. Par exemple, NOSTALGIE apparaît d’abord sur `5B:176.640MHz`, alors que la station est sur `9D:208.064MHz`. `DAQUA` est aussi provisoire.
3. Entre 5 et 16 s plus tard selon la station, un bloc final avec `DAINF STEREO` et les vraies valeurs de `DAENL`, `DAFRQ` et `DAQUA`.

Exemple pour `TPAN01` :

```
+0,10 s  TPAN01 / DASTN (vide) / DAQUA 100
+0,25 s  DASTN NOSTALGIE / DAENL M tropolitain 1 / DAFRQ (vide) / DAQUA 87
+0,72 s  DAFRQ 5B:176.640MHz / DAQUA 87 / DAINF (vide)      ← provisoire
+11,5 s  DAFRQ 9D:208.064MHz / DAQUA 65 / DAINF STEREO      ← valeurs réelles
```

Explication probable : pendant le calage, le tuner essaie tour à tour les multiplex qui diffusent le service, jusqu’à en trouver un qu’il reçoit. Lors d’un rappel de `TPAN01` après un retour de FM, `DAFRQ` est passé par `8B:197.648MHz`, puis `5B:176.640MHz`, puis `9D:208.064MHz`, avec le même `DASTN` et le même `DAENL`. Le nom de multiplex affiché peut donc ne pas correspondre à la fréquence pendant cette recherche.

**Pendant le calage, l’ampli ignore certaines commandes sans renvoyer d’erreur.** `TMANFM` envoyé pendant le calage de Nostalgie+ n’a eu aucun effet, alors qu’il fonctionne depuis une station stable. `TFANDOWN` envoyé depuis un état `No Service` a aussi été ignoré. L’interface doit vérifier l’effet d’une commande par l’événement attendu (`TMANFM`, `TPANnn`, `DASTN`…) et, s’il n’arrive pas, réessayer une fois la station calée ou signaler l’échec.

Règle pour l’interface : considérer la station comme calée quand `DAINF` est non vide, ou quand `SYSDA AAC` est reçu, et afficher « recherche en cours » sinon. `DAINF` seul ne suffit pas : après un retour de FM, NOSTALGIE jouait (`SYSDA AAC`) avec `DAQUA 32` alors que `DAINF` est resté vide pendant plus de 30 s. Attendre trois lectures identiques de `DA ?` ne suffit pas non plus, car les valeurs provisoires restent stables plusieurs secondes.

#### Parcours des 34 présélections

Chaque présélection a été rappelée avec `TPANnn`, puis `DA ?` relu chaque seconde jusqu’à `DAINF` non vide, avec 25 s au maximum.

| N° | Nom `OPTPN` | Station réelle (`DASTN`) | Multiplex (`DAENL`) | `DAFRQ` | `DAQUA` | Calage |
| --- | --- | --- | --- | --- | --- | --- |
| 01 | NOSTALGI | NOSTALGIE | Métropolitain 1 | 9D:208.064MHz | 68 | 6,3 s |
| 02 | NOST6070 | NOSTALGIE 60/70 | Métropolitain 1 | 9D:208.064MHz | 68 | 7,1 s |
| 03 | VIRGIN | VIRGIN RADIO | REIMS 9B | 9B:204.640MHz | 71 | pas de son en 25 s |
| 04 | RTL2 DAB | RTL2 DAB+ | Métropolitain 1 | 9D:208.064MHz | 71 | 16,1 s |
| 05 | CHANTE F | CHANTE FRANCE | REIMS 9A | 9A:202.928MHz | 100 | 7,1 s |
| 06 | RTL2 DAB | La Station B | CleroMux | instable (5A, 7B, 12D) | 100 | pas de son en 25 s |
| 07 | RFM | RFM DAB+ | Métropolitain 2 | 8B:197.648MHz | 97 | 9,9 s |
| 08 | NRJ+ | RFI PARIS | PARIS 6A | 6A:181.936MHz | 96 | pas de son en 25 s |
| 09 | Nosta+ | ADO dab+ | PARIS 6A | 9A:202.928MHz | 100 | 10,7 s |
| 10 | NOVA | NOVA | REIMS 9A | 9A:202.928MHz | 100 | 7,3 s |
| 11 | Nosta | Sud Radio BE | NAM-LUX 1 | 5B:176.640MHz | 84 | 6,4 s |
| 12 | MELODY | ICI CHAMPAGNE | REIMS 9A | 9A:202.928MHz | 100 | 7,3 s |
| 13 | NRJ | NRJ | Métropolitain 1 | 9D:208.064MHz | 69 | 6,3 s |
| 14 | RVM | RVM-REIMS | REIMS 9B | 9B:204.640MHz | 51 | 7,2 s |
| 15 | INSIDE | MAXXIMUM | PARIS 6A | 6A:181.936MHz | 50 | pas de son en 25 s |
| 16 | EUROPE 2 | EUROPE 2 DAB+ | Métropolitain 2 | 8B:197.648MHz | 84 | 10,6 s |
| 17 | GENE | GENERATIONS | REIMS 9B | 9B:204.640MHz | 41 | 7,2 s |
| 18 | FUN DAB | Radio Motown | CleroMux | 11C:220.352MHz | 41 | pas de son en 25 s |
| 19 | bel RTL | bel RTL | HAINAUT 1 | 5B:176.640MHz | 91 | 5,3 s |
| 20 | FIP | RTL2 DAB+ | Métropolitain 1 | 9D:208.064MHz | 74 | 6,3 s |
| 21 | FG. | MELODY | REIMS 9A | 9A:202.928MHz | 100 | 6,4 s |
| 22 | C MAX | CROONER RADIO | PARIS 6A | 7B:190.640MHz | 100 | 6,3 s |
| 23 | CHERIEFM | CHERIE FM | Métropolitain 1 | 9D:208.064MHz | 76 | 6,3 s |
| 24 | Contact | Radio Contact | HAINAUT 1 | 5B:176.640MHz | 91 | 6,3 s |
| 25 | Metropol | MON PETIT INTER | Métropolitain 2 | 8B:197.648MHz | 32 | pas de son en 25 s |
| 26 | RIRE | RIRE ET CHANSONS | Métropolitain 1 | 9D:208.064MHz | 81 | 11,7 s |
| 27 | SKYROCK | SKYROCK | Métropolitain 1 | 9D:208.064MHz | 84 | 11,9 s |
| 28 | Tipik | Tipik | HAINAUT 2 | 6C:185.360MHz | 46 | 9,0 s |
| 29 | Contact | NRJ Belgique | NAM-LUX 1 | 5B:176.640MHz | 87 | 7,1 s |
| 30 | OUI FM | OUI FM dab+ | REIMS 9A | 9A:202.928MHz | 100 | 7,3 s |
| 31 | NRJ | NRJ Belgique | HAINAUT 1 | 5B:176.640MHz | 88 | 6,4 s |
| 32 | EUROPE 1 | EUROPE 1 DAB+ | Métropolitain 2 | 8B:197.648MHz | 89 | 7,2 s |
| 33 | CHAMPAGN | CHAMPAGNE FM | REIMS 9B | 9B:204.640MHz | 63 | 7,2 s |
| 34 | Class 21 | Classic 21 | HAINAUT 1 | 5B:176.640MHz | 87 | 6,4 s |

Remarques :

- Pour les six présélections sans son (03, 06, 08, 15, 18, 25), `DAENL`, `DAFRQ` et `DAQUA` restent probablement des valeurs provisoires. La réception est sans doute trop faible.
- Certains couples multiplex/fréquence restent incohérents même avec le son (09 et 22 affichent `PARIS 6A` sur `9A` et `7B`, alors que PARIS 6A est sur `6A:181.936MHz`). À comparer avec l’écran de l’ampli.
- `DAQUA 100` apparaît aussi avec `DAINF STEREO` sur REIMS 9A : la valeur 100 peut donc être réelle sur un multiplex fort, mais elle n’a de sens qu’une fois `DAINF` non vide.
- Le parcours a pris environ 7 minutes. Un catalogue complet de cette manière est faisable, mais lent, et change la station écoutée.

#### Parcours de la liste DAB (catalogue partiel)

Parcours lancé le 30/11/2026 avec `DAODR MLT` (ordre par multiplex), en partant de NOSTALGIE et en envoyant `TFANUP`, puis en attendant `DAINF` ou `SYSDA AAC` (14 s au maximum). Environ 9 s par service. 32 services relevés avant un blocage. Les services marqués « sans son » n’ont pas donné `DAINF` en 14 s.

| Multiplex (`DAENL`) | `DAFRQ` | Services, dans l’ordre de `TFANUP` |
| --- | --- | --- |
| Métropolitain 1 | 9D:208.064MHz | NOSTALGIE (départ), AIRZEN RADIO |
| Métropolitain 2 | 8B:197.648MHz | FRANCE INTER, FRANCE CULTURE (sans son), FRANCE MUSIQUE (sans son), FIP, FRANCE INFO, MOUV' (sans son, `DAFRQ 8C:199.360MHz` relevé), RFM DAB+, EUROPE 2 DAB+, KTO Radio, EUROPE 1 DAB+, RMC, BFM BUSINESS, MON PETIT INTER, BFM RADIO |
| REIMS 9A | 9A:202.928MHz | ICI CHAMPAGNE, RCF51-08 (sans son), ADO dab+, OUI FM dab+, TSF Jazz (sans son), NOVA, Radio Orient, FG. DJ RADIO, JAZZ RADIO, SUD RADIO, MELODY, NRADIO, CHANTE FRANCE |
| REIMS 9B | 9B:204.640MHz | NRJ REIMS, FRANCE MAGHREB 2 (`DAFRQ 6A:181.936MHz` relevé, sans doute provisoire), RADIO GRAFFITI'S, RADIO MAU-NAU, tous sans son au moment du parcours (`DAQUA 29`) |

**Blocage sur « No Service ».** Après RADIO MAU-NAU, `TFANUP` a mené à `DASTN No Service`, et les `TFANUP` suivants ont tous été ignorés : le tuner est resté sur « No Service ». Il en est sorti avec `TPAN01`. Le parcours dans l’autre sens (`TFANDOWN` depuis NOSTALGIE), lancé ensuite pour relever la fin de la liste, a été interrompu et ses résultats sont perdus. Le catalogue reste donc partiel : il manque au moins la fin de REIMS 9B et les multiplex PARIS 6A, CleroMux, HAINAUT 1 et 2, NAM-LUX 1, vus dans les présélections.

Règles pour l’app :

- un bouton « station suivante » doit détecter `DASTN No Service` et en sortir, par exemple en rappelant la dernière station valide ou une présélection ;
- un catalogue complet construit par l’app doit gérer ce cas, et la qualité de réception varie d’un moment à l’autre (les services de REIMS 9B étaient sans son pendant ce parcours, alors que trois présélections de ce multiplex jouaient plus tôt dans la soirée).

`DAODR MLT` regroupe bien les services par multiplex. Le réglage a été remis sur `DAODR ALP` après les essais.

### FM (essais du 30/11/2026)

La FM s’obtient avec `TMANFM` depuis une station DAB stable. Mode de recherche par défaut : `TMANAUTO`.

| Action | Commande | Résultat |
| --- | --- | --- |
| Recherche de la station suivante | `TMANAUTO`, puis `TFANUP` (ou `TFANDOWN`) | L’ampli parcourt la bande et s’arrête sur la prochaine station reçue, en 7 à 9 s. Il envoie une série d’événements `TFAN…` pendant la recherche, puis la fréquence finale. Arrivé en haut de la bande, il repart du bas |
| Pas à pas | `TMANMANUAL`, puis `TFANUP` / `TFANDOWN` | Pas de 50 kHz : `TFAN009010` → `009015` → `009020` |
| Retour au mode recherche | `TMANAUTO` | Renvoie `TFANCMP`, `TMANAUTO`, `TPANOFF` et le nom RDS courant (`TFANNAME CULTURE`). La signification de `TFANCMP` n’est pas documentée |
| Fréquence directe | `TFAN009350` (93,50 MHz) | Fonctionne, avec la réponse `TFAN009350` puis le nom RDS. Six chiffres en centièmes de MHz |
| Fréquence hors bande | `TFAN108100` | Ignorée, sans réponse ni erreur |
| Nom RDS | `TFANNAME?` et événements spontanés | 8 caractères, avec parfois des espaces au début (`TFANNAME  INFO  `). L’ampli envoie d’abord un `TFANNAME` vide à chaque changement de fréquence, puis le nom quand il est reçu, sans requête. Noms stables sur 40 s pour les stations observées (pas de texte défilant) |

Stations trouvées par la recherche automatique, de bas en haut :

| Fréquence | RDS | Fréquence | RDS |
| --- | --- | --- | --- |
| 90,10 | CULTURE | 99,40 | SKYROCK |
| 90,60 | BOUTON | 99,90 | EUROPE 2 |
| 91,80 | RIRE & | 100,90 | ICICHAMP |
| 93,50 | MUSIQUE | 102,20 | CHAMP FM |
| 94,60 | RCF51-08 | 102,90 | EUROPE 1 |
| 95,30 | RMC | 103,40 | RTL |
| 95,80 | INTER | 105,90 | INFO |
| 96,60 | CONTACT | | |
| 97,70 | RTL2 | | |

La station de départ, 88,60 MHz, sans nom RDS, n’a pas été trouvée par la recherche : son signal est sans doute trop faible pour arrêter la recherche, mais elle reste accessible par fréquence directe. Aucune commande ne donne le niveau du signal FM ni l’indication stéréo ou mono. La présélection automatique FM n’a pas été testée, car elle écraserait les présélections.

### Recherche DAB complète et présélection automatique

La spécification Denon ne prévoit aucune commande pour lancer une recherche DAB complète, ni pour régler le DAB sur un canal donné (5A à 13F). Elle précise que le DAB ne prend en charge ni la fréquence directe ni le mode manuel. La recherche DAB ne se lance que depuis le menu de l’ampli. Elle reconstruit la liste des services, et les services mal reçus ce jour-là pourraient disparaître. À lancer par l’utilisateur depuis la télécommande, pendant qu’un script enregistre les événements du port `23`, pour savoir ce que l’ampli envoie pendant la recherche. `Deviceinfo.xml` annonce une fonction `SetAutoPreset` (présélection automatique FM), qui écraserait les présélections DAB : à ne pas utiliser.

La spécification documente `TPANUP`, `TPANDOWN`, `TPANMEM` et `TPANMEM01` à `TPANMEM56`. `OPTPN ?` n’y figure pas : l’ampli connaît donc des commandes non documentées.

### Saut des présélections vides

Confirmé le 30/11/2026 : depuis la présélection 34, `TPANUP` revient à la 01, et `TPANDOWN` depuis la 01 va à la 34. Les présélections 35 à 56, marquées `OPTPSTUNER ON`, sont sautées. `OPTPSTUNERnn ON` signifie donc « sauter cette présélection ».

### Temps de réponse et rafales (01/12/2026)

Mesures en lecture seule, 30 requêtes par commande :

| Requête | Médiane | Minimum | Maximum |
| --- | --- | --- | --- |
| `PW?` | 41 ms | 28 ms | 307 ms |
| `MV?` | 49 ms | 30 ms | 80 ms |
| `TMAN?` | 42 ms | 26 ms | 291 ms |
| `DA ?` | 50 ms | 15 ms | 112 ms |

20 requêtes `PW?` envoyées d’un coup, sans pause, ont toutes reçu leur réponse. Une rafale mixte (`PW?`, `MV?`, `MU?`, `SI?`, `TMAN?`, `ZM?`) a reçu ses réponses dans l’ordre. Pour les lectures, la règle des 50 ms entre commandes n’est donc pas critique. Elle reste à respecter pour les commandes qui changent l’état.

### Réglages audio et signal (lecture, 01/12/2026)

Relevé pendant l’écoute de la TV, source `SITV` en eARC (`SDEARC`).

| Requête | Réponse | Sens |
| --- | --- | --- |
| `SSSPC ?` | `SSSPCFRO YES`, `CEN NO`, `SUA NO`, `SBK NO`, `SWF NO` | Installation en 2.0 : enceintes avant seules, sans centrale, surround ni caisson |
| `MS?` | `MSSTEREO`, `PSDRC OFF`, `PSLFE 00`, `PSBAS 50`, `PSTRE 50`, `PSTONE CTRL OFF` | Mode stéréo, réglage des graves et aigus désactivé (50 = 0 dB) |
| `PSMULTEQ: ?` | `PSMULTEQ:AUDYSSEY` | Correction de pièce Audyssey active |
| `PSDYNEQ ?` | `PSDYNEQ ON` | Dynamic EQ actif (correction physiologique selon le volume) |
| `PSDYNVOL ?` | `PSDYNVOL HEV` | **Dynamic Volume au niveau fort** : compresse fortement la dynamique |
| `PSREFLEV ?` | `PSREFLEV 0` | Décalage de référence du Dynamic EQ |
| `PSRSTR ?` | `PSRSTR OFF` | Restorer désactivé (il améliore les sources compressées comme le DAB) |
| `PSLOM ?` | `PSLOM ON` | Loudness Management actif |
| `PSDEL ?` | `PSDEL 000` | Pas de retard audio |
| `PSSWR ?` | `PSSWR ON` | Sortie caisson activée, sans caisson déclaré |
| `CV?` | `CVFL 50`, `CVFR 50` | Niveaux des enceintes avant à 0 dB |
| `SSLEV ?` | `SSLEVFL 465`, `SSLEVFR 475`… | Niveaux d’étalonnage par enceinte |
| `SSINFAISFSV ?` | `SSINFAISFSV 48K` | Fréquence d’échantillonnage du signal reçu |
| `SSINFAISFOR ?` | `SSINFAISFOR 2/0/.0` | Format du signal : 2 canaux avant |
| `SSINFAISSIG ?` | `SSINFAISSIG 02` | Type de signal (02 avec la TV en PCM, 01 avec le tuner DAB) |
| `SD?` | `SDEARC`, `SYSMI Stereo`, `SYSDA PCM`… | Mode d’entrée et signal décodé |
| `ECO?` | `ECOAUTO` | Mode ECO automatique |
| `STBY?` | `STBY15M` | **Mise en veille automatique après 15 minutes** sans signal ni action |
| `DIM ?` | `DIM BRI` | Afficheur en pleine luminosité |
| `Z2?` | `Z2OFF`, `Z2NET`, `Z240` | Zone 2 éteinte |
| `PSLFC ?`, `PSCNTAMT ?`, `PSDIL ?`, `PSBSC ?`, `DC?` | Pas de réponse | Non disponibles dans cette configuration |

Points à retenir pour une écoute radio de qualité :

- **Dynamic Volume `HEV`** écrase la dynamique de la radio. L’app devrait l’afficher et proposer `PSDYNVOL OFF`, `LIT` ou `MED`, en restaurant le réglage d’origine pour la TV si besoin.
- **Restorer** (`PSRSTR`) mérite un essai d’écoute sur le DAB, dont le son est compressé en AAC.
- **Dynamic EQ** dépend du volume : à bas volume, il renforce les graves et les aigus.
- **La mise en veille automatique après 15 minutes** pourrait couper une écoute radio prolongée sans action. À vérifier avec le tuner, car le tuner produit un signal en permanence.
- Ces réglages s’appliquent à la source courante. Aucun n’a été modifié pendant les essais.

### HEOS sur le port `1255` (01/12/2026)

Protocole texte : commandes `heos://…` terminées par `\r\n`, réponses en JSON. Certaines réponses arrivent en deux temps (`command under process`, puis le résultat).

- `player/get_players` : un seul lecteur, le Denon AVR-X2800H, avec son `pid`.
- La source « AUX Input » liste les entrées de l’ampli, dont `inputs/tuner` (« Tuner »), `inputs/tvaudio`, `inputs/bluray`, `inputs/game`, `inputs/mediaplayer` et `inputs/phono`.
- `player/get_now_playing_media` ne donne aucune information sur la station du tuner.
- Le volume et la sourdine HEOS (`level=0`, sourdine active) sont distincts de ceux de l’ampli (`MV45`).

HEOS n’apporte rien pour le tuner. Il ne servirait que pour les sources réseau. [Spécification HEOS de Denon](https://assets.denon.com/documentmaster/us/heos_cli_protocolspecification-version.pdf#page=5)

### Essais du 01/12/2026 avec prise en main de l’ampli

État de départ : source TV, volume `MV45`, sourdine désactivée, `DAODR ALP`. Le volume a d’abord été mis à `MV00`, puis la source a été passée sur le tuner. Les mémoires, la recherche automatique et les réglages audio n’ont pas été modifiés.

#### Changement de source

`SITUNER` envoie tout l’état de la source en une rafale d’environ 70 lignes, en 1 à 2 s : `SITUNER`, niveaux des enceintes (`CVFL`, `CVFR`, `CVEND`), réglages audio (`PSMULTEQ`, `PSDYNEQ`, `PSDYNVOL`, `PSREFLEV`, `PSDELAY`, `PSRSTR`, `PSGEQ`, `PSHEQ`), mode d’entrée (`SDANALOG`), premier bloc `DA…`, liste des modes d’écoute disponibles (`OPSMLALL MOV011Stereo` … `OPSMLALL PUR220Pure Direct`, puis `OPSMLALL END`) et informations sur le signal (`SYSMI`, `SSINFAISSIG`, `SYSDA`).

- **Les réglages audio sont propres à chaque source** : Dynamic Volume vaut `PSDYNVOL MED` sur le tuner et `PSDYNVOL HEV` sur la TV.
- Le tuner passe par l’entrée analogique : `SDANALOG`, `SYSDA Analog`, `SSINFAISFSV NON`, `SSINFAISSIG 01`. Le `SYSDA AAC` observé plus tôt sur le tuner n’est donc pas systématique : il ne faut pas s’en servir seul pour savoir si une station DAB joue.
- En revenant sur le tuner, l’ampli reprend la dernière station DAB écoutée, ici RTL2 DAB+, qui est passée à `DASTN No Service` faute de réception au bout de 25 s.
- `MVMAX` change pendant la bascule : `815` sur la TV au volume 0, `98` pendant la bascule, puis `785` sur le tuner. L’app doit toujours utiliser la dernière valeur reçue.

#### Volume et sourdine

Testés entre `MV00` et `MV01` uniquement.

| Commande | Réponse |
| --- | --- |
| `MVUP` depuis `MV00` | `MV005`, puis `MVMAX 785` |
| `MVUP` | `MV01` |
| `MVDOWN`, `MVDOWN` | `MV005`, puis `MV00` |
| `MV005` (réglage direct au demi-pas) | `MV005` |
| `MV00` | `MV00` |
| `MUON` / `MUOFF` | `MUON` / `MUOFF`, confirmés par `MU?` |

Pas de 0,5 dB. Le volume affiché en dB vaut `valeur - 80` (`MV45` = -35 dB, `MV005` = -79,5 dB). Chaque changement de volume renvoie aussi `MVMAX`.

#### Clics rapides

| Essai | Résultat |
| --- | --- |
| 5 × `TPANUP` à 150 ms d’intervalle, depuis la 01 | Les 5 sont appliqués : arrivée sur la 06 |
| 5 × `TPANUP` à 30 ms d’intervalle, depuis la 06 | Les 5 sont appliqués : arrivée sur la 11 |
| `TPAN03`, `TPAN05`, `TPAN10` à 200 ms d’intervalle | Arrivée sur la 10 |
| 4 × `TFANUP` lents (un par station calée), depuis NOVA | NRADIO, NRJ, NRJ Belgique, NRJ METZ : un service par commande |
| 4 × `TFANUP` à 200 ms ou à 30 ms d’intervalle, depuis NOVA | **Un seul est appliqué** : arrivée sur NRADIO. Les autres sont ignorés pendant le changement de service |
| `TPAN10`, puis `TFANUP` 0,5 s après | Appliqué : arrivée sur NRADIO |

Règle pour l’app : les présélections peuvent être envoyées aussi vite que l’utilisateur clique. Pour « station suivante », l’app doit mettre les clics en file et n’envoyer le `TFANUP` suivant qu’après l’arrivée du nouveau `DASTN` non vide (environ 1 s), ou afficher le service visé et n’envoyer qu’une commande à la fois.

#### Connexion inactive

Une connexion ouverte sur le port `23` est restée active pendant 15 minutes sans envoyer de commande, dont près de 6 minutes sans aucun échange. Elle a reçu pendant ce temps les 2 667 lignes envoyées en réponse aux autres connexions. Un événement non documenté est apparu : `OPSTS 0000000000000202000002200020`.

#### Actions faites avec la télécommande ou une autre app

Pendant l’écoute passive, un changement de volume fait hors du script (`MV00` → `MV005`, à 18:55:52) est arrivé sur le port `23` sous forme d’événements : `MV005`, `MVMAX 785`, `OPSTS…`, `SYSDA Analog`, `SYSMI Stereo`, `SSINFAISFSV NON`, `SLPOFF`, `Z2SLPOFF`. Les actions faites ailleurs que dans l’app sont donc bien signalées, et l’app peut rester synchronisée en écoutant le port `23`. À confirmer pour un changement de station ou de source fait avec la télécommande.

#### Mise en veille automatique

Réglage relevé : `STBY15M`. Le tuner jouait NOSTALGIE, sans aucune commande envoyée, connexion ouverte en écoute seule. **L’ampli est passé en veille 897 s (environ 15 minutes) après la dernière action**, le changement de volume de 18:55:52. Il a envoyé :

```
ZMOFF
PWSTANDBY
MVMAX 665
BTTX ON / BTTX SP / OPTXM ACT / OPTXM DIS / OPTXM END   (deux fois)
```

**La veille automatique coupe donc une écoute radio** au bout de 15 minutes sans action.

Essai complémentaire : après `TPAN01` à 19:13:28, une requête `DA ?` toutes les 30 s, sans autre commande. L’ampli était toujours allumé à 19:30:30, soit 17 minutes plus tard. **Les requêtes de lecture repoussent donc la mise en veille.**

Règles pour l’app : tant qu’elle interroge l’ampli, il ne se mettra pas en veille, ce qui convient à une écoute radio. Elle doit cesser d’interroger l’ampli quand personne ne s’en sert (page fermée, inactivité prolongée), sinon la veille automatique ne se déclenchera jamais. Ces deux comportements pourraient devenir une option de l’app.

#### Allumage et extinction

| Commande | Événements | Remarques |
| --- | --- | --- |
| `PWON` depuis la veille | `MV30`, `PWON`, `Z2ON`, `MVMAX 665`, `ZMON`, `Z2SLPOFF`, `SLPOFF` en 0,5 s, puis `MVMAX 98`, `SSINFAISFSV NON`, `MVMAX 785` vers 4,9 s, le bloc `DA…` de la dernière station vers 5 s, et à nouveau `PWON`, `Z2ON` vers 9,3 s | **Allume aussi la zone 2**, qui était éteinte. **Règle le volume sur `MV30`** (-50 dB) |
| `ZMOFF` | `PWSTANDBY`, `ZMOFF`, `MUOFF`, `MVMAX 665`, puis les événements `BTTX` et `OPTXM` vers 2 s | Avec la zone 2 éteinte, l’ampli passe en veille. **Désactive la sourdine** |
| `ZMON` | `PWON` en 0,03 s, puis `ZMON`, `MV30`, `MVMAX 665`, `SLPOFF`, `MVMAX 98`, `SSINFAISFSV NON`, `MVMAX 785` vers 4,5 s, le bloc `DA…` vers 5 s, `PWON` vers 9,3 s | N’allume que la zone principale. **Règle aussi le volume sur `MV30`** |
| `Z2OFF` | `Z2OFF` | Éteint la zone 2 |

Le volume d’allumage vient du réglage `SSVCTZMAPON 30`, lu avec `SSVCTZMA ?`, qui renvoie aussi `SSVCTZMADIS ABS` (affichage absolu), `SSVCTZMAMLV MUT` (la sourdine coupe complètement le son) et `SSVCTZMALIM OFF` (pas de volume maximal). Ces réglages n’ont pas été modifiés.

Règles pour l’app :

- utiliser `ZMON` / `ZMOFF` pour allumer et éteindre, et non `PWON` / `PWSTANDBY`, qui touchent aussi la zone 2 ;
- prévoir que l’allumage met le volume à `MV30`, même si la sourdine était activée avant l’extinction. Pour allumer silencieusement, il faudrait baisser `SSVCTZMAPON` (réglage à changer avec l’accord de l’utilisateur) ou envoyer le volume voulu juste après `ZMON`, en acceptant moins d’une seconde à `MV30` ;
- attendre la fin de la rafale (environ 5 s, jusqu’au bloc `DA…`) avant d’envoyer une commande tuner ;
- après le rallumage, le tuner reprend la dernière station, qui peut être passée à « No Service ».

#### Retour sur la TV

`SITV` envoie, comme `SITUNER`, une rafale d’environ 66 lignes, dont 23 lignes `OPSMLALL`. Les réglages propres à la TV reviennent : `SDEARC`, `PSDYNVOL HEV` et **`PSDELAY 046`, un retard audio de 46 ms réglé pour la TV** (0 ms sur le tuner). Pendant la bascule, le signal passe par `SYSDA Unknown` et `SSINFAISSIG 12`, puis se stabilise sur `SYSDA PCM`, `SSINFAISFSV 48K` et `SSINFAISSIG 02`. Le volume ne change pas avec la source : il est resté à `MV00`, puis a été remis à `MV45`. `MVMAX` a pris les valeurs `98`, `695`, `815`, puis `845` : sa valeur dépend de la source et du volume, et sa signification exacte reste à établir.

État remis à la fin des essais : source TV, `MV45`, sourdine désactivée, zone 2 éteinte, `DAODR ALP`.

#### Catalogue DAB

L’ampli n’a pas de commande pour lister les services, ni pour aller directement sur un service. Le catalogue a été construit en parcourant la liste avec `TFANUP` et `TFANDOWN`, dans l’ordre alphabétique et par multiplex, puis en repartant de chaque présélection. À chaque service, le script attendait `DAINF` non vide (13 s au maximum).

**La liste contient de nombreux « No Service » intercalés**, probablement des services captés lors d’une ancienne recherche et qui ne sont plus reçus. `TFANUP` et `TFANDOWN` restent bloqués dessus. Chaque parcours s’arrêtait donc au bout de 1 à 22 services, d’où le départ depuis chaque présélection. Même ainsi, quelques services restent sans doute cachés entre deux « No Service ».

Résultat : 105 services, dont 63 avec du son le 01/12/2026. La liste mêle des multiplex de Paris, Reims, Metz, du Hainaut, de Namur-Luxembourg, et d’autres (CleroMux, DBCST TEST, EXPE TDF TFL 5A). La réception change d’une heure à l’autre : la présélection 04 (RTL2 DAB+) jouait le 30/11 au soir et donnait « No Service » le 01/12.

Pour les services sans son, `DAENL` et `DAFRQ` restent souvent des valeurs provisoires, voire celles de la station précédente. Exemples : MON PETIT INTER relevé sur `8B` puis `9C`, CROONER RADIO affiché « PARIS 6A » sur `7B`, qui est la fréquence de DBCST TEST. Les colonnes multiplex et fréquence ne sont fiables que pour les lignes « oui ».

<details>
<summary>Catalogue complet (105 services)</summary>

| Service | Multiplex (`DAENL`) | `DAFRQ` | Son le 01/12 |
| --- | --- | --- | --- |
| ADO dab+ | PARIS 6A | 9A:202.928MHz | oui |
| AIRZEN RADIO | Métropolitain 1 | 9D:208.064MHz | oui |
| Antinea Radio | METZ 5A | 5A:174.928MHz | non |
| bel RTL | HAINAUT 1 | 5B:176.640MHz | oui |
| Beur FM | PARIS 6A | 6A:181.936MHz | non |
| BFM BUSINESS | Métropolitain 2 | 9C:206.352MHz | oui |
| BFM RADIO | Métropolitain 2 | 8B:197.648MHz | oui |
| Blues Caf  Radio | CleroMux | 11C:220.352MHz | non |
| BRF 1 | NAM-LUX 2 | 6C:185.360MHz | oui |
| BRF 2 | NAM-LUX 2 | 6C:185.360MHz | oui |
| BULLE FM | REIMS 9B | 9B:204.640MHz | oui |
| CAMPUS LORRAINE | METZ 5A | 5A:174.928MHz | non |
| Capital London | DBCST TEST | 7B:190.640MHz | oui |
| CHAMPAGNE FM | REIMS 9B | 9B:204.640MHz | oui |
| CHANTE FRANCE | REIMS 9A | 9A:202.928MHz | oui |
| CHERIE FM | Métropolitain 1 | 9D:208.064MHz | oui |
| CHERIE FM METZ | METZ 5A | 5A:174.928MHz | non |
| Classic 21 | HAINAUT 1 | 5B:176.640MHz | oui |
| Contact MAX | HAINAUT 2 | 6C:185.360MHz | oui |
| CROONER RADIO | PARIS 6A | 7B:190.640MHz | oui |
| DABotify | DBCST TEST | 7B:190.640MHz | non |
| ELDORADIO | DBCST TEST | 5A:174.928MHz | non |
| EUROPE 1 DAB+ | Métropolitain 2 | 9C:206.352MHz | oui |
| EUROPE 2 DAB+ | Métropolitain 2 | 8B:197.648MHz | oui |
| FG DANCE | DBCST TEST | 7B:190.640MHz | oui |
| FG REMIX | DBCST TEST | 7B:190.640MHz | oui |
| FG. DJ RADIO | REIMS 9A | 9A:202.928MHz | oui |
| FG.CHIC | PARIS 6A | 6A:181.936MHz | non |
| FG.DANCE | PARIS 6A | 7B:190.640MHz | oui |
| FIP | Métropolitain 2 | 9C:206.352MHz | oui |
| FRANCE CULTURE | Métropolitain 2 | 8B:197.648MHz | non |
| FRANCE INFO | Métropolitain 2 | 9C:206.352MHz | oui |
| FRANCE INTER | Métropolitain 2 | 9C:206.352MHz | oui |
| FRANCE MUSIQUE | Métropolitain 2 | 9C:206.352MHz | non |
| FUN RADIO DAB+ | Métropolitain 1 | 9D:208.064MHz | oui |
| GENERATIONS | METZ 5A | 9B:204.640MHz | non |
| ICI CHAMPAGNE | REIMS 9A | 9A:202.928MHz | oui |
| INSIDE RADIO | NAM-LUX 2 | 6C:185.360MHz | oui |
| IP Music | CleroMux | 12D:229.072MHz | non |
| KTO Radio | Métropolitain 2 | 9C:206.352MHz | non |
| LATINA dab+ | Métropolitain 1 | 9D:208.064MHz | oui |
| LIVENATION RADIO | PARIS 6A | 6A:181.936MHz | non |
| M RADIO | Métropolitain 1 | 9D:208.064MHz | oui |
| MAXXIMUM | PARIS 6A | 6A:181.936MHz | non |
| MELODY | METZ 5A | 9A:202.928MHz | oui |
| MON PETIT INTER | Métropolitain 2 | 9C:206.352MHz | oui |
| MOUV' | Métropolitain 2 | 8B:197.648MHz | non |
| Musiq3 | HAINAUT 2 | 6C:185.360MHz | non |
| Musiq3 Jazz | CleroMux | 11C:220.352MHz | non |
| Nostalgie | HAINAUT 1 | 5B:176.640MHz | oui |
| NOSTALGIE | Métropolitain 1 | 9D:208.064MHz | oui |
| NOSTALGIE 60/70 | Métropolitain 1 | 9D:208.064MHz | oui |
| NOSTALGIE METZ | METZ 5A | 5A:174.928MHz | non |
| Nostalgie+ | HAINAUT 2 | 6C:185.360MHz | non |
| NOVA | REIMS 9A | 9A:202.928MHz | oui |
| NRADIO | REIMS 9A | 9A:202.928MHz | oui |
| NRJ | Métropolitain 1 | 9D:208.064MHz | oui |
| NRJ Belgique | HAINAUT 1 | 5B:176.640MHz | oui |
| NRJ METZ | METZ 5A | 9B:204.640MHz | oui |
| NRJ PARIS | PARIS 6A | 6A:181.936MHz | non |
| NRJ REIMS | REIMS 9B | 9B:204.640MHz | oui |
| NRJ+ | HAINAUT 2 | 6C:185.360MHz | non |
| ODR Media Player | CleroMux | 11C:220.352MHz | non |
| OUI FM dab+ | REIMS 9A | 9A:202.928MHz | oui |
| Phare FM | METZ 5A | 5A:174.928MHz | non |
| R J R | REIMS 9B | 9B:204.640MHz | non |
| RADIO CLASSIQUE | Métropolitain 1 | 9D:208.064MHz | oui |
| Radio Contact | HAINAUT 1 | 5B:176.640MHz | non |
| RADIO GRAFFITI'S | REIMS 9B | 9B:204.640MHz | non |
| RADIO MARIAFR | REIMS 9B | 9B:204.640MHz | oui |
| RADIO MAU-NAU | REIMS 9B | 9B:204.640MHz | oui |
| RADIO MELODIE | METZ 5A | 5A:174.928MHz | non |
| Radio Motown | CleroMux | 11C:220.352MHz | non |
| Radio Orient | PARIS 6A | 9A:202.928MHz | oui |
| RADIO PITCHOUN | REIMS 9B | 9B:204.640MHz | non |
| RFI PARIS | PARIS 6A | 6A:181.936MHz | non |
| RFM DAB+ | Métropolitain 2 | 8B:197.648MHz | non |
| RIRE ET CHANSONS | Métropolitain 1 | 9D:208.064MHz | oui |
| RMC | Métropolitain 2 | 9C:206.352MHz | oui |
| RTL | Métropolitain 1 | 9D:208.064MHz | oui |
| RTL RADIO | DBCST TEST | 7B:190.640MHz | oui |
| RTL2 DAB+ | Métropolitain 1 | 9D:208.064MHz | oui |
| RVM-REIMS | REIMS 9B | 9B:204.640MHz | non |
| SKYROCK | Métropolitain 1 | 9D:208.064MHz | oui |
| Skyrock Klassiks | DBCST TEST | 7B:190.640MHz | oui |
| Sud Radio | HAINAUT 2 | 6A:181.936MHz | non |
| SUD RADIO | REIMS 9A | 9A:202.928MHz | oui |
| Sud Radio BE | NAM-LUX 1 | 5B:176.640MHz | oui |
| Swiss Pop | DBCST TEST | 7B:190.640MHz | oui |
| TARMAC | HAINAUT 2 | 6C:185.360MHz | oui |
| Test | CleroMux | 11C:220.352MHz | non |
| TEST DAB+ TFL | EXPE TDF TFL 5A | 5A:174.928MHz | non |
| Tipik | HAINAUT 2 | 6C:185.360MHz | oui |
| TSF Jazz | REIMS 9A | 9A:202.928MHz | non |
| VIRGIN RADIO | REIMS 9B | 9B:204.640MHz | oui |
| Viva + | HAINAUT 1 | 5B:176.640MHz | oui |
| Viva Charleroi | HAINAUT 1 | 5C:178.352MHz | non |
| Viva Luxembourg | NAM-LUX 1 | 5B:176.640MHz | oui |
| Viva Mons | HAINAUT 1 | 5C:178.352MHz | non |
| Viva Namur | NAM-LUX 1 | 5B:176.640MHz | oui |
| Viva Sport Cha | HAINAUT 1 | 5C:178.352MHz | non |
| Viva Sport Lux | NAM-LUX 1 | 5B:176.640MHz | oui |
| Viva Sport Mons | HAINAUT 1 | 5C:178.352MHz | non |
| Viva Sport Nam | NAM-LUX 1 | 5B:176.640MHz | oui |
| zz | METZ 5A | 9B:204.640MHz | non |

</details>

#### Conséquences pour l’app : services actifs et présélections

- **Services actifs** : l’app construit et garde son propre catalogue. Pour chaque service, elle enregistre l’état (actif, sans son, « No Service »), la date de la vérification et la qualité. Une option « services actifs seulement » masque les autres. L’utilisateur peut trier et ranger ses stations, et ce tri prime sur l’ordre de l’ampli.
- **Revérification** : la réception varie. L’app propose un bouton « revérifier », ou une vérification quand l’ampli n’est pas utilisé, puisque chaque vérification change la station écoutée.
- **Lecture en un clic** : le seul accès direct à un service est une présélection (`TPANnn`). Jouer un service du catalogue qui n’est pas en présélection oblige à partir de la présélection la plus proche dans la liste, puis à envoyer des `TFANUP` un par un. C’est lent (environ 1 s par pas, plus le calage) et un « No Service » sur le chemin bloque tout. **Les stations à jouer en un clic doivent donc être en présélection.** 22 emplacements sont libres (35 à 56). L’app pourra proposer « enregistrer ce service dans la présélection n° X » (`TPANMEM`), toujours avec confirmation de l’utilisateur. Elle connaîtra alors le vrai nom de chaque présélection, ce qui règle le problème des noms d’`OPTPN ?`.

### Commandes testées

| Commande | Fonction | Résultat |
| --- | --- | --- |
| `PWON` / `PWSTANDBY` | Allumer ou mettre l’ampli en veille | **`PWON` fonctionne**, mais allume aussi la zone 2 et règle le volume sur `MV30`. `PWSTANDBY` non testé |
| `ZMON` / `ZMOFF` | Allumer ou éteindre la zone principale | **Fonctionne**. `ZMON` règle le volume sur `MV30`, `ZMOFF` désactive la sourdine. À préférer à `PWON` |
| `SITUNER` / `SITV` | Sélectionner la source Tuner ou TV | **Fonctionnent** : rafale d’environ 70 lignes d’état et réglages audio propres à chaque source. `SITUNER` reprend la dernière station |
| `TMANDAB` | Sélectionner la bande DAB | **Fonctionne** depuis la FM : revient sur la dernière station DAB écoutée et envoie `TPANnn` si c’était une présélection, puis les blocs `DA…` du calage (jusqu’à 20 s avant le son) |
| `TMANFM` | Sélectionner la bande FM | **Fonctionne depuis une station DAB stable** : renvoie `TPANOFF`, `TMANFM`, `TMANAUTO`, `TFANNAME` vide, `TFAN000000`, puis la fréquence environ 0,7 s plus tard. **Ignoré pendant un calage DAB.** Les syntaxes `TMFM`, `TMAN FM` et `TMANAM` sont sans effet |
| `TMANAUTO` / `TMANMANUAL` | Mode recherche ou pas à pas en FM | **Fonctionne**, voir la section FM |
| `TFANnnnnnn` | Fréquence FM directe | **Fonctionne** en FM. Hors bande : ignoré |
| `TFANUP` / `TFANDOWN` | Station suivante ou précédente | **DAB** : service suivant ou précédent dans l’ordre de `DAODR`. Envoie `TPANOFF` si une présélection était active. **Ignoré depuis l’état `No Service`.** **FM** : recherche ou pas de 50 kHz selon le mode |
| `TPAN01` à `TPAN34` | Rappeler une présélection | **Fonctionne**, y compris pour sortir de l’état `No Service`. Envoie l’événement `TPANnn`, puis les blocs `DA…` |
| `TPANUP` / `TPANDOWN` | Présélection suivante ou précédente | **Fonctionne**, en sautant les présélections marquées `OPTPSTUNER ON` |
| `TPANMEM` | Enregistrer la station courante dans une présélection | Non testé. Action d’écriture, à réserver à une demande explicite |
| `DAODR ALP` / `DAODR MLT` | Ordre alphabétique ou par multiplex | **Fonctionne**. Remis sur `ALP` après les essais |
| `MVUP` / `MVDOWN` / `MVxx` / `MVxx5` | Monter, baisser ou régler le volume | **Fonctionne**, par pas de 0,5 dB (testé entre `MV00` et `MV01`) |
| `MUON` / `MUOFF` | Activer ou couper la sourdine | **Fonctionne** |

## Suite des essais et première version

Fait : capture de `DA ?` sur des stations audibles, événements lors d’un changement de station, parcours des présélections, FM (recherche, pas à pas, fréquence directe, RDS), ordre par multiplex, saut des présélections, plusieurs clients, temps de réponse, volume et sourdine, changement de source, clics rapides, catalogue DAB (105 services), connexion inactive, mise en veille automatique et maintien en éveil, allumage et extinction. [Manuel Denon sur l’écoute DAB](https://manuals.denon.com/AVRX2800H/EU/fr/ZHOBSYafpgmimi.php)

Reste à faire :

1. Avec l’utilisateur devant l’ampli : vérifier que les changements de station et de source faits avec la télécommande arrivent aussi sur le port `23` (c’est confirmé pour le volume), lancer une recherche DAB complète depuis la télécommande en enregistrant les événements, et comparer à l’écran les multiplex et fréquences douteux.
2. Décider avec l’utilisateur s’il faut baisser le volume d’allumage (`SSVCTZMAPON 30`), pour que l’app puisse allumer l’ampli sans son.
3. Écouter sur le tuner l’effet de Dynamic Volume (`PSDYNVOL`), Dynamic EQ et Restorer (`PSRSTR`), avec l’utilisateur, pour choisir les réglages à proposer dans l’app.
4. Revérifier le catalogue DAB à un autre moment de la journée, et chercher les services cachés entre deux « No Service ».
5. Établir la signification de `MVMAX`, `OPSTS` et `TFANCMP`.
6. Tester `PWSTANDBY`, et une écoute FM de plus de 15 minutes sans requête.
7. Règles suivies par le serveur de l’interface (première version faite le 02/12/2026, voir plus bas). Un petit serveur sur une machine du réseau local dialogue avec le Denon en TCP et sert la page web à l’iPhone et à Windows. Points à respecter :
   - une connexion au port `23`, reconnexion automatique en cas de perte, et traitement de chaque ligne reçue comme une mise à jour d’état (les réponses aux autres clients arrivent aussi) ;
   - allumer et éteindre avec `ZMON` / `ZMOFF`, et prévoir le volume d’allumage `MV30` ;
   - interroger l’ampli régulièrement pendant l’utilisation (cela empêche la mise en veille), et cesser quand personne ne s’en sert ;
   - mettre en file les clics sur « station suivante » (un `TFANUP` à la fois), et proposer l’enregistrement en présélection pour les stations à jouer en un clic ;
   - commencer par l’état de l’ampli, la source, la bande, la station courante, le multiplex, la qualité, le volume, la sourdine, les boutons précédent et suivant, et les présélections ;
   - afficher « recherche en cours » après un changement de station, jusqu’à `DAINF` non vide ou `SYSDA AAC`, et ignorer `DAQUA` et `DAFRQ` pendant ce temps ;
   - vérifier chaque commande par l’événement attendu, car l’ampli ignore certaines commandes pendant un calage ou depuis `No Service`, sans renvoyer d’erreur ;
   - sortir automatiquement de l’état `No Service` ;
   - gérer les deux bandes : en FM, afficher `TFAN` et `TFANNAME` au lieu des champs `DA…`, et proposer la recherche, le pas à pas et la fréquence directe ;
   - relire `DA ?` régulièrement, puisque l’ampli n’envoie rien sans changement de station ;
   - ne pas se fier aux noms d’`OPTPN ?` : garder le vrai nom (`DASTN`) relevé lors du dernier rappel de chaque présélection ;
   - afficher les réglages qui changent le son de la radio (Dynamic Volume, Dynamic EQ, Restorer) ;
   - stocker les favoris de l’app localement, et afficher l’état de veille et les champs réellement disponibles.

## Interface web, première version (02/12/2026)

Code dans `server/` et `web/`, mode d’emploi dans `README.md`. Le serveur tourne sur le Pi (`192.168.1.163`), page sur le port `8095`. Il est écrit en Python sans dépendance, et le style de la page reprend celui de DABcast (`/opt/dabcast/web`).

### Fonctionnement

- **Une connexion au port `23`**, reconnectée automatiquement (délai doublé jusqu’à 30 s). Chaque ligne reçue met à jour l’état, qui est poussé aux pages ouvertes par un flux d’événements (`/api/events`). Les actions passent par `/api/action`, avec une liste fermée d’actions : aucune commande brute ne peut être envoyée depuis la page.
- **Calage** : « Recherche… » dès qu’un nouveau `DASTN` arrive. La station est calée sur `DAINF` non vide ou `SYSDA AAC`. Au bout de 25 s sans calage, elle passe en « signal faible ». Pendant le calage, le multiplex, le canal et la qualité ne sont pas affichés.
- **Accents** : l’ampli remplace les caractères accentués par des espaces. Le serveur rétablit le nom quand il le connaît déjà (relevés et catalogue), par exemple `M tropolitain 1` → Métropolitain 1.
- **Station suivante ou précédente** : clics mis en file. Un `TFANUP` est envoyé, puis le suivant seulement 0,3 s après l’arrivée du nouveau `DASTN` (4 s au maximum). En FM, la recherche est finie quand les événements `TFAN…` cessent depuis 1,2 s. Depuis « No Service », ◀◀ et ▶▶ rappellent la dernière présélection, seule façon d’en sortir.
- **Jouer un service qui n’est pas en présélection** : le serveur connaît l’ordre réel des services dans l’ampli, en ordre alphabétique (`DAODR ALP`) et par multiplex (`DAODR MLT`). Cet ordre ne suit pas un tri simple, il vient des parcours du 01/12/2026 (`data/walks/`, extraits par `tools/order_from_walks.py` dans `data/dab_order.json`) : 81 liens en ordre alphabétique, 29 par multiplex. Le serveur cherche le chemin le plus court depuis la station en cours ou une présélection, en changeant d’ordre si besoin, puis envoie les pas un à un en vérifiant chaque `DASTN`. Si la station obtenue n’est pas celle prévue, il note le nouveau lien et recalcule le chemin (trois fois au plus). Il s’arrête sur « No Service ». À la fin, il remet l’ordre d’origine. Chaque pas observé, y compris avec ◀◀ ▶▶, complète l’ordre connu. Sur les relevés, tous les services du catalogue sont accessibles en 6 pas au plus (1,6 en moyenne), soit quelques secondes. Une autre action de station interrompt la navigation. Essayé sur le simulateur seulement. À vérifier sur l’ampli : `DAODR` garde-t-il la station en cours quand on change d’ordre ?
- **Bascule en FM** : `TMANFM` étant ignoré pendant un calage, le serveur attend le calage et réessaie une fois. `TFAN000000`, envoyé pendant la bascule, est ignoré.
- **Un clic sur une station depuis la TV** envoie d’abord `SITUNER`, attend l’événement `SITUNER` puis 1,5 s, et rappelle la station. L’app refuse de jouer une station quand l’ampli est éteint : elle ne l’allume jamais d’elle-même, à cause du volume d’allumage `MV30`.
- **Volume** : plafond réglable dans l’app (par défaut `MV60`, -20 dB). Aucune commande au-dessus n’est envoyée, ni par le curseur ni par +.
- **Relecture** : sur le tuner uniquement. Toutes les 5 s (2 s pendant un calage) tant qu’une page est ouverte et qu’une action a eu lieu dans les 10 dernières minutes, pour suivre la qualité. Puis toutes les 30 s (la fréquence vérifiée le 01/12) pendant la durée de maintien en éveil réglée dans l’app (3 h par défaut, « jamais » possible), ce qui empêche la veille automatique. Au-delà, plus aucune requête : l’ampli se met en veille normalement.
- **Données** : `data/seed.json` (présélections, catalogue et FM relevés, générés depuis ce fichier par `tools/seed_from_codex.py`). `data/store.json` (non versionné) garde les favoris, les réglages de l’app, le catalogue à jour (état, qualité et date à chaque station calée) et le vrai nom de chaque présélection, appris à chaque rappel.
- **Simulateur** : `tools/fake_denon.py` reproduit les comportements relevés (calage en plusieurs blocs, « No Service », `TFANUP` ignoré pendant un changement, `TMANFM` ignoré pendant un calage, `MV30` à l’allumage). Les essais de la logique ont été faits sur le simulateur. Sur l’ampli réel, seules les requêtes de lecture du démarrage ont été envoyées.

### Observé en branchant le serveur sur l’ampli (source TV)

- Sur la source TV, `DA ?` renvoie un bloc vide (`DASTN` vide, `DAQUA 100`) alors que `TPAN01` est actif : le tuner ne reçoit rien tant qu’il n’est pas la source. La page affiche alors « Source TV ».
- `MVMAX 85` avec `MV455` sur la TV : nouvelle valeur de `MVMAX`, toujours inexpliquée.
- Lignes reçues en réponse à `SI?` et `MS?` sur la TV, non utilisées : `SVOFF`, `SVGAME1`, `VSSCHOFF`, `VSVPMAUTO`, `OPALSSET ON`, `OPALSDSP ON`, `OPALSVAL 046` (le réglage de synchronisation audio à 46 ms), `PSDRC OFF`, `PSLFE 00`, `PSBAS 50`, `PSTRE 50`, `OPINFINS…`, `OPINFASP…`.

### Recherche DAB complète lancée à la télécommande (02/12/2026, 21:07)

Enregistrée par une connexion passive au port `23` pendant que l’utilisateur la lançait depuis le menu :

| Heure | Événements |
| --- | --- |
| 21:07:23 à 21:07:39 | `MNMEN ON` / `MNMEN OFF` à l’ouverture et à la fermeture du menu. Aucune ligne n’indique la position dans le menu |
| 21:08:18 à 21:09:29 | Environ 70 s de blocs `DA…` vides (`DASTN` vide, `DAQUA 100`). Ni progression, ni canal balayé, ni nombre de services |
| 21:09:29 | Fin : calage sur un service (`DASTN  VIRGIN RADIO`, avec une espace en tête) et `TPANOFF` |

Conséquences :

- **Aucune commande de recherche n’a été trouvée.** L’ampli ne renvoie ni les touches de la télécommande ni le contenu du menu. L’API de l’interface web de l’ampli (port `11080`, `ajax/control/get_config?type=10`) ne contient pas non plus de recherche : seulement la bande, les 56 présélections (`ChList`), l’ordre, la compression (`DRC`) et le nom de la station en cours. Piloter le menu à l’aveugle avec les commandes `MN…` serait risqué (la présélection automatique FM est dans les mêmes menus) : non retenu.
- L’app peut **détecter** une recherche faite à la télécommande (`MNMEN`, puis plus de 20 s sans `DASTN`, puis un service et `TPANOFF`) et proposer ensuite de mettre à jour son catalogue. Pas encore fait.
- **Les nouveaux services ne sont ajoutés qu’à la recherche complète.** Le service « Crooner Chrismas » ajouté par l’utilisateur au multiplex 7B est apparu dans la liste après la recherche, juste avant CROONER RADIO dans l’ordre alphabétique (`TFANDOWN` depuis la présélection 22 : CROONER RADIO → Crooner Chrismas → Contact MAX). Il est aussi apparu deux services inconnus du catalogue : Direct FM Nancy (multiplex `NANCY 8D6A`, canal 6A) et « EDI ODR MEDIA PL ».
- **La recherche change l’ordre de la liste.** Le premier essai de navigation réelle vers NRJ+ après la recherche a échoué (voir ci-dessous). L’ordre de `data/dab_order.json` reste utile, mais se corrige au fil des pas observés.

### Premier essai de la navigation sur l’ampli (02/12/2026)

Premier essai : échec, arrêt sur NRJ METZ au lieu de NRJ+. Deux défauts, corrigés :

- `TFANDOWN`, envoyé 0,5 s après le rappel de la présélection 30, a été ignoré pendant le calage, puis l’ampli a renvoyé le même nom. Le serveur comptait tout nouveau `DASTN` comme un pas accompli. Désormais, seul un nom **différent** de celui de départ compte. Sans nom différent en 2,5 s, le serveur attend la fin du calage (12 s au plus) et réessaie une fois.
- Le serveur avait appris des liens d’un service vers lui-même (« OUI FM dab+ → OUI FM dab+ »). Ils sont maintenant refusés et purgés au démarrage.

Après correction : NRJ+ atteinte en 1,8 s depuis ODR Media Player.

### Parcours de la liste depuis l’app (02/12/2026)

Onglet « Services DAB », boutons « Actualiser la liste » (environ 1 s par service) et « Vérifier la réception » (attend le calage de chaque service, 12 s au plus). Sous sourdine, avec retour à la station, à la sourdine et à l’ordre d’origine. Tout autre clic de station l’interrompt et laisse la station choisie.

Premier parcours réel, juste après la recherche complète de 21:08 :

- **Ordre alphabétique : tour complet de la liste, 128 services en environ 70 s, sans aucun « No Service ».** La recherche a donc purgé les anciens services. Depuis la présélection la plus proche, tout service est accessible en 6 pas au plus (1,6 en moyenne).
- **21 services nouveaux** par rapport au catalogue du 01/12 : Big Cactus Radio, EDI ODR MEDIA PL, `Fr quence 3 Gold`, FRANCE MAGHREB 2, FUEGO, Fun Radio, ICI SUD LORRAINE, ItaloPower!, JAZZ RADIO, Joe Gold, KINK, L’essentiel 2, `La 1 re`, La Station B, LN RADIO, LOR’FM, MAGNUM LA RADIO, MaXXima, RADIO RDM, RCF LORRAINE, RPL-INFO-CULTURE. Aucun service ancien n’a disparu. Les noms accentués restent incomplets, puisque l’ampli remplace chaque accent par une espace.
- **L’ordre par multiplex ne forme pas une boucle unique.** Depuis Crooner Chrismas, `TFANUP` donnait « No Service », et `TFANDOWN` tournait en rond dans les 12 services du multiplex 7B (CROONER RADIO → La Station B → FG REMIX → … → Swiss Pop → CROONER RADIO). Le parcours se limite donc à l’ordre alphabétique. Après un tour complet, l’ancien ordre par multiplex est effacé, et la navigation n’utilise plus que l’ordre alphabétique.
- Défaut corrigé : le retour à la station de départ démarrait avant que l’ampli confirme `DAODR ALP`, et la navigation remettait alors `DAODR MLT`. Chaque `DAODR` attend maintenant la réponse de l’ampli, et le parcours indique l’ordre à rétablir. L’ordre a été remis à la main sur `ALP`.
- Défaut corrigé : au redémarrage, le serveur réinjectait l’ordre du 01/12 (`data/dab_order.json`) par-dessus l’ordre relevé. Ce fichier ne sert plus qu’au premier lancement.

### Recherche détectée et actualisation automatique (02/12/2026)

- **Détection** : sur le tuner en DAB, si le menu de l’ampli a été ouvert (`MNMEN ON`) dans les 10 dernières minutes et qu’aucun nom de service n’arrive pendant plus de 20 s, l’app considère qu’une recherche est en cours. Un bandeau jaune « Recherche DAB en cours sur l’ampli… » s’affiche sur tous les appareils. Le seuil laisse de la marge : la recherche du 02/12 a duré environ 70 s sans nom, alors qu’un changement de station ne laisse le nom vide que moins d’une seconde.
- **Fin de la recherche** (un nom de service réapparaît) : l’app attend 3 s, puis, sous sourdine, actualise la liste (parcours rapide) et relit les présélections. Le bandeau suit l’avancement, puis affiche le bilan (services, nouveaux, présélections relues) avec un bouton pour le fermer. Tout clic de station interrompt l’actualisation.
- **Relecture des présélections** (aussi par un bouton dans l’onglet Présélections) : `OPTPSTUNER ?` donne les présélections utilisées (`OFF`), chacune est rappelée (`TPANnn`) jusqu’au premier `DASTN` non vide, dont le nom remplace l’ancien. Les présélections sautées disparaissent de l’app.
- Essayé sur le simulateur (recherche factice `XSCAN`), pas encore sur l’ampli. La « Réinitialisation DAB » du menu relance une recherche d’après le manuel : elle devrait être détectée de la même façon, à vérifier.

### Reste à faire pour l’interface

1. Lancer « Vérifier la réception » pour connaître l’état des 21 nouveaux services (actuellement « Non vérifié »).
2. Détecter une recherche faite à la télécommande et proposer d’actualiser la liste.
3. Essayer la page sur l’ampli avec l’utilisateur : présélections, suivant et précédent, FM, volume, réglages audio (`PSRSTR MODE1` à `MODE3` n’ont jamais été envoyés à l’ampli).
2. Vérifier qu’une relecture de `TFANNAME?` empêche aussi la veille en FM (vérifié seulement avec `DA ?` en DAB).
3. Vérifier la navigation vers un service hors présélection sur l’ampli, en particulier le changement d’ordre `DAODR` pendant l’écoute.
4. Enregistrer un service en présélection (`TPANMEM01` à `TPANMEM56`), avec l’accord de l’utilisateur, pour un accès direct aux services les plus écoutés.
5. ~~Installer le service~~ : fait le 03/12/2026, en service utilisateur systemd (`deploy/denon-control.user.service`, mode « linger » déjà actif). Relance automatique vérifiée après un arrêt forcé.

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

### Commandes testées

| Commande | Fonction | Résultat |
| --- | --- | --- |
| `PWON` / `PWSTANDBY` | Allumer ou mettre l’ampli en veille | Non testé |
| `SITUNER` / `SITV` | Sélectionner la source Tuner ou TV | Non testé dans ces essais. Une version précédente de l’app permettait déjà de choisir TV et FM |
| `TMANDAB` | Sélectionner la bande DAB | **Fonctionne** depuis la FM : revient sur la dernière station DAB écoutée et envoie `TPANnn` si c’était une présélection, puis les blocs `DA…` du calage (jusqu’à 20 s avant le son) |
| `TMANFM` | Sélectionner la bande FM | **Fonctionne depuis une station DAB stable** : renvoie `TPANOFF`, `TMANFM`, `TMANAUTO`, `TFANNAME` vide, `TFAN000000`, puis la fréquence environ 0,7 s plus tard. **Ignoré pendant un calage DAB.** Les syntaxes `TMFM`, `TMAN FM` et `TMANAM` sont sans effet |
| `TMANAUTO` / `TMANMANUAL` | Mode recherche ou pas à pas en FM | **Fonctionne**, voir la section FM |
| `TFANnnnnnn` | Fréquence FM directe | **Fonctionne** en FM. Hors bande : ignoré |
| `TFANUP` / `TFANDOWN` | Station suivante ou précédente | **DAB** : service suivant ou précédent dans l’ordre de `DAODR`. Envoie `TPANOFF` si une présélection était active. **Ignoré depuis l’état `No Service`.** **FM** : recherche ou pas de 50 kHz selon le mode |
| `TPAN01` à `TPAN34` | Rappeler une présélection | **Fonctionne**, y compris pour sortir de l’état `No Service`. Envoie l’événement `TPANnn`, puis les blocs `DA…` |
| `TPANUP` / `TPANDOWN` | Présélection suivante ou précédente | **Fonctionne**, en sautant les présélections marquées `OPTPSTUNER ON` |
| `TPANMEM` | Enregistrer la station courante dans une présélection | Non testé. Action d’écriture, à réserver à une demande explicite |
| `DAODR ALP` / `DAODR MLT` | Ordre alphabétique ou par multiplex | **Fonctionne**. Remis sur `ALP` après les essais |
| `MVUP` / `MVDOWN` / `MVxx` | Monter, baisser ou régler le volume | Non testé |
| `MUON` / `MUOFF` | Activer ou couper la sourdine | Non testé |

## Suite des essais et première version

Fait : capture de `DA ?` sur des stations audibles, événements lors d’un changement de station, parcours des présélections, FM (recherche, pas à pas, fréquence directe, RDS), ordre par multiplex, saut des présélections, plusieurs clients, temps de réponse. [Manuel Denon sur l’écoute DAB](https://manuals.denon.com/AVRX2800H/EU/fr/ZHOBSYafpgmimi.php)

Reste à faire :

1. Terminer le catalogue DAB en gérant l’état `No Service`, si possible à plusieurs moments de la journée pour comparer la réception.
2. Tester les commandes actives qu’un utilisateur enchaîne vite (clics répétés sur « suivant » ou sur les présélections), pour savoir si l’ampli les met en file, en ignore ou n’applique que la dernière.
3. Tester le volume et la sourdine à très bas niveau (`MV00` à quelques crans au plus), et le format des réponses à `MVUP` et `MVDOWN` (pas de 0,5 dB).
4. Tester la sélection des sources (`SITUNER`, `SITV`) et l’alimentation (`PWON`, `PWSTANDBY`, `ZMON`, `ZMOFF`), avec le délai d’au moins 1 s après `PWON`, et les événements envoyés.
5. Vérifier que l’ampli envoie bien les événements quand on change de station, de volume ou de source avec la télécommande, et que la mise en veille automatique ne coupe pas le tuner.
6. Avec l’utilisateur devant l’ampli : lancer une recherche DAB complète depuis la télécommande en enregistrant les événements, et comparer à l’écran les multiplex et fréquences incohérents (présélections 09 et 22). [Manuel Denon sur le tuner](https://manuals.denon.com/AVRX2800H/EU/fr/ZHOBSYtabkmgxx.php)
7. Prévoir un petit serveur sur une machine du réseau local, qui dialogue avec le Denon en TCP et sert la page web à l’iPhone et à Windows. Points à respecter :
   - une connexion au port `23`, reconnexion automatique en cas de perte, et traitement de chaque ligne reçue comme une mise à jour d’état (les réponses aux autres clients arrivent aussi) ;
   - commencer par l’état de l’ampli, la source, la bande, la station courante, le multiplex, la qualité, le volume, la sourdine, les boutons précédent et suivant, et les présélections ;
   - afficher « recherche en cours » après un changement de station, jusqu’à `DAINF` non vide ou `SYSDA AAC`, et ignorer `DAQUA` et `DAFRQ` pendant ce temps ;
   - vérifier chaque commande par l’événement attendu, car l’ampli ignore certaines commandes pendant un calage ou depuis `No Service`, sans renvoyer d’erreur ;
   - sortir automatiquement de l’état `No Service` ;
   - gérer les deux bandes : en FM, afficher `TFAN` et `TFANNAME` au lieu des champs `DA…`, et proposer la recherche, le pas à pas et la fréquence directe ;
   - relire `DA ?` régulièrement, puisque l’ampli n’envoie rien sans changement de station ;
   - ne pas se fier aux noms d’`OPTPN ?` : garder le vrai nom (`DASTN`) relevé lors du dernier rappel de chaque présélection ;
   - afficher les réglages qui changent le son de la radio (Dynamic Volume, Dynamic EQ, Restorer) ;
   - stocker les favoris de l’app localement, et afficher l’état de veille et les champs réellement disponibles.

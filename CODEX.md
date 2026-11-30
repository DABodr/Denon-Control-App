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

### Commandes testées

| Commande | Fonction | Résultat le 30/11/2026 |
| --- | --- | --- |
| `PWON` / `PWSTANDBY` | Allumer ou mettre l’ampli en veille | Non testé |
| `SITUNER` / `SITV` | Sélectionner la source Tuner ou TV | Non testé dans ces essais, l’ampli était déjà sur Tuner. Une version précédente de l’app permettait déjà de choisir TV et FM. `SITV` correspond à l’état relevé en veille |
| `TMANDAB` | Sélectionner la bande DAB | **Fonctionne** depuis la FM : revient sur la dernière station DAB écoutée et envoie `TPANnn` si c’était une présélection (`TPAN01`), puis les blocs `DA…` du calage |
| `TMANFM` | Sélectionner la bande FM | **Fonctionne depuis une station DAB stable** : renvoie `TPANOFF`, `TMANFM`, `TMANAUTO`, `TFANNAME` vide, `TFAN000000`, puis `TFAN008860` environ 0,7 s plus tard. **Ignoré pendant un calage DAB.** Les syntaxes `TMFM`, `TMAN FM` et `TMANAM` sont sans effet |
| `TFANUP` / `TFANDOWN` | Station suivante ou précédente | **Fonctionne en DAB** : service suivant ou précédent dans l’ordre de `DAODR` (alphabétique : NOSTALGIE → NOSTALGIE 60/70 → Nostalgie+). Envoie `TPANOFF` si une présélection était active. Un premier `TFANUP` a mené à `DASTN No Service` (service listé mais non reçu), et `TFANDOWN` a été ignoré depuis cet état. En FM, l’effet de `TFANUP` et `TFANDOWN` (pas de fréquence ou recherche, selon `TMANAUTO` ou `TMANMANUAL`) n’a pas été testé |
| `TPAN01` à `TPAN34` | Rappeler une présélection | **Fonctionne**. Envoie l’événement `TPANnn`, puis les blocs `DA…` décrits plus haut |
| `TPANUP` / `TPANDOWN` | Présélection suivante ou précédente | **Fonctionne** (`TPAN10` → `TPAN11` → `TPAN10`) |
| `TPANMEM` | Enregistrer la station courante dans une présélection | Non testé. Action d’écriture, à réserver à une demande explicite |
| `MVUP` / `MVDOWN` / `MVxx` | Monter, baisser ou régler le volume | Non testé |
| `MUON` / `MUOFF` | Activer ou couper la sourdine | Non testé |
| `DAODR ALP` / `DAODR MLT` | Trier les stations par ordre alphabétique ou par multiplex | Non testé |

La syntaxe de ce tableau vient du tableau des commandes du PDF, sauf `TPANUP`, `TPANDOWN`, `TPANMEM`, `MV…` et `MU…`, qui viennent de la connaissance générale du protocole Denon et restent à vérifier dans le PDF. Les espaces de `DA ?`, `DAODR ?` et `DADRC ?` ont été confirmés sur l’ampli. [Spécification Denon, commandes du tuner](https://allonis.com/media/kunena/attachments/814/DenonFY23-CY2022_AVR_PROTOCOL_V0221.pdf#page=8)

## Suite des essais et première version

1. ~~Capturer `DA ?` sur une station DAB audible~~ : fait le 30/11/2026, voir plus haut. [Manuel Denon sur l’écoute DAB](https://manuals.denon.com/AVRX2800H/EU/fr/ZHOBSYafpgmimi.php)
2. ~~Vérifier les événements lors d’un changement de station et d’un rappel de présélection~~ : fait. Les 34 présélections sont en DAB.
3. En FM (`TMANFM`, depuis une station DAB stable), tester une station avec RDS pour connaître le format de `TFANNAME`, l’effet de `TFANUP` et `TFANDOWN` en mode `TMANAUTO` et `TMANMANUAL`, et le réglage direct de fréquence. Vérifier si rappeler une présélection DAB depuis la FM ramène directement en DAB (testé seulement avec `TMANDAB`). [Manuel Denon sur le tuner](https://manuals.denon.com/AVRX2800H/EU/fr/ZHOBSYtabkmgxx.php)
4. Comparer avec l’écran de l’ampli les multiplex et fréquences incohérents (présélections 09 et 22) et les six présélections sans son.
5. Tester `DAODR MLT` (puis revenir à `ALP`) pour voir l’effet sur l’ordre de `TFANUP`, et vérifier `OPTPSTUNER` (saut de présélection).
6. Il n’existe toujours pas de commande pour lire la liste complète des services DAB, ni sur le port `23` ni sur le port `8080`. Le catalogue peut se constituer en parcourant les services avec `TFANUP` et en attendant `DAINF` à chaque fois, ce qui prend plusieurs minutes et change la station écoutée. Convenir de cet essai avant de le lancer. Garder la recherche automatique et l’écriture des présélections pour des actions explicites.
7. Prévoir un petit serveur sur une machine du réseau local, qui dialogue avec le Denon en TCP et sert la page web à l’iPhone et à Windows. Points à respecter :
   - garder une seule connexion au port `23` et se reconnecter en cas de perte ;
   - commencer par l’état de l’ampli, la station courante, le multiplex, la qualité, le volume, la sourdine, les boutons précédent et suivant, et les présélections ;
   - afficher « recherche en cours » après un changement de station, jusqu’à `DAINF` non vide ou `SYSDA AAC`, et ignorer `DAQUA` et `DAFRQ` pendant ce temps ;
   - vérifier chaque commande par l’événement attendu, car l’ampli ignore certaines commandes pendant un calage sans renvoyer d’erreur ;
   - gérer les deux bandes : en FM, afficher `TFAN` et `TFANNAME` au lieu des champs `DA…` ;
   - relire `DA ?` régulièrement, puisque l’ampli n’envoie rien sans changement de station ;
   - ne pas se fier aux noms d’`OPTPN ?` : garder dans l’app le vrai nom (`DASTN`) relevé lors du dernier rappel de chaque présélection, en utilisant le tableau ci-dessus comme point de départ ;
   - stocker les favoris de l’app localement, et afficher l’état de veille et les champs réellement disponibles.

Le port `1255` correspond à une interface HEOS distincte dans la documentation Denon. Aucun essai HEOS n’a été réalisé et son intérêt pour le tuner intégré reste à établir. [Spécification HEOS de Denon](https://assets.denon.com/documentmaster/us/heos_cli_protocolspecification-version.pdf#page=5)

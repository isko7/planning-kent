# Planning KENT — Transports KENT

Application interne pour créer, stocker, modifier et envoyer les **Ordres
de Mission (OM)** et **Billets Collectifs (BC)** de Transports KENT, à
partir des chauffeurs, véhicules et clients enregistrés.

Déployée sur **Vercel** (fonctions serverless), base **MySQL**.

## Ce que ça fait

- **Connexion obligatoire, trois niveaux de droits** : toute l'application
  est protégée par un identifiant / mot de passe. Les seuls comptes sont des
  **fiches chauffeur** : dans *Personnel*, cocher « Autoriser ce chauffeur à
  se connecter » et lui donner un identifiant + un mot de passe. Un chauffeur
  sans accès n'a aucun compte — il reçoit seulement ses ordres de mission par
  email.
  - **chauffeur** : consulte, en **lecture seule**, son planning et ses
    propres ordres de mission (détail + PDF). Les écrans Personnel /
    Véhicules / Clients / Templates lui sont fermés et masqués du menu ;
    les OM des autres chauffeurs répondent 404.
  - **plan de ramassage** : n'accède qu'à l'écran *Plan de ramassage*
    (navettes et itinéraire le plus court) ; c'est la seule entrée de son
    menu et sa page d'arrivée. Le bouton « Créer OM » lui est masqué (créer
    un ordre de mission reste réservé aux administrateurs). Ce compte n'a
    pas besoin d'être chauffeur : la case « Chauffeur » de sa fiche peut
    rester décochée, il n'apparaît alors ni dans le choix du chauffeur des
    missions ni sur le planning.
  - **administrateur** (droits « Administrateur » de la fiche) : accès
    complet, y compris la gestion des accès. Il peut **réinitialiser le mot
    de passe** d'un chauffeur d'un bouton : le mot de passe redevient
    l'identifiant, et un nouveau est exigé à la connexion suivante.
- **Chauffeurs / Véhicules / Clients** : liste + fiche + CRUD complet. Ils
  alimentent les menus déroulants partout où ils sont utilisés. L'adresse
  d'un client se cherche comme les arrêts d'un BC (Google Maps ou Base
  Adresse Nationale, selon le réglage « Recherche d'adresse ») : le choix
  remplit aussi le code postal et la ville — sur la fiche client comme dans
  la création rapide du formulaire d'ordre de mission.
- **Prix masquable** : sur la fiche d'un OM, un bouton réservé aux
  administrateurs, à côté du prix, bascule entre « Affiché » et
  « Masqué ». Masqué, le prix disparaît du **PDF** (pour tout le monde —
  c'est le document qui part au chauffeur et à l'agence) et des écrans
  pour les **non-administrateurs**. Un administrateur continue de le voir
  dans l'application, barré, pour repérer d'un coup d'oeil qu'il ne part
  pas. Le gabarit du billet collectif dispose de la variable
  `show_price` ; un gabarit personnalisé qui l'ignore reçoit de toute
  façon un `price` vide. Le même bouton figure dans le formulaire de
  création / modification, à côté du champ Prix, et le réglage s'y
  enregistre avec la mission. La duplication d'un OM le conserve.
- **Créer le retour** : les arrêts sont repris dans l'ordre inverse et
  replanifiés à partir de la date et de l'heure données, et les heures des
  trajets sont **recalculées depuis ces arrêts** — comme le ferait le
  bouton « Générer les trajets depuis les arrêts ». Un décalage uniforme
  ne marcherait pas : les trajets du retour sont ceux de l'aller pris à
  l'envers, leurs heures d'origine n'ont plus de sens dans ce sens-là.
  L'attente des clients à l'aéroport suit le sens : celle de l'aller (après
  une prise en charge à l'aéroport) est retirée du retour, où elle suivrait
  la dépose, et le retour qui commence à l'aéroport reçoit la sienne.
- **Envoyer l'itinéraire** : sur la fiche d'un OM déjà envoyé à son
  chauffeur, un bouton **jaune, réduit à sa boussole**, à la droite des
  deux envois (bleu pour l'intérim, rouge pour le chauffeur), envoie le
  lien Google Maps de la mission **en
  réponse à cet email-là** (même objet précédé de « Re: »), pour que le
  chauffeur retrouve les deux au même endroit dans sa boîte. Le bouton ne
  dépend pas de la case « Envoyer l'itinéraire » de la fiche du chauffeur,
  qui ne règle que la ligne ajoutée d'office à l'ordre de mission.
  L'email porte le trajet complet dans un bouton « Itinéraire complet —
  Google Maps », puis les arrêts **numérotés, chacun étant une pastille
  cliquable qui ouvre Waze** : Waze ne sait pas enchaîner plusieurs
  destinations dans une URL, un lien unique ne couvrirait qu'une partie du
  trajet. **L'email d'ordre de mission porte le même bloc** quand la case
  « Envoyer l'itinéraire » est cochée sur la fiche du chauffeur. La mise
  en forme HTML des emails repose sur des blocs à marges fixes
  (`email_service._body_to_html`) et non sur des `<br>` empilés, qui
  donnaient des écarts irréguliers d'un client de messagerie à l'autre.
- **Itinéraires sur un OM** (administrateurs), sur la fiche comme dans le
  formulaire de création / modification : sous chaque trajet
  « départ → arrivée » du tableau *Trajets*, les deux boutons d'estimation
  — **⏱ TomTom** (serveur, clé jamais exposée) et **🗺 Maps** (Distance
  Matrix, dans le navigateur) — suivis d'un **↗ Ouvrir** qui lance ce
  trajet-là dans Google Maps. Sous le tableau, **🗺 Ouvrir l'itinéraire
  complet dans Maps** enchaîne toute la mission, arrêts intermédiaires en
  waypoints. Les points de contrôle et les pauses n'ont ni bouton ni lien :
  ce ne sont pas des trajets. À la différence du lien envoyé au chauffeur,
  le **dépôt de départ figure dans l'URL** — il n'y a personne à
  géolocaliser derrière l'écran.

  La fiche calcule ses liens au rendu (`routing.build_maps_url`) ; le
  formulaire, où le libellé change sous les doigts, les **refait à chaque
  frappe** dans le navigateur (`maps_links.js`, même règle, mêmes URL) et
  les masque tant qu'il n'y a rien à ouvrir. L'estimation, elle, ne fait
  qu'afficher : sur la fiche rien n'est enregistré (les kilomètres du récap
  restent ceux estimés à la saisie), et l'API Google Maps n'y est chargée
  qu'au premier clic sur « Maps », la fiche étant l'écran le plus ouvert de
  l'application.
- **Trois onglets sur la liste des OM** : *À venir*, *Missions passées* et
  *Missions archivées*. Les envois par email ne sont proposés que sur les
  missions à venir ; l'onglet des missions passées offre à la place un
  bouton **Archiver** (contour orange) qui range la sélection dans l'onglet
  *Missions archivées*, d'où **Désarchiver** la ramène. Rien n'est supprimé
  (colonne `missions.archived_at`), et le planning continue d'afficher les
  missions archivées.
- **Barre de navigation** : Planning, Ordres de mission, Suivi de vol, Devis, *Paramétrage*, Plan de ramassage. *Paramétrage* est un menu déroulant qui
  réunit les écrans de référence, par groupes séparés d'un trait :
  **Personnel** et **Véhicules**, **Clients** et **Partenaires**, puis
  **Adresses** et **Templates**. Ce n'est qu'un regroupement de la barre —
  les écrans restent distincts. La pastille d'alerte des contrôles
  techniques remonte sur « Paramétrage » tant que le menu est replié.
- **Partenaires** : les agences d'intérim (nom, téléphone, email, modèle
  d'email). Une fiche *Personnel* se rattache à l'une d'elles par son champ
  « Intérim ». C'est cette agence qui fournit le destinataire et le texte
  pré-remplis du bouton « Envoyer à l'intérim » de la liste des ordres de
  mission — il n'y a plus d'adresse figée dans le `.env`. Le modèle accepte
  trois marqueurs : `{noms}` (les chauffeurs concernés), `{missions}` (le
  récapitulatif dates / horaires) et `{societe}`. Objet et message restent
  modifiables avant chaque envoi. Quand la sélection couvre **plusieurs
  agences**, les missions sont regroupées par agence : **un email par
  agence**, avec seulement ses propres ordres de mission en pièces jointes.
  Une mission dont le chauffeur n'a pas d'intérim n'a pas de destinataire :
  le bouton disparaît de sa fiche, et se désactive dans la liste dès qu'une
  telle mission est cochée (en nommant lesquelles).
  Chaque agence part indépendamment — l'échec de l'une n'empêche pas les
  autres, et seules les missions réellement envoyées sont marquées.
- **Adresses : « Ville, adresse » partout** — arrêts, trajets, PDF, emails,
  récap de facturation, Plan de Ramassage, navettes, devis, suggestions. Un
  lieu tapé ou enregistré dans l'autre ordre (« 1 rue de l'Exemple,
  Exempleville ») est remis dans celui-là : en quittant le champ, et à
  l'ouverture d'un OM plus ancien. La **ville n'est pas devinée d'après les
  virgules** quand elle est connue : la colonne Ville d'un arrêt, la commune
  donnée par la suggestion choisie, la fenêtre du point GPS. Elle est gardée
  avec le trajet (`mission_legs.from_city` / `to_city`), si bien que
  « Exempleville, 12, rue de l'Exemple, bât. C » se coupe toujours au bon
  endroit. À défaut seulement, le texte est lu (`utils.split_line`) : code
  postal d'abord, puis le bout qui peut être une commune — ni numéro, ni mot
  de voie ou de lieu ; s'il n'y en a pas, l'adresse reste entière. Google
  Maps, TomTom, Waze et la BAN reçoivent, eux, l'ordre postal
  (« adresse, ville »), avec le code postal de la suggestion choisie dans le
  Plan de Ramassage et les devis. Restent en lignes séparées l'en-tête de
  l'entreprise et le bloc client du BC.
- **Adresses prédéfinies** (menu *Adresses*, administrateurs) : des lieux
  nommés — une gare, un terminal d'aéroport, un lycée — avec leur adresse,
  cherchée comme ailleurs (Google Maps ou Base Adresse Nationale), et leurs
  **coordonnées GPS** : posées par le choix de l'adresse, ajustables sur une
  carte (un clic, ou le repère glissé jusqu'à l'entrée du parking), ou
  collées depuis Google Maps. Un nom d'adresse s'utilise **comme « Dépôt
  KENT »** : dans les arrêts d'un ordre de mission et dans les champs du Plan
  de Ramassage (itinéraire, navettes, destination), les adresses prédéfinies
  passent **en tête des suggestions** et s'écrivent « Ville, Lieu ». Dans un
  arrêt d'ordre de mission, le nom se répartit entre Ville et Adresse : un
  nom **« Ville - Lieu »** se coupe à son « - » (« Exempleville - Gare »
  donne Exempleville en Ville, Gare en Adresse) ; un autre nom va en
  Adresse, avec la commune de son adresse en Ville. Les trajets générés
  reprennent « Ville, Lieu », et « Créer OM » depuis le Plan de Ramassage
  répartit les noms de la même façon. Au moment de parler à **Google Maps,
  TomTom ou Waze** (liens d'itinéraire, estimations de durée, emails au
  chauffeur, calculs du Plan de Ramassage), le nom cède la place aux
  **coordonnées GPS** — le point exact, sans recherche — ou à défaut à
  l'adresse. La règle est la même côté serveur (`app/places.py`, utilisé
  par `routing.py`) et dans le navigateur (`static/js/places.js`). Une
  adresse nommée « Dépôt KENT » remplace celle de l'entreprise pour le
  dépôt. Renommer une adresse détache les trajets déjà saisis avec l'ancien
  nom : ils redeviennent une adresse ordinaire.
- **Point GPS d'un arrêt** (formulaire d'OM) : le bouton 📍 d'un arrêt ouvre
  une carte où l'on pose le point exact d'un clic — ou en glissant le
  repère, ou en collant des coordonnées ; une recherche y déplace la carte
  sans toucher au libellé. La Ville et l'Adresse déjà saisies sont gardées
  telles quelles : elles deviennent un **libellé libre**, imprimé sur le BC
  et dans les trajets, que plus rien ne cherche chez Google ou à la BAN (la
  ligne ne propose plus de suggestions). Le point est enregistré avec
  l'arrêt (`mission_stops.latitude` / `longitude`), recopié par la
  duplication et le retour, et c'est lui que reçoivent **Google Maps, TomTom
  et Waze** pour tout trajet qui cite l'arrêt (« Ville, Adresse », ou
  l'adresse seule) : liens et itinéraire de la fiche, estimations et
  kilomètres du formulaire, emails au chauffeur. Il passe avant une adresse
  prédéfinie de même nom. Sur la fiche, un 📍 à côté de l'arrêt ouvre ce
  point dans Google Maps.
- **Départ et arrivée des trajets** (formulaire d'OM) : en tapant un
  libellé « départ → arrivée », la recherche d'adresse (adresses
  prédéfinies, puis Google ou la BAN) porte sur la partie où se trouve le
  curseur ; une suggestion ne remplace que cette partie, et choisie pour
  le départ d'un libellé sans flèche, elle ajoute « → » pour enchaîner sur
  l'arrivée. **📍 Départ** et **📍 Arrivée** posent un point GPS sur la
  carte, avec le libellé voulu — un point intermédiaire de l'itinéraire
  qui n'est pas un arrêt. Comme pour un arrêt, le libellé n'est alors plus
  cherché, et Google Maps, TomTom et Waze reçoivent le point (liens,
  itinéraire complet, estimations, kilomètres, emails) ; le même lieu cité
  dans un autre trajet — l'arrivée d'une ligne est souvent le départ de la
  suivante — reçoit le même point, et le perd avec lui. Les points sont
  enregistrés sur la ligne (`mission_legs.from_*` / `to_*`), recopiés par
  la duplication et échangés pour le retour. Rien de tout cela sur une
  pause, un relais ou une prise / fin de service.
- **Ordres de mission** : un formulaire unique avec les **arrêts du Billet
  Collectif** (prises en charge / déposes, adresses, horaires, voyageurs) et
  les **trajets de l'Ordre de Mission** (début / fin / véhicule / trajet),
  avec un bouton « Générer les trajets depuis les arrêts », et un second,
  « Générer les trajets sans les heures », qui écrit les mêmes lignes en
  laissant début et fin vides. La fiche montre les arrêts avant les
  trajets. Quand le
  **premier arrêt est un aéroport** (son libellé, ou l'adresse de l'adresse
  prédéfinie qu'il cite, contient « aéroport », « airport », « aérogare »,
  « CDG » ou « Orly »), une ligne de **pause « Pause + Attente Clients »**
  — la formulation de PAUSE_LABELS qui parle d'attente — suit l'arrivée à
  l'aéroport, heures à renseigner (vol, bagages).
- **Vol des voyageurs** (formulaire d'OM, bloc *Vol des voyageurs*) : un
  interrupteur **Décollage / Atterrissage** (deux icônes d'avion), puis
  *Numéro de vol* (enregistré en majuscules, « AF 1234 »), *Heure* (de
  décollage ou d'atterrissage) et *Destination* ou *Provenance* selon
  l'interrupteur. Tant qu'il n'a pas été choisi à la main, l'interrupteur
  suit la **lettre de fin du nom de mission : « A » = décollage, « R » =
  atterrissage** ; sans lettre, les arrêts (premier arrêt à l'aéroport :
  atterrissage, dernier : décollage). Sur l'OM, un bandeau **juste
  au-dessus des remarques** : « Vol **AF 1234** : Atterrissage à
  **14h30** en provenance de Ville », puis un **lien cliquable vers le suivi
  du vol sur le site de Paris Aéroport**. La fiche montre la même phrase
  et le même lien, le planning « 🛬 / 🛫 numéro - heure ». La duplication
  garde le vol ; le retour garde seulement le sens, inversé.
  Le bandeau vient du gabarit standard : après la mise à jour, cliquer une
  fois **⟳ Rafraîchir les templates par défaut** (écran *Templates*).
  D'ici là — et pour une copie personnalisée qui ne connaît pas les
  variables `flight_*` — le vol s'écrit en tête des remarques du PDF.
  **Deux recherches**, par **AirLabs** (`app/flights.py`, côté serveur : la
  clé ne part pas dans le navigateur), **toujours à la date de l'OM** —
  un vol d'un autre jour ne remplit jamais le formulaire : le vol de ce
  jour-là, ou son horaire habituel s'il vole ce jour de la semaine ; sinon
  un message le dit (« ne vole pas le mercredi 23/12 », jours de vol
  rappelés). La date des vols proposés s'affiche au-dessus des résultats :
  **✈ Rechercher** (numéro → heure et ville, selon l'interrupteur) et
  **🔎 Trouver le vol** (ville et heure → numéro : les vols réguliers entre
  la ville et l'aéroport de la mission — Roissy, Orly ou Beauvais d'après
  les arrêts, à défaut Roissy et Orly —, les plus proches de l'heure en
  tête). Ce que permet la **formule gratuite** d'AirLabs (1 000 requêtes
  par mois) : le vol portant ce numéro **s'il est en cours, tout juste
  posé ou prévu dans les prochaines heures**, et sinon la **base des vols
  réguliers** — trajet, heure habituelle et jours de vol, l'horaire du
  jour de la mission quand il change selon le jour ; un avertissement
  s'affiche si le vol ne vole pas d'habitude ce jour-là. Cette base ne
  couvre pas tous les vols (certaines compagnies ou lignes manquent) : le
  message le dit. Le statut, l'heure révisée et les retards ne viennent
  qu'avec une formule payante, que le code utilise d'office si la clé y
  donne droit.
  **Ordre des sources : AeroDataBox d'abord** (`app/aerodatabox.py`, si
  `AERODATABOX_API_KEY` est renseignée), **AirLabs en secours**. La
  recherche par numéro demande à AeroDataBox le vol de la date de la
  mission, d'après le programme de la compagnie ; AirLabs n'est interrogé
  que s'il ne trouve pas le vol, n'en donne pas l'heure ou ne répond pas
  (quota, panne). La recherche par ville prend les arrivées (ou départs)
  de l'aéroport de Paris chez AeroDataBox à ±3 h de l'heure donnée, et la
  base des vols réguliers d'AirLabs seulement s'il n'y en a aucun. AirLabs
  sert aussi, dans tous les cas, à reconnaître la ville saisie (ses
  aéroports) et à nommer les villes en français. Chaque résultat indique
  sa source. Sans clé AeroDataBox, AirLabs seul ; sans aucune clé, le vol
  se saisit à la main. Sur la fiche, **✈ Vérifier** montre le vol tel
  qu'AirLabs le connaît, sans rien enregistrer. Les réponses sont gardées
  quelques minutes par l'instance, pour ménager le quota.
  Le **lien de suivi** (fiche, email, PDF) mène à la fiche du vol sur
  parisaeroport.fr, adresse « vol-arrivee/cdg?cKey=… » construite comme le
  fait le site : elle a besoin des deux aéroports du vol. Repris de la
  recherche (« Utiliser ce vol »), ils sont enregistrés tout de suite ; pour
  un numéro saisi à la main, ils sont cherchés à la date de l'OM la première
  fois que le lien sert, puis enregistrés sur la mission
  (`flights.ensure_flight_route`). Sans eux (vol inconnu, ou qui ne vole
  pas ce jour-là), le lien mène à la page des arrivées ou des départs de
  l'aéroport. Rien pour Beauvais, qui n'est pas exploité par
  Paris Aéroport.
- **Liens cliquables dans les PDF** : les téléphones (« 06 12 34 56 78 »,
  « +33 … »), emails et adresses web des remarques, de l'en-tête de
  l'entreprise et des coordonnées du client deviennent des liens (`tel:`,
  `mailto:`, `https://`), discrets pour les coordonnées, soulignés pour une
  adresse web (`utils.linkify`). Une suite de chiffres plus longue (SIRET,
  référence) n'est jamais prise pour un téléphone.
- **Changer de chauffeur / de véhicule** depuis la fiche d'un OM
  (administrateurs), sans repasser par le formulaire : **⇄ Changer de
  chauffeur**, à côté de son nom, ouvre une fenêtre avec la liste des
  chauffeurs. Comme dans le formulaire, l'ordre de mission déjà envoyé ne
  vaut plus : les indicateurs d'envoi repartent à zéro, un statut
  « envoyé » redevient « finalisé », et le message rappelle de renvoyer.
  **⇄ Changer**, à côté du ou des véhicules (nouvel élément *Véhicule* de
  la fiche), ouvre une fenêtre avec **une ligne par véhicule de la
  mission** — une mission peut en compter plusieurs : chacun se remplace
  séparément, sur tous les trajets où il roule (nombre de trajets et plage
  horaire affichés pour les reconnaître). Le calcul se fait trajet par
  trajet : échanger deux véhicules donne bien un échange. Pauses et relais
  ne sont pas touchés ; un trajet seul se change par « Modifier ».
- **Missions liées** : sur la fiche d'un OM et dans son formulaire, une
  section liste les missions liées (le lien vaut dans les deux sens). Le
  bouton « Lier des missions » ouvre une sélection multiple, les missions au
  même code en tête de nom d'abord (`26CIRCUIT A` → `26CIRCUIT R`). Le nom
  d'une mission liée mène à sa fiche ; l'œil à côté l'ouvre dans un panneau
  flottant, à côté de la page — les deux restent visibles. Le panneau montre
  la fiche **entière** (trajets, arrêts, pièces jointes, missions liées,
  envois, récap de facturation, boutons d'action) : ce qui s'y modifie y
  revient, ce qui en sort (modifier, dupliquer, envoyer, supprimer) s'ouvre
  dans un nouvel onglet. « Créer le retour » lie d'office l'aller et son
  retour : une fenêtre demande la date et l'heure du **premier arrêt** du
  retour, et les arrêts suivants sont replanifiés aux mêmes écarts qu'à
  l'aller (les trajets, eux, restent à revoir — « Générer les trajets depuis
  les arrêts » les refait). Le formulaire propose la même chose d'un coup
  avec « Enregistrer et créer le retour ».
- **Plusieurs Billets Collectifs** sur un même OM (`bc_blocks.js`) : « + Ajouter
  un BC » ouvre un second bloc d'arrêts, et « ↩ Ajouter le BC retour » le
  remplit des arrêts du précédent dans l'ordre inverse, heures à saisir — un
  aller le matin, le retour le soir. Le total des voyageurs se calcule dans
  chaque BC. « Générer les trajets » lit **tous les BC à la fois**, dans l'ordre
  des heures (un BC après l'autre s'ils n'en ont pas) ; entre deux arrêts au
  même endroit, le car attend : une ligne de pause va de l'un à l'autre, et
  deux BC pris ou déposés ensemble ne font qu'un passage. Le PDF compte un
  Billet Collectif par BC ; client, motif, prix et date d'émission sont ceux de
  la mission. Planning, sens du vol, récap de facturation, duplication et
  retour tiennent compte de tous les BC.
- **Génération PDF** : un seul PDF = **OM + pièces jointes + BC**, fusionnés.
  Pièces jointes (PDF/PNG/JPG) insérables avant l'OM, entre l'OM et le BC
  (page 2, par défaut), ou après le BC — depuis la fiche, ou dans le
  formulaire (jointes à l'enregistrement). « Agrandir » (fichier choisi) et
  « Aperçu PDF » (OM généré) les affichent en grand dans un panneau
  flottant, pour comparer avec la page.
- **Lecture des arrêts** (formulaire OM) : sur la page choisie d'un plan de
  ramassage / dépose joint, « Lire les arrêts de la page » remplit les
  arrêts du BC (heure, ville, adresse, voyageurs, sens aller / retour) — avec
  plusieurs BC, le premier encore vide. Le
  texte du PDF est lu directement s'il en contient ; sinon (scan, PDF
  « imprimé ») la page passe par un OCR dans le navigateur (Tesseract.js,
  rien n'est envoyé ailleurs). Chaque adresse est ensuite vérifiée auprès
  de Google ou de la Base Adresse Nationale (réglage « Recherche
  d'adresse ») et remplacée par l'adresse officielle si elle correspond.
  Le nom du voyageur qui précède souvent l'adresse sur les plans (« Chez Mr
  Et Mme Nom 24 Rue De L'Exemple ») est retiré, mais seulement quand le début
  du lieu se repère sans ambiguïté : un numéro, un type de voie, un mot de
  lieu-dit (« Lieu-dit », « Hameau », « Le Bourg »…) ou une virgule après le
  nom. Sinon (« Chez Mme Nom Les Prés ») l'adresse reste entière, à
  reprendre à la main. L'en-tête du plan donne aussi la **mission** : sa
  **date** (« Retour le 12 Octobre 2026 »), son **nom** — le code du circuit
  des voyageurs (« 26CIRCUIT - CIRCUIT … du … au … (n pax) ») suivi de
  A ou R selon le sens, « 26CIRCUIT R » — et le **numéro de navette**
  (« Véhicule : Navette 2 », 1 s'il est illisible). Ils remplissent les
  champs de l'OM encore vides ; un champ déjà saisi n'est jamais écrasé.
  La ligne du circuit et celle des voyageurs qui la suit ne sont plus
  prises pour la suite de l'adresse. Même lecture sur la page Devis, qui
  reprend nom, date et numéro de navette (champ « N° de navette » du devis,
  repris par « Transformer en OM »).
- **Envoi par email** : au chauffeur + destinataires en copie, objet et corps
  personnalisables, PDF en pièce jointe, historique des envois.
- **Plusieurs adresses par fiche** : le champ *Email* d'une fiche
  *Personnel* accepte autant d'adresses que voulu, **séparées par un
  point-virgule** (boîte perso + boîte de l'agence, par exemple). Toutes
  reçoivent l'ordre de mission — envoi à l'unité comme envoi groupé — et
  toutes sont pré-remplies dans le champ *Destinataires* de l'écran
  d'envoi, où elles restent modifiables. La virgule et le retour à la ligne
  sont acceptés à la saisie et ramenés au point-virgule à l'enregistrement
  (`utils.split_emails`).
- **Templates OM / BC modifiables** : le HTML/Jinja2 qui génère les PDF est
  stocké en base, éditable depuis *Templates* (aperçu sur données de démo,
  duplication pour tester une variante).
- **Planning** (`app/routes/planning.py`, `templates/planning/`) : une seule
  page et **quatre vues**, à choisir dans le sélecteur du haut —
  **Mensuel** (par défaut), **Hebdo**, **Hebdo V2**, **Agenda**. Les quatre
  sont dans la page : passer de l'une à l'autre est immédiat, sans rien
  recharger. Changer de mois, de semaine ou de chauffeur remplace le
  calendrier sur place (`planning_views.js`). La vue, la date et le filtre
  sont dans l'adresse (`/planning/?vue=mois|semaine|v2|agenda&date=…`) :
  recharger la page, y revenir depuis une mission ou envoyer le lien redonne
  le même écran. Les anciennes adresses `/planning/mois` et `/planning/v2`
  y mènent. Un chauffeur ne voit que ses missions. Coloré par chauffeur
  (couleur personnalisable sur la fiche chauffeur). Dans toutes les vues,
  **« \* » signale un brouillon**.

  Le mois ou la semaine se change **en glissant à gauche ou à droite**, au
  doigt ou à la souris (`planning_swipe.js`) : le calendrier suit le geste, et
  les flèches jouent la même animation. Les deux voisins sont lus d'avance,
  l'un après l'autre ; passé une minute, un calendrier gardé s'affiche tout de
  suite et est relu en arrière-plan. Hebdo et Hebdo V2, plus larges qu'un
  téléphone, défilent d'abord de côté : arrivé au bout, le geste suivant
  change de semaine.
  - **Mensuel** : une ligne par semaine (numérotée), une colonne par jour, et
    pour chaque mission **son nom seul**, sans heures ; les missions d'un jour
    suivent l'ordre des prises de service, et une mission de nuit figure au
    seul jour de sa date. Un clic sur une mission ouvre sa fiche dans une
    **sous-fenêtre** sans quitter le mois (panneau flottant,
    `planning_month.js`), un clic ailleurs dans le jour en donne la liste. Une
    mission modifiée dans la sous-fenêtre est mise à jour aussitôt.
  - **Hebdo** : la grille horaire, un jour par colonne. La largeur d'un jour
    s'ajuste en tirant le bord de son en-tête (au doigt comme à la souris) ;
    les colonnes reprennent des largeurs égales au changement de semaine, ou
    d'un double-clic sur la poignée. **Rien n'est coupé** : un bloc prend au
    moins la hauteur de sa durée, et davantage si son contenu le demande (les
    blocs voisins se décalent, `planning.js`) ; un jour où des missions se
    chevauchent s'élargit d'autant (`MIN_EVENT_WIDTH` par mission), la grille
    défilant alors de côté, avec la colonne des heures fixée à gauche.
  - **Hebdo V2** : les axes échangés, **un jour par ligne et les heures de 00h
    à 24h en colonnes**, sur toute la largeur de l'écran. Les missions qui se
    chevauchent s'empilent en sous-lignes, chacune avec la largeur de sa durée
    et toutes ses informations lisibles. Une mission courte est élargie à
    trois heures pour rester lisible (la partie ajoutée est hachurée,
    `planning.TIMELINE_MIN_MINUTES`). Tout est placé côté serveur (grille CSS
    d'une colonne par minute). Sur téléphone, la frise défile de côté et
    s'ouvre sur la première mission de la semaine.
  - **Agenda** : les missions de la semaine en liste, jour par jour.

  Dans les trois vues de la semaine, un clic sur une mission mène à son ordre
  de mission, et un œil en ouvre le PDF dans un panneau flottant. Chaque
  mission y porte deux lignes de plus : son vol, « 🛬 AF 1234 » (icône du sens
  et numéro ; l'heure est dans l'infobulle), et « 13h00 - 18h30 », l'heure de
  la première prise en charge et de la dernière dépose des Billets Collectifs
  (sans les mots, pour tenir dans un bloc) ; le flux iCalendar reprend la
  phrase du vol et « Prise en charge 13h00 - Dépose 18h30 » dans sa
  description. Les filtres sont repliés tant qu'aucun n'est actif.

  Flux **iCalendar** partageable (tout le monde, ou un
  chauffeur seul) : « Partager le calendrier » donne un bouton par agenda —
  Google Agenda (le chemin à suivre aussi pour Samsung Calendar et les autres
  agendas Android, via le compte Google du téléphone), Calendrier iPhone, et
  le fichier .ics à ouvrir tel quel. Voir `CALENDAR_FEED_TOKEN`.
- **Suivi de vol** (menu du même nom, administrateurs et chauffeurs,
  `app/routes/tracking.py`, `app/flight_tracking.py`) : un vol par son
  **numéro et sa date**, ou les **arrivées / départs d'un aéroport**
  (code, nom parisien ou ville ; les accès rapides Roissy-CDG, Orly,
  Beauvais préremplissent le champ) d'une heure avant à trois heures après
  l'heure choisie, avec « Plus tôt » / « Plus tard ». Pour un vol précis,
  le champ facultatif **« En provenance de »** (arrivées) ou **« À
  destination de »** (départs) — ville ou code — ne garde que les vols de
  cet aéroport ; s'il n'en reste qu'un, son suivi détaillé s'affiche
  directement. Vide, tous les vols. La fiche d'un vol commence par deux boutons, **« Voir
  sur Paris Aéroport »** (vols de Roissy et d'Orly) et **« Voir sur
  Flightradar24 »**, puis montre tout ce que la source donne : statut,
  heure prévue, révisée ou estimée, et réelle (piste) de chaque côté — l'heure en grand dit si elle est réelle ou annoncée, l'heure prévue barrée à côté —,
  retard, terminal, porte, enregistrement, tapis à bagages, piste, avion et
  immatriculation, distance, durée, altitude et vitesse en vol, heure de
  mise à jour. Tableau d'un aéroport : un vol par ligne (heure, vol,
  provenance ou destination, statut, terminal et porte, tapis ou
  enregistrement), qui mène à son suivi détaillé. AeroDataBox d'abord,
  AirLabs en secours ; réponses gardées deux minutes. Formulaires en GET :
  un résultat se garde en favori et « ↻ Actualiser » le recharge. La fiche
  d'une mission qui a un vol y mène (« 📡 Suivi de vol »), et **les emails
  au chauffeur** (ordre de mission, « Envoyer l'itinéraire ») portent,
  après l'itinéraire, un bloc « Suivi du vol » avec les deux mêmes boutons.
  Partout, Paris Aéroport est en **bleu** et Flightradar24 en **jaune**.
  **Sur téléphone, chacun ouvre son appli si elle est installée**, le site
  sinon (`app/app_links.py`) : dans l'appli KENT pour Android, dans Chrome et
  ses proches, et sur iPhone. Flightradar24 déclare ces liens comme les siens
  sur les deux systèmes ; Paris Aéroport ne le déclare pas publiquement : si
  son appli ne prend pas l'adresse, l'appli KENT l'ouvre quand même et copie
  le numéro du vol, un navigateur ouvre le site. Dans un email ou un PDF,
  c'est l'appli de messagerie qui choisit.
  **Le bouton Flightradar24 décide au clic** : il passe par une adresse de
  l'application (`/suivi-vol/fr24/…`) qui regarde où en est le vol — en
  l'air avec sa position connue, la **carte en direct centrée sur
  l'avion** (Flightradar24 n'ouvre un vol en direct que par un identifiant
  interne qu'aucune source ne donne : l'avion est au centre, un toucher le
  sélectionne) ; sinon, la fiche du vol. Les sources ne sont interrogées que
  le jour du vol (± 1 jour). Cette adresse s'ouvre sans session (le
  chauffeur lit l'email sur son téléphone) mais elle est signée avec
  `SECRET_KEY` : un lien modifié répond 404, personne ne peut s'en servir
  pour consommer le quota des API.
- **Plan de Ramassage** (écran indépendant, ouvert aux administrateurs et aux comptes « plan de ramassage ») :
  une liste d'adresses saisies dans n'importe quel ordre — avec la même
  recherche d'adresse que les arrêts du BC — qu'un bouton remet dans l'ordre
  du trajet le plus court, carte à l'appui. Rien n'est imposé : le calcul
  choisit aussi par où commencer et par où finir, le seul critère étant la
  distance totale. Un second bouton, « Calculer l'itinéraire », trace au
  contraire l'ordre affiché sans y toucher. L'ordre reste modifiable à la
  main, par glisser-déposer (ou les flèches ▲▼) : la carte et les distances
  suivent sans relancer le calcul. Un bouton ouvre l'itinéraire dans Google
  Maps pour la navigation, un autre copie la liste. La liste est conservée
  par le navigateur, le temps de revenir dessus.
  **« Créer OM »** ouvre un nouvel ordre de mission avec cet itinéraire en
  arrêts de Billet Collectif, dans l'ordre affiché et avec leur heure de
  passage. Le dernier arrêt est proposé en dépose et les autres en prise en
  charge — la forme d'un ramassage, qui fait porter à la dépose la somme des
  voyageurs ; le dépôt, lui, est mis de côté : sur un OM ce sont les trajets
  qui en partent et y reviennent. L'adresse d'une ligne est répartie entre
  les colonnes Ville et Adresse (voir **Adresses** plus haut). Rien n'est
  enregistré tant que le formulaire n'est pas validé : il y manque encore le
  chauffeur et la date.
  **Heures de passage** : on en saisit une seule — départ, arrivée, ou
  n'importe quel arrêt — et chaque calcul remplit les autres à partir des
  durées de trajet, en avant comme en arrière ; la dernière heure saisie à
  la main fait référence. Saisie libre ou choix dans le sélecteur, comme
  partout ailleurs (voir **Saisie des heures**), affichage à la mode de
  l'application : « 6 », « 630 », « 6:30 » ou « 6h30 » donnent tous « 06h30 ».
  **Navettes** (section du haut, indépendante de l'itinéraire plus bas) : des
  points de ramassage avec leur nombre de voyageurs, une destination commune
  et son heure d'arrivée, des navettes de N places (8 par défaut). Le calcul
  cherche des navettes **aussi directes que possible** vers la destination — 
  en roulant le moins possible : son coût compte les km des
  navettes, plus les km que chaque arrêt passe à bord avant d'arriver
  (`routing.DETOUR_WEIGHT`), ce qui punit les détours. Le nombre de navettes
  n'est plus minimisé pour lui-même : il reste entre **Navettes min** et
  **Navettes max** (vides = indifférent ; le maximum ne descend pas sous ce
  qu'imposent les places). Construction par économies (Clarke & Wright), puis
  recherche locale — déplacements et échanges d'arrêts, échanges de fins de
  parcours, fusions, coupures —, rejouées sur quelques variantes, en moins
  d'une seconde pour 40 adresses (`routing.plan_shuttles`).
  **Adresse de relais** (facultative) : une navette peut y finir et laisser
  ses voyageurs à une autre qui passe à proximité, laquelle les emmène à la
  destination. Celle qui reprend passe par le relais à la place la moins
  coûteuse, et ses places doivent suffire pour tout le monde. Le calcul ne
  s'en sert que si c'est moins coûteux, changement de navette compris
  (`routing.TRANSFER_DETOUR_KM`). La navette qui finit au relais y arrive 10
  minutes avant le passage de l'autre (`routing.RELAY_TRANSFER_MINUTES`) ;
  ses heures de ramassage en découlent.
  Chaque navette reçoit les heures de ramassage déduites à rebours de l'heure
  d'arrivée, le tracé sur une carte (une couleur par navette, le relais
  marqué R) et un lien de navigation. La répartition se fait à vol d'oiseau
  (aucune clé requise) ; les distances, durées et heures affichées, elles,
  viennent de la route.
  **Retouches à la main** : une adresse se **glisse d'une navette à l'autre**
  par sa poignée ⠿ (ou à une autre place dans la même) ; distances, durées et
  heures des navettes touchées sont aussitôt recalculées par la route, les
  autres gardent leur itinéraire. Un déplacement qui ferait dépasser les
  places — relais compris — est refusé, avec un message, et la carte en
  cause tremble. **+ Ajouter une navette** ouvre une carte vide où déposer
  des adresses (une navette vide se retire de son ×). Avec un relais, chaque
  carte dit où la navette finit : à la destination, ou au relais vers telle
  autre navette. Ces retouches vivent dans la page : un nouveau calcul les
  remplace.
  Un sélecteur **« Itinéraires »** choisit qui les calcule, pour les deux
  sections de l'écran : **Google Maps** (dans le navigateur) ou **TomTom**
  (côté serveur, trafic du moment — sa clé ne sort pas du serveur). Le choix
  est gardé par l'appareil, et grisé s'il manque la clé correspondante.
- **Devis** (réservé aux administrateurs) : la liste des devis
  enregistrés (nom et date de la mission, trajet, km total, prix HT et TTC,
  ordre de mission créé), et **+ Nouveau devis**. Un devis a un **nom de
  mission** et une **date** (facultative, reprise du plan de ramassage
  quand il est lu), puis une liste
  d'adresses — saisies avec la même recherche que les arrêts, adresses
  prédéfinies comprises, ou **lues sur un plan de ramassage** (même
  lecture que le formulaire d'OM : texte du PDF, sinon OCR, puis adresses
  confirmées auprès de Google ou de la BAN). Des **points GPS** s'y
  ajoutent (📍, même fenêtre que les arrêts d'un OM : un clic sur la
  carte, un libellé libre) ; l'itinéraire passe par ces points exacts, à
  leur place dans la liste. Deux cases, **départ du dépôt** et **retour au
  dépôt**, cochées par défaut, encadrent la liste. « Calculer le devis »
  trace le trajet sur une carte Google Maps (par TomTom côté serveur si
  Google ne répond pas), propose de l'**ouvrir dans Google Maps**, et en
  tire trois distances : **à vide** (dépôt → 1re adresse et dernière →
  dépôt, chaque moitié selon sa case), **à charge** (de la 1re à la
  dernière adresse) et **total** (la somme des deux, telles qu'affichées au
  dixième de km). Trois tarifs au km : **à charge**, **à vide** et
  **total**. Le prix km total, s'il est renseigné, l'emporte et s'applique
  à tous les kilomètres ; sinon le prix additionne km à charge × leur prix
  et km à vide × le leur, chacun si son tarif est renseigné. Les tarifs
  appliqués sont signalés sur leur champ et rappelés sous le prix. Ce prix
  est **hors taxes** ; le **TTC** s'affiche à côté (HT × 1,1, TVA à 10 % du
  transport de voyageurs), calculé sur le HT arrondi au centime. La **route
  tracée par Google se glisse** sur la carte, pour passer par une autre :
  chaque point de passage ainsi ajouté entre dans la liste comme **détour**
  (« Détour 1 »…, marqué ↝), à sa place, et distances, prix et lien Maps
  suivent dès que la route est lâchée. Chaque détour est un **rond bleu
  marqué ×** sur la carte : un clic le retire, un glisser le déplace ; le × de sa ligne et le bouton
  **Retirer les détours** (retour à la route directe) font de même, et la
  route se refait aussitôt. Un détour est un point que la route traverse sans s'y
  arrêter : il ne compte pas comme une adresse, donc ne change pas le
  partage à vide / à charge, et il est gardé au calcul suivant comme au
  rechargement (TomTom, qui s'arrête à chaque point, voit ses étapes
  regroupées par arrêt ; sa route, elle, ne se glisse pas).
  **Sauvegarder** (sous la carte, et en haut de page) enregistre le devis
  (table `quotes`) : sa saisie — points
  GPS, détours, cases du dépôt, tarifs, et pour chaque adresse lue sur le
  plan, son sens, son heure et ses voyageurs —, le dernier calcul (km et
  prix HT, pour la liste) et le **plan chargé**, avec les pages choisies.
  Un devis neuf garde sa saisie sur l'appareil tant qu'il n'est pas
  enregistré ; enregistré, il prend son adresse (`/devis/<id>`), se rouvre
  recalculé, plan rechargé dans la page, et signale ses **modifications non
  enregistrées** (le navigateur demande confirmation avant de les perdre).
  **Transformer en OM** enregistre le devis puis ouvre le formulaire de
  création d'ordre de mission **pré-rempli** : nom et date de la mission,
  prix HT (« 291,36 € HT », modifiable), et les adresses en arrêts du
  Billet Collectif — sans le dépôt ni les détours ; une adresse lue sur le
  plan garde son sens, son heure, ses voyageurs, sa ville et son adresse
  (redécoupées comme au Plan de Ramassage si la ligne a été retouchée),
  les autres sont réparties entre Ville et Adresse, la dernière en dépose ;
  un point GPS posé sur le devis devient celui de l'arrêt. Le **plan du
  devis est chargé dans les pièces jointes** du formulaire (pages choisies
  comprises, lecture des arrêts disponible) et joint à l'OM à
  l'enregistrement, qui relie aussi le devis à l'OM créé — le devis et la
  liste affichent alors un lien vers l'OM, et une seconde transformation
  demande confirmation. Chauffeur et trajets restent à compléter. **Tout
  vider** (en haut et sous la carte) remet un devis neuf à zéro — nom,
  date, plan, adresses, tarifs et résultat, brouillon de l'appareil
  compris ; sur un devis enregistré, il ouvre un devis vide sans toucher à
  celui-ci.
- **Saisie des heures** : tous les champs d'heure de l'application (arrêts et
  trajets d'un OM, étapes et navettes du Plan de Ramassage, fenêtre « Créer le
  retour ») marchent de la même façon. On tape l'heure comme on veut — « 6 »,
  « 630 », « 6:30 », « 6h30 » — et elle est remise au propre en quittant le
  champ ; un clic dedans ouvre en plus un **sélecteur en deux colonnes,
  heures et minutes** (de 5 en 5), positionné sur l'heure déjà saisie : un
  clic dans une colonne ne change que cette moitié-là, et se voit aussitôt
  dans le champ. Les flèches ↑ / ↓ avancent ou reculent de 5 minutes. Ce sont
  des champs texte et non des `input[type=time]`, qui s'affichent en AM/PM dès
  que l'appareil n'est pas en français.
  Dans les **trajets d'un OM**, les heures s'enchaînent : une heure de fin
  saisie devient le début du trajet suivant, une heure de début la fin du
  précédent — l'heure qui s'y trouvait est remplacée. Une prise ou une fin
  de service (début = fin) prend ses deux heures d'un bloc et passe au
  trajet d'à côté.
- **Mode sombre** : bouton lune / soleil dans la barre du haut. Par défaut,
  l'application suit le réglage clair / sombre de l'appareil ; le choix fait
  avec le bouton est mémorisé par le navigateur (donc par appareil).
- **Calculatrice** : entre le mode sombre et le bloc-notes, un bouton ouvre
  une calculatrice flottante, sur le modèle de celle des téléphones — on
  écrit l'opération en entier (`1250+18%`), le résultat s'affiche sous la
  ligne au fil de la frappe, et `=` la range dans l'**historique**. Un clic
  sur une ligne de l'historique en **reprend le résultat** dans l'opération
  en cours : c'est là tout l'intérêt quand un calcul en enchaîne un autre.
  Le **pavé numérique et la rangée des chiffres marchent directement**, sans
  avoir à cliquer dans la calculatrice (le pavé est lu par ses touches
  physiques : il fonctionne verrouillage numérique éteint) ; une frappe qui
  vise un champ de la page lui revient. Le pourcentage suit la règle des
  calculatrices de téléphone : `200+10%` fait 220, `200×10%` fait 20.
  L'historique et l'état ouvert / fermé vivent dans le **stockage de
  session** du navigateur : ils suivent la navigation d'un onglet et
  disparaissent avec lui — rien en base.

## Stack technique

L'application est écrite en **Python / Flask**. Principe : **gabarits HTML
→ PDF**, avec la base de données comme source unique des chauffeurs,
véhicules, clients et missions.

| Besoin | Choix | Détail |
|---|---|---|
| Hébergement | **Vercel** | `api/index.py` sert l'app Flask (WSGI) ; `vercel.json` réécrit toutes les routes vers cette fonction. CSS, JS et images n'y passent pas : la publication copie `app/static` dans `public/static`, servi par le CDN et gardé un an par le navigateur (leur adresse porte `?v=<empreinte du contenu>` : un fichier modifié se recharge). Rien d'autre du dépôt n'est publié. |
| Serveur web | **Flask** | Pas de build front : pages en Jinja2 + JS vanilla. |
| Base de données | **MySQL** (`PyMySQL`, pur Python) | Connexion via `DATABASE_URL`. Schéma dans `app/db.py`, accès aux données isolé dans `app/repo.py`. Une seule connexion, gardée chaude d'une requête à l'autre (la poignée de main TLS vers TiDB coûte cher) et **prêtée à un thread à la fois** : PyMySQL n'est pas sûr entre threads, deux requêtes simultanées mélangeaient leurs paquets sur la même socket. Une page dure surtout ses allers-retours avec la base : une lecture en fait un seul (ni transaction, ni test de la connexion si elle vient de servir), une écriture ouvre une transaction. |
| Templates OM/BC | **HTML + Jinja2**, stockés en base (table `templates`) | Éditables depuis l'interface. |
| HTML → PDF | **Chrome headless** (`api/render_pdf.js`, `@sparticuz/chromium`) | 2ᵉ fonction serverless Node, appelée en HTTP interne par Flask. Les règles CSS `@page` des templates sont respectées (`preferCSSPageSize`). En local : `wkhtmltopdf`. |
| Fusion OM + PJ + BC | **pypdf** | Les pièces jointes sont stockées en base (`LONGBLOB`). |
| Email | **smtplib** (stdlib) + option **MSAL/OAuth2** pour Microsoft 365 | `SMTP_AUTH_METHOD=basic` ou `oauth2_o365`. |
| Authentification | **JWT** (`PyJWT`, HS256) dans un cookie HttpOnly + hachage `pbkdf2:sha256` (Werkzeug) | `app/auth.py`. Les comptes sont les fiches chauffeur autorisées ; droits et accès relus en base à chaque requête (révocation immédiate). |
| Droits | listes blanches `app/auth.py:DRIVER_ENDPOINTS` et `PICKUP_PLAN_ENDPOINTS` | Un chauffeur non administrateur n'atteint que les premiers, tous en lecture ; un compte « plan de ramassage » que l'écran du même nom et ses calculs. Tout écran ajouté plus tard est donc réservé aux administrateurs par défaut. |

## Schéma de données

```
crew           personnel : chauffeurs et autres (+ accès appli :
               can_login, is_admin, pickup_plan_only, must_change_password,
               username,
               password_hash ; email : une ou plusieurs adresses séparées
               par « ; »). Anciennement « drivers » : le renommage est
               joué automatiquement au démarrage (db.TABLE_RENAMES)
vehicles       véhicules (+ suivi : contrôle technique, entretien, km)
clients        donneurs d'ordre, réutilisables
templates      gabarits OM/BC (type, html, version, actif)
missions       un ordre de mission (chauffeur, date, motif, client, statut,
               archived_at : rangée dans l'onglet « Missions archivées »,
               flight_* : vol des voyageurs — numéro, heure, sens,
               ville, aéroports)
mission_legs   lignes du tableau « Mission » de l'OM (+ from_latitude /
               from_longitude, to_latitude / to_longitude : points GPS du
               départ et de l'arrivée posés sur la carte ; from_city /
               to_city : leurs villes, pour ne pas les lire dans le libellé)
mission_stops  lignes du tableau du BC (+ bc_number : le Billet Collectif de
               l'arrêt, à partir de 1 ; latitude / longitude : point GPS posé
               sur la carte, qui remplace le libellé pour les itinéraires)
attachments    fichiers joints (contenu binaire + position d'insertion)
email_log      historique des envois (+ message_id : l'en-tête posé à
               l'envoi, pour répondre dans le fil — voir email_service.py)
mission_links  missions liées (chaque lien écrit dans les deux sens)
partners       agences d'intérim : coordonnées + modèle d'email de l'envoi
               groupé. Rattachées au personnel par crew.partner_id
addresses      adresses prédéfinies : nom (utilisé comme « Dépôt KENT »),
               adresse, coordonnées GPS (latitude / longitude, facultatives)
quotes         devis enregistrés : nom et date de la mission, saisie de la
               page en JSON (data), dernier calcul (km_empty, km_loaded,
               km_total, price HT), plan de ramassage (file_* : nom, type,
               contenu, pages choisies) et mission_id (dernier OM créé
               depuis le devis)
```

Détail complet dans `app/db.py` (`SCHEMA_STATEMENTS`). Les bases déjà en
place sont mises à niveau au démarrage : `MIGRATIONS` ajoute les colonnes
manquantes, `COLUMN_WIDENINGS` élargit celles devenues trop courtes (un
`MODIFY COLUMN` ne se signalant pas comme « déjà appliqué », la longueur
actuelle est lue dans `information_schema` avant de jouer la DDL).

Tout cela n'est joué qu'une fois par version du schéma : `init_db()` pose
ensuite dans `app_settings` une marque (`schema:<empreinte>`), et les
démarrages suivants se contentent de la lire. Deux démarrages au même moment
peuvent se gêner pendant cette mise à jour (TiDB répond « try again later ») :
elle est alors retentée jusqu'à trois fois, après une courte attente. Sur Vercel, le site démarre à
la première visite après un temps sans personne : cette visite attendait
sinon des dizaines d'allers-retours. Elle n'attend pas non plus la base puis
le reste : la connexion s'ouvre pendant que l'application se charge
(`app/__init__.py`, `db.start_early`). Après une modification faite à la main
dans la base, `/admin/init` rejoue tout sans regarder la marque. Chaque
démarrage écrit sa durée dans les logs (« Démarrage en … ms ») et ce que la
base y a ajouté (« attente »).

---

## Déploiement sur Vercel

### 1. Base de données MySQL

Provisionner un MySQL accessible depuis Internet (offres compatibles :
PlanetScale, Aiven, Railway, un MySQL managé OVH/Scaleway, ou la marketplace
Vercel). Récupérer une URL de connexion de la forme :

```
mysql://utilisateur:motdepasse@hote:3306/nom_de_base
```

### 2. Variables d'environnement Vercel

Dans *Project → Settings → Environment Variables* :

| Variable | Valeur |
|---|---|
| `DATABASE_URL` | l'URL MySQL ci-dessus (ou les variables `MYSQL_HOST` / `MYSQL_PORT` / `MYSQL_USER` / `MYSQL_PASSWORD` / `MYSQL_DATABASE` / `MYSQL_SSL` séparées — à préférer si le mot de passe contient `@` ou des espaces) |
| `PDF_ENGINE` | `http` |
| `PDF_RENDER_SECRET` | une chaîne aléatoire (partagée entre les 2 fonctions, définie une seule fois ici) |
| `SECRET_KEY` | une chaîne aléatoire |
| `SEED_SECRET` | une chaîne aléatoire (pour la route d'initialisation, voir §3) |
| `CALENDAR_FEED_TOKEN` | une chaîne aléatoire (active le flux iCalendar partageable de l'écran Planning) |
| `JWT_SECRET` | une chaîne aléatoire (signature des sessions ; à défaut `SECRET_KEY` est réutilisée). La changer déconnecte tout le monde |
| `JWT_TTL_HOURS` | durée d'une session sans utilisation, en heures (défaut `2160`, soit 90 jours). La session se prolonge d'elle-même chaque jour où l'application est ouverte |
| `BOOTSTRAP_PASSWORD` | mot de passe du compte créé automatiquement au premier démarrage (voir §3) |
| `SMTP_AUTH_METHOD` | `basic` (ou `oauth2_o365`) |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASS` | identifiants SMTP |
| `SMTP_FROM_NAME` / `SMTP_FROM_EMAIL` | expéditeur affiché |
| `PAUSE_LABELS` | libellés proposés pour un trajet « (pause) » du formulaire d'OM, séparés par des `\|` (et non des virgules : un libellé peut en contenir une). Vide = saisie libre. Défaut : `Pause + Attente Clients\|Pause 15 min\|Pause 30 min` |
| `AERODATABOX_API_KEY` | clé AeroDataBox, première source de vols (AirLabs prend le relais). S'abonner à AeroDataBox sur RapidAPI (offre gratuite « Basic » pour commencer) et copier la clé X-RapidAPI-Key. Vide = AirLabs seul |
| `AERODATABOX_API_URL` | à laisser vide avec une clé RapidAPI ; `https://prod.api.market/api/v1/aedbx/aerodatabox` avec une clé API.market |
| `AIRLABS_API_KEY` | clé AirLabs (recherche de vol : « ✈ Rechercher », « 🔎 Trouver le vol », « ✈ Vérifier »). Créer un compte sur airlabs.co (formule gratuite) et copier la clé de l'API. Vide = recherches désactivées, vol saisi à la main |
| `ANDROID_CERT_SHA256` | empreinte de la clé de signature de l'appli Android (voir §6). Vide = appli pas encore publiée |
| `COMPANY_*`, `OM_LEGAL_REF`, `BC_LEGAL_REF` | si différent des valeurs par défaut (voir `.env.example`) |

### Microsoft 365 / Exchange Online (`SMTP_AUTH_METHOD=oauth2_o365`)

L'envoi passe par l'**API Microsoft Graph** (`POST /users/{expéditeur}/
sendMail`), pas par le protocole SMTP AUTH classique : Microsoft traite
SMTP AUTH comme une « authentification legacy » et le bloque dès que les
Security Defaults / Conditional Access sont actifs sur le tenant (quasi
systématique sur un tenant récent) — désactiver cette protection tenant-
wide juste pour l'email est un compromis de sécurité qu'on préfère
éviter. Graph est une API REST « moderne », non concernée par ce blocage,
donc rien à changer à la posture de sécurité du tenant.

1. **portal.azure.com → Azure Active Directory → App registrations → New
   registration** (ou réutiliser une app existante).
2. Notez l'**Application (client) ID** et le **Directory (tenant) ID**
   (page *Overview*).
3. **Certificates & secrets → New client secret** → copiez la **Value**
   tout de suite (affichée une seule fois).
4. **API permissions → Add a permission → Microsoft Graph** →
   **Application permissions** → cochez **`Mail.Send`** *et*
   **`Mail.ReadWrite`** → Add → puis **Grant admin consent** (nécessite un
   rôle Admin global).
   *(Ne pas confondre avec l'API « Office 365 Exchange Online » /
   `SMTP.SendAsApp` — ce n'est pas celle-là qu'il faut.)*

   `Mail.ReadWrite` sert au rangement des envois : l'application prépare
   un brouillon, l'envoie, puis déplace la copie de « Éléments envoyés »
   vers le dossier **Planning KENT** (`email_service.SENT_FOLDER_NAME`),
   créé au premier envoi. Deux bénéfices : les envois automatiques ne se
   mélangent pas aux envois faits à la main depuis Outlook — une
   stratégie de rétention peut vider ce seul dossier — et le bouton
   « Envoyer l'itinéraire » peut répondre au message d'origine
   (`createReply`), ce qui regroupe les deux emails dans la boîte du
   chauffeur.

   Sans cette permission, l'application se rabat automatiquement sur
   l'ancien envoi direct (`sendMail`, sans copie ni fil) : les emails
   partent quand même.
5. *(Recommandé)* Restreindre l'app à une seule boîte mail plutôt que
   tout le tenant, via une Application Access Policy (Exchange Online
   PowerShell — s'applique aussi à Graph `sendMail`) :
   ```powershell
   New-DistributionGroup -Name "KentGraphSenders" -Members expediteur@votredomaine.com
   New-ApplicationAccessPolicy -AppId <client-id> -PolicyScopeGroupId KentGraphSenders@votredomaine.com -AccessRight RestrictAccess -Description "Limite l'appli à l'expéditeur"
   ```
   Cette restriction prend d'autant plus d'importance avec
   `Mail.ReadWrite`, qui donne sinon accès en lecture/écriture à **toutes**
   les boîtes du tenant.
7. *(Facultatif)* Purger automatiquement le dossier **Planning KENT** :
   dans Outlook, clic droit sur le dossier → **Affecter une stratégie**,
   et choisir une balise de rétention « Supprimer après N jours ». Les
   balises se créent dans le portail Purview (*Data Lifecycle Management →
   Exchange (hérité) → Balises de rétention MRM*). La balise ne porte que
   sur ce dossier : « Éléments envoyés » n'est pas touché.
8. Variables (Vercel ou `.env`) :
   ```
   SMTP_AUTH_METHOD=oauth2_o365
   O365_TENANT_ID=<Directory (tenant) ID>
   O365_CLIENT_ID=<Application (client) ID>
   O365_CLIENT_SECRET=<Value du secret, pas l'ID>
   O365_SENDER_EMAIL=expediteur@votredomaine.com
   ```
   (`SMTP_HOST`/`SMTP_PORT`/`SMTP_FROM_EMAIL` ne sont pas utilisés dans ce
   mode.) `msal` est déjà dans `requirements.txt`.

Limite : pièces jointes inline via `sendMail` plafonnées à ~4 Mo au total
par message (au-delà, erreur claire plutôt qu'un envoi tronqué) — largement
suffisant pour un ordre de mission, à surveiller si beaucoup de pièces jointes lourdes.

Les envois ne laissent **pas** de copie dans « Éléments envoyés » de la boîte
expéditrice (`saveToSentItems: false`) : ils sont automatiques et nombreux, et
l'historique est déjà tenu par l'application (onglet Historique de la mission).

> **Protection de déploiement** : si l'authentification Vercel (Deployment
> Protection) est active, l'appel interne Flask → `/api/render_pdf` est
> bloqué. Soit la désactiver, soit garder `PDF_RENDER_SECRET` **et** ajouter
> l'en-tête de contournement via `VERCEL_AUTOMATION_BYPASS_SECRET`.

### 3. Amorcer la base

Le schéma se crée tout seul au premier démarrage (`CREATE TABLE IF NOT
EXISTS`), mais il faut installer les **templates OM/BC par défaut** une fois.

**Option simple (Vercel) — aucun accès MySQL requis depuis votre poste :**
après le 1ᵉʳ déploiement, ouvrir une fois dans le navigateur :

```
https://<projet>.vercel.app/admin/init?key=<SEED_SECRET>          # schéma + templates
https://<projet>.vercel.app/admin/init?key=<SEED_SECRET>&demo=1   # + mission de démo
```

La réponse est un JSON listant les actions. La route est idempotente et
répond 404 si `SEED_SECRET` n'est pas défini.

**Option ligne de commande** (si votre poste peut joindre la base) :

```bash
python -m venv .venv && .venv\Scripts\activate
pip install -r requirements.txt
$env:DATABASE_URL="mysql://...:3306/db"; python seed.py --demo
```

### 4. Première connexion

L'application est fermée : il faut un compte pour y entrer. Au démarrage,
si **aucun** chauffeur ne peut se connecter, l'application en crée un
automatiquement (`ensure_login_access()` dans `app/seeding.py`) :

| | Valeur par défaut | Variable |
|---|---|---|
| Chauffeur | Ismail KILINC (fiche créée si absente) | `BOOTSTRAP_LAST_NAME` / `BOOTSTRAP_FIRST_NAME` |
| Identifiant | `ikilinc` | `BOOTSTRAP_USERNAME` |
| Mot de passe | `kent2026` | `BOOTSTRAP_PASSWORD` |

⚠️ **Changez ce mot de passe dès la première connexion** (*Chauffeurs* → sa
fiche → *Accès à l'application*), ou définissez `BOOTSTRAP_PASSWORD` avant
le premier démarrage.

Ensuite, pour ouvrir l'accès à un autre chauffeur : *Personnel* → sa fiche
→ **Accès à l'application** → cocher « Autoriser ce chauffeur à se
connecter », saisir un identifiant et un mot de passe (8 caractères
minimum), puis choisir ses **droits** : **Chauffeur** (lecture seule sur
son seul périmètre),
**Plan de ramassage** (cet écran seulement, chauffeur ou non) ou
**Administrateur** (pleins droits). Pour un utilisateur qui ne doit voir que
le Plan de ramassage, créer une fiche dans *Personnel* (« + Nouvel
utilisateur »), décocher « Chauffeur » s'il ne conduit pas, autoriser la
connexion et choisir **Plan de ramassage**.

Décocher « Autoriser… » retire l'accès et efface identifiant, mot de passe
et droits d'administration ; ses sessions en cours sont coupées
immédiatement, comme lors d'un changement de mot de passe.

**Mot de passe oublié** : sur la fiche du chauffeur, bouton *Réinitialiser
le mot de passe*. Le mot de passe redevient son identifiant (à lui
communiquer), et l'application le bloque sur l'écran « choisissez un nouveau
mot de passe » tant qu'il n'en a pas saisi un autre. Chacun peut aussi
changer le sien à tout moment en cliquant son nom dans la barre du haut.

**Se connecter** : l'identifiant est accepté sans tenir compte des
majuscules, des accents ni des espaces tapés en trop (« Jérôme » vaut
« jerome »), le correcteur du téléphone est désactivé sur l'écran de
connexion, et un bouton œil affiche le mot de passe tapé. **Se connecter
ne demande pas d'être chauffeur** : la case « Chauffeur » de la fiche
décide seulement si la personne apparaît dans le choix du chauffeur des
missions et sur le planning, quel que soit son rôle. Un compte qui a
l'accès mais ne peut pas se connecter le dit à l'enregistrement, et porte la
pastille « ⚠ connexion impossible » dans la liste du personnel. L'écran de
connexion répond le même message quelle que soit la cause (pour ne pas
révéler quels identifiants existent), mais le journal du serveur (Vercel →
Logs) en note la raison : « identifiant inconnu », « mot de passe
incorrect », « formulaire reçu vide »…, avec le numéro de la fiche, jamais
l'identifiant ni le mot de passe.

Quatre garde-fous évitent de se retrouver dehors : on ne peut retirer ni son
propre accès, ni celui du dernier compte capable de se connecter, ni ses
propres droits d'administration, ni ceux du dernier administrateur.

Les routes qui portent déjà leur propre secret restent hors connexion :
`/admin/*` (`SEED_SECRET`) et le flux `/planning/calendrier.ics`
(`CALENDAR_FEED_TOKEN`, appelé par l'application Calendrier du téléphone).

### 5. Déployer

`git push` sur la branche suivie par Vercel, ou `vercel --prod`.

### 6. Application sur téléphone

Le menu **Appli** du site (`/appli/` ; dans **Paramétrage** pour un
administrateur) montre à chacun la marche à suivre pour
son téléphone. Trois possibilités :

- le **site installé** (ci-dessous), sur tous les appareils, sans widgets ;
- l'**appli Android**, avec ses widgets ;
- les **widgets iPhone**, dans l'appli gratuite Scriptable.

#### Site installé

Le site s'installe comme une application, sans passer par les stores
(`app/routes/pwa.py`) : icône KENT sur l'écran d'accueil, ouverture en
plein écran, sans barre d'adresse.

- **Android** (Chrome) : ouvrir le site, se connecter, puis menu ⋮ →
  **Installer l'application** (ou « Ajouter à l'écran d'accueil »).
- **iPhone / iPad** (Safari) : ouvrir le site, bouton **Partager** →
  **Sur l'écran d'accueil**. L'application installée a sa propre session,
  distincte de Safari : on s'y connecte une fois au premier lancement.

**Pas de reconnexion** : la session est glissante (`refresh_auth_cookie`
dans `app/auth.py`). Chaque jour où l'application est ouverte, elle repart
pour `JWT_TTL_HOURS` (90 jours par défaut) ; on ne revoit la page de
connexion qu'après une absence plus longue, après **Se déconnecter**, ou
quand un administrateur retire l'accès ou réinitialise le mot de passe
(coupure immédiate, comme sur le site).

**Ouverture immédiate** : dès l'appui sur l'icône, l'application montre le
calendrier du mois, vide (`templates/opening.html`), pendant que le serveur
se réveille ; les missions s'y posent à leur arrivée. Cet écran est gardé sur
le téléphone et ne contient aucune donnée.

Sans réseau, l'application affiche une page « Pas de connexion » au lieu
de l'erreur du navigateur. Le site installé ne garde aucune donnée sur le
téléphone : le planning affiché est toujours celui du serveur. Sur iPhone, les liens qui
ouvrent un nouvel onglet (« Voir le PDF », œil du planning) s'ouvrent dans
l'application, pour garder la session ; le geste de retour (glisser depuis
le bord gauche) ramène à la page d'avant.

#### Widgets

| Widget | Contenu |
|---|---|
| Calendrier du mois | noms des missions aux couleurs des chauffeurs, « * » pour un brouillon ; un appui sur un jour ouvre l'agenda du site |
| Semaine | un jour par ligne, les missions avec leur heure |
| Missions à venir | la liste, jour par jour |
| Prochaine mission | en cours ou à venir : horaire, véhicule, lieu et « Y aller », vol |
| Recherche de vol | numéro et jour, ou les arrivées et départs de Roissy, d'Orly et de Beauvais |
| Vols à suivre | les vols des missions des huit prochains jours, avec Flightradar24 et Paris Aéroport |
| À vérifier | administrateurs : missions des sept prochains jours en brouillon, sans véhicule, sans horaire ou pas envoyées (à deux jours du départ) ; contrôles techniques |
| Raccourcis | Android : Nouvel OM, Planning, Missions, Vol, Tournées |

Un **chauffeur** n'y voit que ses missions. Un **administrateur** voit celles
de tous, ou d'un seul chauffeur choisi en posant le widget. Les comptes du
Plan de Ramassage n'ont pas de widgets.

`/appli/widgets.json` (`app/widgets.py`) donne d'un coup les missions du mois
précédent au mois suivant : le téléphone les relit toutes les heures et
redessine ses widgets seul. Aucune source de vols n'est interrogée. L'accès
passe par un **jeton propre aux widgets** (`issue_widget_token`, `app/auth.py`)
qui ne lit que ces missions et n'ouvre pas de session ; il cesse de marcher
quand le mot de passe change ou que l'accès est retiré. Les missions sont donc
gardées sur le téléphone ; l'appli Android les efface à la déconnexion.

#### Appli Android

Dossier `android/` : le site en plein écran et les widgets natifs, sans autre
dépendance qu'`androidx.core`. Elle n'est pas sur le Play Store : l'APK est
publié dans les *Releases* de ce dépôt, et l'appli se met à jour elle-même.
L'identifiant `com.kenttransports.planning` et la clé de signature ne doivent
jamais changer.

- `StartActivity` : le site, la connexion, les PDF (ouverts dans l'appli du
  téléphone), les pièces jointes ; `Screens` : réglages, recherche de vol ;
- `Widgets`, `Grid`, `Lists` : dessin des widgets ; `Fetch`, `Refresh`,
  `Store` : lecture horaire, redessin, données gardées ;
- `FlightApps` : Flightradar24 et Paris Aéroport ; `Update` : mises à jour.

**Première publication**, une seule fois :

1. Sur un Mac, créer la clé et enregistrer les deux secrets GitHub
   (`ANDROID_KEYSTORE`, `ANDROID_KEYSTORE_PASSWORD`) en suivant le script :

   ```bash
   bash android/outils/creer-cle.sh
   ```

2. Renseigner l'empreinte affichée dans `ANDROID_CERT_SHA256` (Vercel), puis
   redéployer le site : une variable ne vaut qu'au déploiement suivant.
3. Lancer *Actions → Android → Run workflow* sur `main`.

Ensuite, chaque changement du dossier `android/` fusionné dans `main` est
testé puis publié (`.github/workflows/android.yml`), et proposé aux téléphones
dans la journée. Garder une copie de la clé : sans elle, il faudrait
désinstaller l'appli sur chaque téléphone.

En local (Java 17 ou plus, SDK Android 36) :

```bash
cd android && ./gradlew testDebugUnitTest lintRelease
```

Les tests dessinent chaque widget dans `android/app/build/rendu/`.

#### Widgets iPhone

`app/templates/widgets/iphone.js`, un script pour Scriptable que chacun copie
depuis la page **Appli**, avec son jeton dedans. Le « Parameter » du widget dit
ce qu'il montre : `mois`, `semaine`, `missions`, `prochaine`, `vols`,
`recherche`, `verifier`, suivi au besoin du nom d'un chauffeur (`mois Exemple`).
Le script se remet à jour seul chaque jour. iOS décide du moment où il
redessine un widget, et n'y permet ni flèches ni défilement.

---

## Développement local

**Prérequis :** Python 3.10+, un MySQL local (ou distant), et le binaire
**wkhtmltopdf** (rendu PDF local) :

- Windows : `winget install wkhtmltopdf.wkhtmltox`
- macOS : `brew install --cask wkhtmltopdf` · Debian/Ubuntu : `apt install wkhtmltopdf`

```bash
python -m venv .venv && .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # éditer DATABASE_URL, SMTP_*, etc.
python seed.py --demo
python run.py               # http://localhost:8000
```

En local, `PDF_ENGINE=wkhtmltopdf` (défaut) utilise le binaire système. Pour
tester le rendu Chrome serverless en local, utiliser `vercel dev` avec
`PDF_ENGINE=http`.

## Arborescence

```
api/
  index.py             point d'entrée Vercel (WSGI Flask)
  render_pdf.js        fonction Node : HTML -> PDF (Chrome headless)
app/
  __init__.py          mise en route : la base d'abord, en parallèle du reste
  factory.py           construction de l'application Flask
  config.py            configuration (.env / variables Vercel)
  db.py               connexion MySQL + schéma
  repo.py             accès aux données (SQL brut)
  auth.py             authentification : JWT, mots de passe, garde-fou global
  pdf_service.py       rendu Jinja2 -> HTML -> PDF -> fusion pypdf
  email_service.py     envoi SMTP (basic ou OAuth2 O365)
  ical_service.py       génération du flux iCalendar (planning)
  routing.py           géocodage (BAN / TomTom), estimation de durée,
                       liens Google Maps / Waze d'un itinéraire,
                       ordre de passage le plus court (Plan de Ramassage)
  places.py            lieux : adresses prédéfinies (nom -> coordonnées GPS
                       ou adresse) et ordre « Ville, adresse » d'un libellé
  flights.py           vols : recherche (AeroDataBox, puis AirLabs), lien de suivi Paris Aéroport
  flight_tracking.py   vols : page « Suivi de vol » (un vol, tableau d'un aéroport)
  aerodatabox.py       vols : première source, AeroDataBox
  app_links.py         liens Flightradar24 / Paris Aéroport : leur appli si elle est là
  widgets.py           missions données aux widgets des téléphones
  utils.py             formats de date/heure en français
  routes/              blueprints Flask (pwa.py : application installable)
  templates/           pages Jinja2 (interface web)
  templates_data/      sources HTML/Jinja2 par défaut de l'OM et du BC
  static/              CSS, JS, logo
android/                appli Android et ses widgets (Kotlin)
seed.py                 amorçage (schéma + templates + compte d'accès + option --demo)
run.py                  serveur de dev Flask
vercel.json             config des fonctions + réécritures
requirements.txt        dépendances Python
package.json            dépendances Node (fonction de rendu PDF)
.env.example
```

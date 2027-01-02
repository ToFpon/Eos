# Éos — notes de travail

Programmes lancés à l'ouverture de session (« autostart » de freedesktop), en GTK4 / libadwaita, en Python, dans la
famille d'Odysseus, Ithaca, Nausicaa, Calypso, Télémaque, Sirène et Argos (même ossature : i18n, réglages,
fonctionnalités, vrais dialogues, tests, paquet ; reprise de Sirène). Idée de Tof : l'équivalent d'Ignition
(flattool/ignition, GJS, GNOME 50, Flatpak) pour Zorin, en .deb. Nom : Éos, l'Aurore « aux doigts de rose » qui
ouvre chaque journée dans l'Odyssée.

## Règles

- Répondre à Tof en français, tutoiement, avis francs. Messages de commit en français.
- Dossiers des dépôts chez Tof (la casse compte, dans les commandes à lui donner) : ~/argos, ~/Calypso,
  ~/Ithaca, ~/Nausicaa, ~/Odysseus, ~/Sirene, ~/Telemaque, ~/Eos (cloné par `git clone
  https://github.com/ToFpon/Eos ~/Eos`). Toujours donner les commandes complètes, `git pull` compris.
- Cible : Zorin OS 18.1 (Ubuntu 24.04, GNOME 46, X11, GTK 4.14, libadwaita 1.5, Python 3.12). Pas d'API plus
  récente (pas d'Adw.Dialog, Adw.AlertDialog, Adw.ButtonRow, Adw.Spinner…). Paquets apt seulement.
- Travail directement sur main. Publier seulement sur « on publie ».
- Le `python3` du bac à sable n'a pas `gi` : utiliser `python3.12`.
- Tout texte visible passe par `tr()` / `ntr()`. Après modification : `python3 tools/update-pot.py`, compléter
  `data/locale/en.po` et `de.po`, puis `msgfmt -c --statistics` et `msgcmp`.
- Dialogues : de vraies fenêtres (`common.AlertDialog`, `common.DialogWindow`, `Adw.PreferencesWindow`,
  `Adw.AboutWindow`). Thème du système : `data/base.css` ne fait que de la mise en page.
- Fonctionnalités facultatives dans `eos/features.py` (system_entries, user_services, run_now), consultées au moment de l'usage.
- Toute fonction passée à `idle_add` / `timeout_add` renvoie False (sauf répétition voulue).
- Noms venus des fichiers : titres de lignes en TEXTE BRUT (`window.row_title` : `set_use_markup(False)` AVANT le
  titre ; « Tom & Jerry » s'affichait vide).

## Architecture

- `backend/entries.py` (sans GTK, GLib.KeyFile ; testé par `test_entries`) :
  - Dossiers lus à chaque appel (tests) : `user_dir()` = $XDG_CONFIG_HOME/autostart, `system_dirs()` =
    $XDG_CONFIG_DIRS/autostart (le PREMIER gagne). Fichier perso du même nom = remplace celui du système (règle de
    gnome-session) → `Item` (user, system ; kind user / system / override).
  - Coupé = `Hidden=true` + `X-GNOME-Autostart-enabled=false` ; réactivé = clés retirées. Copie d'un programme du
    système identique à lui (hors ces clés) → retirée (`comparable`), le système reprend.
  - Délai : Exec = `sh -c "sleep N && exec …"` (tous les bureaux, aucun fichier à côté) ; relus aussi
    `X-GNOME-Autostart-Delay` et les `.ignition_delay.sh` d'Ignition (`split_delay`). Commande montrée = argv
    sans codes %U (`exec_argv`) joint par `shlex.join` ; la clé Exec n'est réécrite QUE si commande ou délai
    changent (`set_command`). Écriture : guillemets doubles de la norme Desktop Entry, « % » doublé (`join_exec`).
  - « Interne » (masqué sauf réglage `show_internal`) : programme du système NoDisplay, d'un autre bureau
    (OnlyShowIn / NotShowIn d'après XDG_CURRENT_DESKTOP), TryExec absent, fichier illisible.
  - Écriture sûre `write_safe` (nom caché `.eos-*` dans le dossier, fsync, `os.replace`, fsync du dossier ; droits
    gardés ; lien symbolique gardé, sa cible remplacée). Nouveau fichier réservé en `O_EXCL` (`create`), nom tiré du
    nom (`free_path` : ni chez vous ni dans le système, sinon il deviendrait une copie). Application ajoutée = son
    identifiant (« org.gnome.Calendar.desktop »), champs minimaux (pas MimeType, Actions…), traductions du nom NON
    reprises. Chaque opération rend un `Snapshot` (octets d'avant) → « Annuler » des notifications.
  - Supprimer : programme à vous → corbeille (repli suppression) ; copie d'un programme du système → retirée
    (« Rétablir l'original »).
- `ui/window.py` : `MainWindow` (Adw.NavigationView) — `ListPage` (groupes « Pour vous » / « Pour tout le monde »
  tenus à jour SANS reconstruction quand l'ordre ne change pas : défilement et focus gardés ; interrupteur par
  ligne ; recherche sans accents ; ligne « Afficher les programmes internes »), `DetailsPage` (nom, description,
  commande + choix d'un script — non exécutable : proposé de le rendre exécutable —, terminal, délai Adw.SpinRow,
  « Lancer maintenant » par GLib.spawn_async, « Rétablir l'original » / « Supprimer », ligne « Fichier » ; page
  quittée avec des changements valides = enregistrés, nouveau programme non ajouté = abandonné), `AddPage`
  (« Un script ou un programme… », « Une commande… », applications de `all_apps()` — remplacé par les tests ;
  application déjà au démarrage → sa page). Dossiers suivis par Gio.FileMonitor (relecture 250 ms après).
  Échap : recherche fermée, sinon page précédente ; Ctrl+N / F / S / W / Q / virgule, F1 et Ctrl+? (filet de
  Nausicaa pour QWERTZ).
- Services de session (fonctionnalité `user_services`, COUPÉE par défaut, idée d'un utilisateur — choix de Tof :
  seulement ceux de l'UTILISATEUR, jamais `systemctl` en root, ni même en lecture) : `backend/services.py` (sans
  GTK, `run` remplaçable : `tests/fake_systemd.py`) — `list-unit-files` + `list-units --all` en `--plain
  --no-legend`, LC_ALL=C ; montrés : activables, en marche ou en échec (pas les modèles « x@ », masqués,
  statiques arrêtés) ; sans gestionnaire utilisateur, état inconnu mais liste quand même. ESSENTIELS (`ESSENTIAL` :
  pipewire, wireplumber, dbus, gnome-*, org.freedesktop.*, gvfs-*, xdg-*, gpg-agent…) en lecture seule (`locked`,
  refusé dans le moteur même), masqués avec les programmes internes. `ui/services_ui.py` : section de la liste (en-tête puis
  sous-sections Démarrés à l'ouverture / Pas démarrés / Masqués, groupes vides cachés ; pastille d'état colorée par
  les classes du thème success / error / warning, `.eos-badge` ; demande de Tof),
  `ServicePage` (démarrer à l'ouverture, état, Démarrer / Arrêter / Redémarrer, commande, fichier, journal
  `journalctl --user -u`), `ServicesMixin` de la fenêtre ; TOUT systemctl dans un fil (`run_bg`), la plus récente
  lecture gagne ; relu au retour sur la liste, après chaque action et quand ~/.config/systemd/user change.
  « Annuler » : enable ↔ disable, start ↔ stop (pas de comparaison à l'état connu : la liste peut être en retard).
- Programme lancé par systemd (question d'un utilisateur : Tracker est dans l'autostart ET en service) : clé
  `X-GNOME-HiddenUnderSystemd=true` → sous GNOME (« GNOME » dans XDG_CURRENT_DESKTOP), gnome-session ignore
  l'entrée, le service la remplace. `Item.systemd_unit()` : None (entrée normale), nom du service (même nom que
  l'entrée, sinon que le programme ; cherché dans les dossiers d'unités, `services.unit_dirs`), "" si introuvable.
  Ligne : pas d'interrupteur, mention « systemd » ; page : explication + « Voir le service » (fonctionnalité coupée :
  proposée d'abord). Ailleurs que sous GNOME, l'entrée reste normale (elle sert).
- Retours de l'utilisateur allemand (0.2.1) : « Ouvrir dans un terminal » avec `uname -r` ne montrait RIEN (le
  terminal se referme dès la fin de la commande) → « Garder le terminal ouvert à la fin » (`Fields.keep_open`, coché
  d'office quand on demande le terminal, seulement avec lui) = `sh -c "[sleep N && ]ARGS; printf '\n%s ' '⏎';
  read -r _"` (`keep_open_script`, relu par `KEEP_RE` / `split_exec` : (délai, commande, gardé)) ; aussi pour
  « Lancer maintenant ». Réglage `delete_permanently` (coupé par défaut, Préférences → Général → Supprimer) :
  `remove(permanently=True)`, « Annuler » marche toujours (Snapshot). Interrupteur « Afficher les programmes
  internes » AU-DESSUS de « Pour tout le monde » (en bas, il partait sous la liste dépliée).
- Entrées qui ne démarrent pas ICI même activées (retour d'un utilisateur : restes de XFCE, OnlyShowIn=XFCE,
  montrés « actifs » sous GNOME, y compris des copies dans ~/.config/autostart écrites par les réglages de XFCE) :
  `Item.not_here()` → ("desktop", « XFCE ») ou ("missing", programme) ; `Entry.missing_program` = TryExec, sinon le
  premier mot de la commande (VAR=x et env sautés ; expression du shell avec $ ` ~ * ? : pas jugée). Ligne : mention
  « XFCE seulement » / « Programme absent » à la place de l'interrupteur (`not_here_text`), page : explication,
  interrupteur grisé, « Supprimer » possible. Programme du système absent (paquet retiré par `apt remove` : son
  /etc/xdg/autostart reste, conffile) → interne, masqué comme avant.
- Services MASQUÉS (retour d'un utilisateur : son Tracker masqué était « introuvable » depuis « Voir le service ») :
  `Service.masked` (file_state masked / load masked), toujours MONTRÉS (même essentiels : choix de l'utilisateur),
  « masqué », sans interrupteur ; page : explication + « Démasquer » (toujours permis, `unmask`) ; « Masquer… »
  (`mask --now`, confirmé, jamais un essentiel, « Annuler » = démasquer). Entrée liée (X-GNOME-HiddenUnderSystemd) :
  « service masqué » d'après les fichiers (`services.unit_masked` : unité → /dev/null), sans systemctl.
- Réglages faits pour TOUS les utilisateurs (retour d'un utilisateur : Tracker masqué par `sudo systemctl --global
  mask` avant Éos — « Démasquer » ne faisait rien, `--user` ne défait pas `--global`) : lus d'après les FICHIERS de
  /etc/systemd/user (`services.global_dir`, `EOS_GLOBAL_UNIT_DIR` pour les tests), jamais par systemctl en root —
  `Service.global_masked` (lien vers /dev/null), `personal_masked` (~/.config/systemd/user), `global_enabled` (lien
  dans un `*.wants` / `*.requires`). Pastille « masqué pour tous » ; page : explication + commande
  `sudo systemctl --global unmask|disable NOM` à copier (`global_command`, Éos ne la lance jamais) ; « Démasquer »
  seulement s'il y a un masque personnel ; activé pour tous → interrupteur grisé (« Masquer… » reste possible pour
  soi). Testé : `test_global_settings`, étape `services_de_session` d'ui_smoke.
  Masqué pour SOI seul (retour d'un utilisateur : « masqué » ne disait pas si les autres utilisateurs étaient
  concernés) : pastille « masqué pour vous » (`personal_masked`), sous-titre « démarré pour les autres utilisateurs »
  s'il est activé pour tous ; page : « Masqué pour vous seulement », les autres ne sont pas concernés, démarré pour
  eux s'il est activé pour tous. Les réglages des AUTRES comptes (leur ~/.config) ne sont jamais lus.
- État « pour tous » et état « pour vous » (retour du même utilisateur : update-notifier coupé par Hidden=true dans
  /etc/xdg/autostart ; l'interrupteur de la liste ne l'activait pas pour lui — `set_enabled` d'un programme du
  système intact ne faisait RIEN en activant — et rien ne distinguait les deux états). `set_enabled` : état voulu ≠
  état du système → copie personnelle, activée par des clés ÉCRITES (`Entry.set_enabled(explicit=)` : Hidden=false,
  X-GNOME-Autostart-enabled=true) ; copie redevenue identique au système (état compris) → retirée. Groupe
  « Programmes du système » (« L'interrupteur montre ce qui démarre pour vous »), pastille « coupé pour tous »
  AVANT l'interrupteur (`EntryRow.for_all`), sous-titre « activé pour vous » / « coupé pour vous seulement » quand
  la copie diffère par l'état ; page : « Lancer à l'ouverture de votre session » + « Pour tous les utilisateurs :
  activé / coupé ». Testé : `test_disabled_for_all_enabled_for_me`, `couper_programme_du_systeme` d'ui_smoke.
- Langue choisie ≠ celle du système (retour d'un utilisateur, système allemand, Éos en anglais : noms des programmes restés en
  allemand) : `entries.forced_language`, « Name[de] » lu et écrit par nous, sinon « Name » ; page d'ajout : `window.app_texts`. Langue
  du système : toujours GLib (variantes, catalogues gettext d'Ubuntu). GLib.KeyFile n'a pas de `has_key` en Python.
- Services du SYSTÈME (NetworkManager-wait-online…, démarrés avant la session) : jamais montrés, hors périmètre ; dit sur « Aucun résultat ».
- `app.py` : instance unique, une fenêtre, nom du processus « eos » (prctl).

## Chasse de décembre 2026 (tests `HuntTest`, ils échouent sur la 0.2.8)

- Lien symbolique vers une APPLICATION (« ln -s …/applications/x.desktop ~/.config/autostart/ ») : couper écrivait
  `Hidden=true` dans l'application, qui disparaissait du menu. `entries._borrowed` : le lien devient une copie, la cible
  reste intacte ; un lien de dotfiles reste un lien. `Snapshot.links` : « Annuler » remet le lien.
- Enveloppe `sh -c "sleep N && exec …"` écrite à la main avec « ~ », « $X » ou « | » : montrée et gardée telle quelle
  (`_plain`), sinon elle était réécrite entre apostrophes.
- Fichier en latin-1 : relu en cp1252 (`_load`). Disque plein : pas de fichier vide laissé par `create`.
- Service activé pour tous et masqué pour vous : l'explication « Masqué pour vous seulement » n'était jamais montrée.

## Ubuntu 26.10 (janvier 2027, essayée en vrai : mmdebstrap stonking, GTK 4.24, libadwaita 1.10, Python 3.14)

- « Lancer maintenant » : jamais `GLib.spawn_async`, celui de PyGObject 3.57 refuse une sortie envoyée à la poubelle et ne lance
  rien → `Gio.SubprocessLauncher` (`nouvelle_commande` d'ui_smoke, qui y échouait).

## Tests

```sh
python3.12 -m unittest discover -s tests            # moteur (vrais fichiers, dossiers XDG jetables)
xvfb-run -a python3.12 tests/ui_smoke.py             # doit finir par « Aucune erreur. »
LANGUAGE=en … ; LANGUAGE=de …
python3 -m pyflakes eos tests tools
```

`tests/demo.py` : session de démonstration (programmes perso / système / internes, applications avec icônes et
faux exécutables dans PATH — GIO ignore une application dont le programme manque), noms anglais si LANGUAGE=en.
À appeler AVANT d'importer Gtk.

Captures : `LANGUAGE=fr xvfb-run -a -s "-screen 0 1400x1000x24" python3.12 tools/screenshot.py SORTIE.png
[--dark] [--size=LxH] [--page=list|add|details] [--item=FICHIER] [--internal] [--search=TEXTE]
[--prefs=general|features]`. README : `docs/captures/` en français (liste, sombre, programme, ajouter,
services = `--services --page=service`, fonctionnalites, en 640x780 / 640x620) ; site : `site/img/` en anglais, sombre sauf light.png (dark, light,
details, add, system = `--page=details --item=eos-demo-calendar.desktop`, services, features). Noms de la démo
en anglais : EOS_DEMO_EN (posé par screenshot.py avec LANGUAGE=en ; pas dans ui_smoke).

## Publication (comme Argos)

Paquet, commande et module : `eos` (nom libre chez Debian sid et Ubuntu noble, vérifié le 28/11/2026). PPA
`ppa:nourpon/eos` (créé par Tof) : `tools/ppa.sh` chez Tof (noble, resolute, stonking, garde-fou « à » en fin de ligne
du changelog, puis le site par `tools/site.sh`, dossier Eos des pages perso Free). Nouvelle version : version dans
`eos/__init__.py`, `debian/eos.1`, `<release>` de la fiche AppStream, entrée de `debian/changelog` (« X~noble1 »,
date RÉELLE — `date -R`), commit « Version X » sur main : `.github/workflows/release-deb.yml` publie le .deb.
Site : `site/index.html` (anglais, tons aurore : nuit violette, rose, or ; Odysseus bleu, Ithaca violet,
Nausicaa orange, Calypso turquoise, Télémaque vert, Sirène corail, Argos doré) ; version dans la pastille et
l'accroche ; aucune ligne de plus de 512 caractères (lintian `source-is-missing`). Paquet vérifié ici :
dpkg-buildpackage, lintian sans remarque, appstreamcli validate (note pédante).

## Feuille de route

1. FAIT et publié en 0.1.0 (validé par Tof) : liste, programmes du système, ajout,
   modification, délai, terminal, lancer maintenant, annuler, traductions, paquet, site.
2. FAIT et publié en 0.2.0 (validé par Tof) : services de session (systemd utilisateur).
3. FAIT et publié en 0.2.1 (validé par Tof) : programmes lancés par systemd signalés.
4. FAIT et publié en 0.2.2 (validé par Tof) : terminal gardé ouvert, suppression définitive en option,
   interrupteur des programmes internes au-dessus des listes.
5. FAIT et publié en 0.2.3 (validé par Tof) : services masqués montrés, masquer / démasquer.
6b. FAIT et publié en 0.2.5 (validé par Tof) : entrées d'un autre bureau / programme absent signalées.
6. FAIT et publié en 0.2.4 (validé par Tof) : services rangés par état, pastilles de couleur.
7. FAIT et publié en 0.2.6 (validé par Tof) : réglages systemd faits pour tous les utilisateurs signalés.
8. FAIT et publié en 0.2.7 (validé par Tof) : état « pour tous » / « pour vous » des programmes du système, activer pour soi un
   programme coupé pour tous.
9. FAIT et publié en 0.2.8 (validé par Tof) : services masqués pour soi seul signalés (« masqué pour vous »).

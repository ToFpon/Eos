# Éos

The programs started when you log in, on GNOME, in GTK4 / libadwaita — yours and the system's, each with a
switch; add an application, a script or a command, delay it, try it right away.

![Éos](docs/captures/sombre.png)

- **Your programs and the system's** (`~/.config/autostart` and `/etc/xdg/autostart`), with a switch for each.
- **System programs turned off or edited for you alone**, without administrator rights: Éos writes a personal
  copy with the same name (what GNOME reads first); “Restore Original” removes it. The system file is never
  touched. Desktop services and programs for other desktops stay hidden unless you ask for them.
- **What is set for everyone and what is set for you**: the switch is yours; a badge says “off for everyone” when
  the system file turns a program off for all users (you can still switch it on for yourself), and the subtitle
  says “on for you” or “off for you only” when your choice differs.
- Leftovers that will not start here even switched on (entries for another desktop such as XFCE, a program that is
  no longer installed) are flagged, and can be deleted.
- **Add** an installed application, a script (made executable if needed) or a command.
- **Delay** a program a few seconds after logging in, or open it **in a terminal** (kept open at the end, to read
  what the command printed).
- **Run Now** to try it without logging out, and **Undo** after every change. Deleted programs go to the trash
  (or are deleted for good, if you prefer, in Preferences).
- Changes made elsewhere (another program, a text editor) show up right away.
- **Session services**, for experienced users (off by default, Preferences → Features): the systemd services of
  your session (`systemctl --user`) — start at login or not, start, stop, restart, with their log. Essential ones
  (PipeWire, D-Bus, GNOME…) stay read-only; system services (`systemctl` as root) are never touched. Masked services
  are listed too, with “Unmask” (and “Mask…” for non-essential ones). Services masked or enabled for every user
  (`sudo systemctl --global`) are flagged, with the command to copy; Éos never runs it.
- Programs that GNOME starts through systemd instead of their autostart entry (Tracker, GNOME settings…) are
  flagged “Started by systemd”, with a button to their service, instead of a switch that would do nothing.

Website: https://tofmicro.pages-perso.free.fr/Eos/

## Install

Ubuntu 24.04 / 26.04 / 26.10, Zorin OS 18, Linux Mint 22:

```sh
sudo add-apt-repository ppa:nourpon/eos
sudo apt update && sudo apt install eos
```

Other Debian-based distributions (Debian 13…): the .deb of the GitHub Releases, `sudo apt install ./eos_*_all.deb`.

From the sources: `bin/eos` (needs python3-gi, GTK 4.14, libadwaita 1.5).

## Credits

The idea and the layout come from [Ignition](https://github.com/flattool/ignition) by flattool (GPL-3.0, GJS,
GNOME 50 in Flatpak); Éos is a new program in Python for GNOME 46, packaged as a .deb.

## License

GPL-3.0-or-later.

---

# Éos (français)

Les programmes lancés à l'ouverture de session, sous GNOME, en GTK4 / libadwaita : les vôtres et ceux du système,
chacun avec son interrupteur ; ajouter une application, un script ou une commande, la retarder, l'essayer tout de
suite.

![Liste des programmes](docs/captures/liste.png)

- **Vos programmes et ceux du système** (`~/.config/autostart` et `/etc/xdg/autostart`), un interrupteur pour
  chacun.
- **Programmes du système coupés ou modifiés pour vous seul**, sans droits d'administrateur : Éos écrit une copie
  personnelle du même nom (celle que GNOME lit d'abord) ; « Rétablir l'original » la retire. Le fichier du
  système n'est jamais touché. Les services du bureau et les programmes d'autres bureaux restent masqués, sauf
  sur demande.
- **Ce qui est réglé pour tous et ce qui l'est pour vous** : l'interrupteur est le vôtre ; une pastille « coupé
  pour tous » signale un programme coupé pour tous les utilisateurs par le fichier du système (vous pouvez quand
  même l'activer pour vous), et le sous-titre dit « activé pour vous » ou « coupé pour vous seulement » quand votre
  choix diffère.
- Les restes qui ne démarrent pas ici même activés (entrées d'un autre bureau comme XFCE, programme désinstallé)
  sont signalés, et peuvent être supprimés.
- **Ajouter** une application installée, un script (rendu exécutable s'il le faut) ou une commande.
- **Retarder** un programme de quelques secondes après l'ouverture de session, ou l'ouvrir **dans un terminal**
  (gardé ouvert à la fin, pour lire ce qu'a affiché la commande).
- **Lancer maintenant** pour l'essayer sans fermer la session, et **Annuler** après chaque changement. Un
  programme supprimé va à la corbeille (ou est supprimé pour de bon, au choix, dans les Préférences).
- Un changement fait ailleurs (autre programme, éditeur de texte) apparaît tout de suite.
- **Services de session**, pour les utilisateurs avertis (coupés par défaut, Préférences → Fonctionnalités) : les
  services systemd de votre session (`systemctl --user`) — démarrés à l'ouverture de session ou non, démarrer,
  arrêter, redémarrer, avec leur journal. Les essentiels (PipeWire, D-Bus, GNOME…) restent en lecture seule ; les
  services du système (`systemctl` en root) ne sont jamais touchés. Les services masqués sont listés aussi, avec
  « Démasquer » (et « Masquer… » pour les non essentiels). Les services masqués ou activés pour tous les
  utilisateurs (`sudo systemctl --global`) sont signalés, avec la commande à copier ; Éos ne la lance jamais.
- Les programmes que GNOME lance par systemd plutôt que par leur entrée d'autostart (Tracker, réglages de GNOME…)
  sont signalés « Lancé par systemd », avec un bouton vers leur service, au lieu d'un interrupteur sans effet.

| Un programme | Ajouter | Un service de session |
|---|---|---|
| ![Un programme](docs/captures/programme.png) | ![Ajouter](docs/captures/ajouter.png) | ![Un service](docs/captures/services.png) |

```sh
sudo add-apt-repository ppa:nourpon/eos
sudo apt update && sudo apt install eos
```

Idée et présentation reprises d'[Ignition](https://github.com/flattool/ignition) (flattool, GPL-3.0) ; Éos est
un nouveau programme en Python pour GNOME 46, en .deb.

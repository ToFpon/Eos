"""Session de démonstration (tests et captures) : dossiers XDG jetables avec des programmes au démarrage « pour
vous » et « pour tout le monde », des applications installées et leurs icônes. À appeler AVANT d'importer Gtk
(le thème d'icônes et la liste des applications lisent XDG_DATA_DIRS au démarrage)."""

import os
import tempfile

ICON = """<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">
<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{a}"/>
<stop offset="1" stop-color="{b}"/></linearGradient></defs>
<rect x="4" y="4" width="56" height="56" rx="14" fill="url(#g)"/>
<text x="32" y="42" font-family="sans-serif" font-size="26" font-weight="bold" text-anchor="middle"
 fill="#fff">{t}</text></svg>"""

# id : (nom, description, commande, icône (couleurs, lettre), autres clés)
SYSTEM = {
    "eos-demo-calendar.desktop": ("Rappels d'agenda", "Prévient des rendez-vous de votre agenda",
                                  "agenda-rappels", ("#e66100", "#c64600", "A"), ""),
    "eos-demo-updates.desktop": ("Mises à jour logicielles", "Cherche les mises à jour chaque jour",
                                 "mises-a-jour --auto", ("#3584e4", "#1c71d8", "M"), ""),
    "eos-demo-phone.desktop": ("Connexion du téléphone", "Notifications et fichiers de votre téléphone",
                               "telephone-connect", ("#26a269", "#1e8a57", "T"), ""),
    "eos-demo-orca.desktop": ("Lecteur d'écran", "Lit l'écran à voix haute", "lecteur-ecran",
                              ("#613583", "#4a2766", "L"), "X-GNOME-Autostart-enabled=false\n"),
    "eos-demo-keyring.desktop": ("Trousseau de clés : SSH", "Agent SSH du trousseau", "gnome-keyring-daemon",
                                 None, "NoDisplay=true\n"),
    "eos-demo-kde.desktop": ("Applet réseau (KDE)", "", "nm-applet", None, "OnlyShowIn=KDE;\n"),
    # comme Tracker : lancé par systemd sous GNOME (X-GNOME-HiddenUnderSystemd), l'entrée ne sert qu'ailleurs
    "eos-demo-indexer.desktop": ("Indexation des fichiers", "Prépare la recherche de fichiers", "indexeur",
                                 ("#865e3c", "#63452c", "I"), "X-GNOME-HiddenUnderSystemd=true\n"),
}
USER = {
    "eos-demo-notes.desktop": ("Notes du matin", "Ouvre les notes du jour", "notes --aujourd-hui",
                               ("#f6d32d", "#e5a50a", "N"), ""),
    "eos-demo-sync.desktop": ("Synchronisation", "Garde vos dossiers à jour sur tous vos appareils",
                              "sh -c \"sleep 20 && exec synchro --minimise\"", ("#2ec27e", "#26a269", "S"), ""),
    "eos-demo-chat.desktop": ("Discussion", "Messagerie de la famille", "discussion --cache",
                              ("#33b2a4", "#2190a4", "D"), "Hidden=true\nX-GNOME-Autostart-enabled=false\n"),
    "eos-demo-backup.desktop": ("Sauvegarde du soir", "", "/home/tof/scripts/sauvegarde.sh",
                                None, "Terminal=true\n"),
}
APPS = {
    "eos-demo-weather.desktop": ("Météo", "Prévisions de votre ville", "meteo", ("#62a0ea", "#3584e4", "M")),
    "eos-demo-music.desktop": ("Musique", "Écouter votre musique", "musique %U", ("#c061cb", "#9141ac", "♪")),
    "eos-demo-mail.desktop": ("Courrier", "Lire et écrire des courriels", "courrier %u", ("#1c71d8", "#1a5fb4",
                                                                                             "@")),
    "eos-demo-chat.desktop": ("Discussion", "Messagerie de la famille", "discussion", ("#33b2a4", "#2190a4", "D")),
    "eos-demo-notes.desktop": ("Notes", "Prendre des notes", "notes", ("#f6d32d", "#e5a50a", "N")),
    "eos-demo-photos.desktop": ("Photos", "Regarder vos photos", "photos %F", ("#e01b24", "#c01c28", "P")),
    "eos-demo-terminal.desktop": ("Terminal", "Ligne de commande", "terminal", ("#3d3846", "#241f31", ">")),
    "eos-demo-files.desktop": ("Fichiers", "Parcourir vos dossiers", "fichiers %U", ("#62a0ea", "#1c71d8", "F")),
}


EN = {
    "Rappels d'agenda": "Calendar Reminders", "Prévient des rendez-vous de votre agenda": "Reminds you of your appointments",
    "Mises à jour logicielles": "Software Updates", "Cherche les mises à jour chaque jour": "Looks for updates every day",
    "Connexion du téléphone": "Phone Connection", "Notifications et fichiers de votre téléphone":
        "Notifications and files from your phone",
    "Lecteur d'écran": "Screen Reader", "Lit l'écran à voix haute": "Reads the screen aloud",
    "Trousseau de clés : SSH": "Keyring: SSH", "Agent SSH du trousseau": "SSH agent of the keyring",
    "Applet réseau (KDE)": "Network Applet (KDE)",
    "Indexation des fichiers": "File Indexing", "Prépare la recherche de fichiers": "Prepares the file search",
    "Notes du matin": "Morning Notes", "Ouvre les notes du jour": "Opens today's notes",
    "Synchronisation": "Sync", "Garde vos dossiers à jour sur tous vos appareils":
        "Keeps your folders up to date on all your devices",
    "Discussion": "Chat", "Messagerie de la famille": "Family messaging",
    "Sauvegarde du soir": "Evening Backup",
    "Météo": "Weather", "Prévisions de votre ville": "Forecast for your town",
    "Musique": "Music", "Écouter votre musique": "Listen to your music",
    "Courrier": "Mail", "Lire et écrire des courriels": "Read and write emails",
    "Notes": "Notes", "Prendre des notes": "Take notes",
    "Photos": "Photos", "Regarder vos photos": "Look at your photos",
    "Terminal": "Terminal", "Ligne de commande": "Command line",
    "Fichiers": "Files", "Parcourir vos dossiers": "Browse your folders",
}


def _desktop(name, comment, command, icon_id, extra):
    if os.environ.get("EOS_DEMO_EN"):                  # captures du site (tools/screenshot.py, LANGUAGE=en)
        name, comment = EN.get(name, name), EN.get(comment, comment)
    text = f"[Desktop Entry]\nType=Application\nName={name}\nExec={command}\n"
    if comment:
        text += f"Comment={comment}\n"
    if icon_id:
        text += f"Icon={icon_id}\n"
    return text + extra


def make(root: str = "") -> str:
    root = root or tempfile.mkdtemp(prefix="eos-demo-")
    conf, xdg, share = (os.path.join(root, d) for d in ("config", "xdg", "share"))
    icons = os.path.join(share, "icons", "hicolor", "scalable", "apps")
    for d in (os.path.join(conf, "autostart"), os.path.join(xdg, "autostart"), icons,
              os.path.join(share, "applications")):
        os.makedirs(d, exist_ok=True)

    def icon(fid, spec):
        if not spec:
            return ""
        name = fid[:-len(".desktop")]
        with open(os.path.join(icons, name + ".svg"), "w", encoding="utf-8") as fh:
            fh.write(ICON.format(a=spec[0], b=spec[1], t=spec[2]))
        return name

    for folder, table in ((os.path.join(xdg, "autostart"), SYSTEM), (os.path.join(conf, "autostart"), USER)):
        for fid, (name, comment, command, spec, extra) in table.items():
            with open(os.path.join(folder, fid), "w", encoding="utf-8") as fh:
                fh.write(_desktop(name, comment, command, icon(fid, spec), extra))
    for fid, (name, comment, command, spec) in APPS.items():
        with open(os.path.join(share, "applications", fid), "w", encoding="utf-8") as fh:
            fh.write(_desktop(name, comment, command, icon(fid, spec), "Categories=Utility;\n"))
    units = os.path.join(conf, "systemd", "user")
    os.makedirs(units, exist_ok=True)
    with open(os.path.join(units, "eos-demo-indexer.service"), "w", encoding="utf-8") as fh:
        fh.write("[Unit]\nDescription=Indexation des fichiers\n\n[Service]\nExecStart=indexeur\n")
    bindir = os.path.join(root, "bin")              # GIO ignore une application dont le programme manque
    os.makedirs(bindir, exist_ok=True)
    for prog in ("agenda-rappels", "mises-a-jour", "telephone-connect", "lecteur-ecran", "indexeur", "notes", "synchro",
                 "discussion", "meteo", "musique", "courrier", "photos", "terminal", "fichiers"):
        path = os.path.join(bindir, prog)
        with open(path, "w") as fh:
            fh.write("#!/bin/sh\nexit 0\n")
        os.chmod(path, 0o755)
    if bindir not in os.environ.get("PATH", ""):
        os.environ["PATH"] = bindir + ":" + os.environ.get("PATH", "/usr/bin:/bin")
    os.environ["XDG_CONFIG_HOME"] = conf
    os.environ["XDG_CONFIG_DIRS"] = xdg
    os.environ["XDG_DATA_HOME"] = os.path.join(root, "data-home")
    os.environ["XDG_DATA_DIRS"] = share + ":/usr/local/share:/usr/share"     # icônes Adwaita
    os.environ["XDG_CURRENT_DESKTOP"] = "GNOME"
    os.environ["XDG_CACHE_HOME"] = os.path.join(root, "cache")
    return root

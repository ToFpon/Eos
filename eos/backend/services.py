"""Services de session : unités systemd de l'UTILISATEUR (`systemctl --user`), sans GTK. Ceux du système (réseau,
impression…) ne sont jamais touchés : ils démarrent avec la machine, demandent root, et en couper un peut casser le
système (choix de Tof, sur la remarque d'un utilisateur à propos de l'outil de MX Linux).

Lecture : `list-unit-files` (activé au démarrage ou non) + `list-units --all` (en marche, arrêté, en échec) ; sans
gestionnaire utilisateur (bac à sable, session sans systemd), l'état reste inconnu mais la liste s'affiche.
Services essentiels de la session (son, D-Bus, GNOME, portails…) : en lecture seule (`locked`).
Toutes les commandes passent par `run` (remplaçable : tests) et sont appelées HORS du fil principal par l'interface.
"""

from __future__ import annotations

import fnmatch
import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Callable, Optional

TIMEOUT = 15
TOGGLABLE = ("enabled", "disabled", "enabled-runtime", "linked", "linked-runtime")

# Services sans lesquels la session ne marche plus (son, bus, bureau, portails, clés, indexation…) : lecture seule
ESSENTIAL = ("pipewire*", "wireplumber*", "filter-chain*", "pulseaudio*", "dbus*", "dbus-broker*", "gnome-*",
             "org.gnome.*", "org.freedesktop.*", "gvfs-*", "xdg-*", "at-spi*", "systemd-*", "gpg-agent*",
             "gcr-ssh-agent*", "ssh-agent*", "keyboxd*", "dirmngr*", "dconf*", "tracker*", "localsearch*",
             "tinysparql*", "evolution-*", "snapd.*", "obex*", "mpris-proxy*", "zorin-*", "ubuntu-*",
             "glib-pacrunner*", "pk-debconf-helper*", "speech-dispatcher*", "app-*", "session-*")


def global_dir() -> str:
    """Réglages des services utilisateur pour TOUS les utilisateurs (`sudo systemctl --global …`) ; tests : variable."""
    return os.environ.get("EOS_GLOBAL_UNIT_DIR") or "/etc/systemd/user"


def personal_dir() -> str:
    home = os.path.expanduser("~")
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "systemd", "user")


def unit_dirs() -> list[str]:
    """Dossiers des unités systemd de l'utilisateur, dans l'ordre de systemd."""
    home = os.path.expanduser("~")
    data = os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    dirs = [personal_dir(), global_dir(), os.path.join(data, "systemd", "user")]
    dirs += [os.path.join(d, "systemd", "user")
             for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    return dirs + ["/usr/local/lib/systemd/user", "/usr/lib/systemd/user", "/lib/systemd/user"]


def unit_exists(name: str) -> bool:
    return any(os.path.exists(os.path.join(d, name)) for d in unit_dirs())


def _default_run(args: list[str]) -> subprocess.CompletedProcess:
    env = dict(os.environ, LC_ALL="C", SYSTEMD_COLORS="0", SYSTEMD_PAGER="")
    return subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=TIMEOUT, env=env,
                          stdin=subprocess.DEVNULL)


run: Callable[[list[str]], subprocess.CompletedProcess] = _default_run


def available() -> bool:
    return shutil.which("systemctl") is not None


class ServiceError(Exception):
    pass


@dataclass
class Service:
    name: str                       # « syncthing.service »
    file_state: str = ""            # enabled, disabled, static, masked, indirect…
    load: str = ""                  # loaded, not-found…
    active: str = ""                # active, inactive, failed, activating… ; "" = inconnu
    sub: str = ""                   # running, dead, exited…
    description: str = ""
    # Réglages faits pour TOUS les utilisateurs (`sudo systemctl --global`, dans /etc/systemd/user) : ils passent avant
    # ceux de `systemctl --user`, qui n'y peut rien (retour d'un utilisateur : Tracker masqué « globalement » avant
    # l'installation d'Éos, « Démasquer » ne faisait rien).
    global_masked: bool = False
    personal_masked: bool = False
    global_enabled: bool = False

    @property
    def title(self) -> str:
        return self.description or self.name.removesuffix(".service")

    @property
    def enabled(self) -> bool:
        return self.file_state.startswith("enabled") or self.file_state.startswith("linked")

    @property
    def togglable(self) -> bool:
        return self.file_state in TOGGLABLE

    @property
    def running(self) -> bool:
        return self.active in ("active", "activating", "reloading")

    @property
    def failed(self) -> bool:
        return self.active == "failed"

    @property
    def masked(self) -> bool:
        """Masqué (`systemctl --user mask`) : ne démarre plus du tout, ni à l'ouverture ni à la demande."""
        return self.file_state.startswith("masked") or self.load == "masked"

    @property
    def locked(self) -> bool:
        return any(fnmatch.fnmatch(self.name, pat) for pat in ESSENTIAL)

    def shown(self) -> bool:
        """Dans la liste : ce qu'on peut activer au démarrage, ce qui tourne / a échoué maintenant, et les MASQUÉS
        (choix de l'utilisateur, montrés pour qu'il les retrouve ; retour d'un utilisateur : Tracker masqué était
        « introuvable »). Les modèles (« x@.service ») n'y ont rien à faire."""
        if self.name.endswith("@.service") or self.load == "not-found":
            return False
        return self.masked or self.togglable or self.running or self.failed


def _lines(args: list[str]) -> list[str]:
    try:
        r = run(args)
    except (OSError, subprocess.SubprocessError):
        return []
    if r.returncode != 0:
        return []
    return [ln for ln in r.stdout.splitlines() if ln.strip()]


def scan() -> list[Service]:
    units: dict[str, Service] = {}
    for ln in _lines(["systemctl", "--user", "list-unit-files", "--type=service", "--no-legend", "--no-pager",
                      "--plain"]):
        parts = ln.split()
        if parts and parts[0].endswith(".service"):
            units[parts[0]] = Service(parts[0], file_state=parts[1] if len(parts) > 1 else "")
    for ln in _lines(["systemctl", "--user", "list-units", "--type=service", "--all", "--no-legend", "--no-pager",
                      "--plain"]):
        parts = ln.split(None, 4)
        if len(parts) < 4 or not parts[0].endswith(".service"):
            continue
        s = units.setdefault(parts[0], Service(parts[0]))
        s.load, s.active, s.sub = parts[1], parts[2], parts[3]
        s.description = parts[4].strip() if len(parts) > 4 else ""
    for s in units.values():
        s.global_masked = _masked_in(global_dir(), s.name)
        s.personal_masked = _masked_in(personal_dir(), s.name)
        s.global_enabled = _wanted_in(global_dir(), s.name)
    return sorted((s for s in units.values() if s.shown()), key=lambda s: (s.title.casefold(), s.name))


def _masked_in(folder: str, name: str) -> bool:
    p = os.path.join(folder, name)
    return os.path.lexists(p) and os.path.realpath(p) == "/dev/null"


def _wanted_in(folder: str, name: str) -> bool:
    """Activé dans ce dossier : un lien dans un « *.wants » ou « *.requires »."""
    try:
        subs = os.listdir(folder)
    except OSError:
        return False
    return any(d.endswith((".wants", ".requires")) and os.path.lexists(os.path.join(folder, d, name)) for d in subs)


def global_command(action: str, name: str) -> str:
    """Commande à taper soi-même (Éos ne lance jamais rien en root, choix de Tof)."""
    return f"sudo systemctl --global {action} {name}"


def _act(*args: str):
    try:
        r = run(["systemctl", "--user", *args])
    except (OSError, subprocess.SubprocessError) as e:
        raise ServiceError(str(e)) from None
    if r.returncode != 0:
        raise ServiceError((r.stderr or r.stdout).strip() or f"systemctl {' '.join(args)}: {r.returncode}")


def _guard(s: Service):
    if s.locked:
        raise ServiceError("locked")


def set_enabled(s: Service, on: bool):
    _guard(s)
    _act("enable" if on else "disable", s.name)


def start(s: Service):
    _guard(s)
    _act("start", s.name)


def stop(s: Service):
    _guard(s)
    _act("stop", s.name)


def restart(s: Service):
    _guard(s)
    _act("restart", s.name)


def mask(s: Service):
    """Masquer (et arrêter) : jamais un essentiel."""
    _guard(s)
    _act("mask", "--now", s.name)


def unmask(s: Service):
    """Démasquer : toujours permis, même pour un essentiel (on revient à la normale)."""
    _act("unmask", s.name)


def unit_masked(name: str) -> bool:
    """Masqué d'après les fichiers (sans systemctl) : la première unité trouvée pointe sur /dev/null."""
    for d in unit_dirs():
        p = os.path.join(d, name)
        if os.path.lexists(p):
            return os.path.realpath(p) == "/dev/null"
    return False


@dataclass
class Details:
    path: str = ""                  # fichier de l'unité
    since: str = ""                 # depuis quand dans son état actuel
    command: str = ""               # première commande lancée


def details(name: str) -> Details:
    d = Details()
    for ln in _lines(["systemctl", "--user", "show", "--no-pager", "-p", "FragmentPath",
                      "-p", "StateChangeTimestamp", "-p", "ExecStart", name]):
        key, _sep, value = ln.partition("=")
        if key == "FragmentPath":
            d.path = value
        elif key == "StateChangeTimestamp":
            d.since = value
        elif key == "ExecStart" and not d.command:
            # « { path=/usr/bin/x ; argv[]=/usr/bin/x --flag ; ignore_errors=no ; … } »
            if "argv[]=" in value:
                d.command = value.split("argv[]=", 1)[1].split(" ;", 1)[0].strip()
    return d


def journal(name: str, lines: int = 60) -> Optional[str]:
    """Dernières lignes du journal du service (None : journal illisible)."""
    try:
        r = run(["journalctl", "--user", "-u", name, "-n", str(lines), "--no-pager", "-o", "short-iso",
                 "--quiet"])
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return r.stdout.strip()

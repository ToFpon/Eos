"""Programmes lancés à l'ouverture de session : fichiers .desktop des dossiers « autostart » (norme
freedesktop « Desktop Application Autostart »). Sans GTK : GLib.KeyFile seulement, testé à part.

- Pour vous : $XDG_CONFIG_HOME/autostart (~/.config/autostart).
- Pour tout le monde : $XDG_CONFIG_DIRS/autostart (/etc/xdg/autostart), le premier dossier gagne.
- Un fichier personnel du MÊME NOM remplace celui du système (c'est ce que fait gnome-session) : couper ou
  modifier un programme du système en écrit une copie personnelle, sans droits d'administrateur ; « Rétablir »
  retire la copie.

Coupé = `Hidden=true` (la norme, suivi partout) ET `X-GNOME-Autostart-enabled=false` (ce qu'écrit l'ancien
« Applications au démarrage » de GNOME). Délai : la commande est enveloppée dans `sh -c "sleep N && exec …"`
(marche sous tous les bureaux, sans fichier à côté) ; on relit aussi `X-GNOME-Autostart-Delay` et les scripts
`.ignition_delay.sh` d'Ignition.

Écriture sûre : nom caché dans le même dossier, fsync, `os.replace`, fsync du dossier ; un lien symbolique
(gestionnaire de dotfiles) garde son lien, le vrai fichier est remplacé. Chaque opération rend un instantané
(`Snapshot`) qui la défait (« Annuler » des notifications).
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import tempfile
from dataclasses import dataclass, field
from typing import Optional

from gi.repository import GLib

from .. import i18n

GROUP = "Desktop Entry"
SUFFIX = ".desktop"
ENABLE_KEYS = ("Hidden", "X-GNOME-Autostart-enabled")
FIELD_CODES = set("fFuUdDnNickvm")
DELAY_RE = re.compile(r"sleep (\d+) && exec (.+)", re.S)
# terminal gardé ouvert à la fin (sinon il se ferme aussitôt : « uname -r » ne montrait rien, retour d'un utilisateur)
KEEP_RE = re.compile(r"(?:sleep (\d+) && )?(.+?); printf '\\n%s ' .+; read -r _", re.S)
KEEP_MSG = "⏎"
MAX_DELAY = 3600


def forced_language() -> str:
    """Langue choisie dans les Préférences si ce n'est pas celle du système, sinon « »."""
    lang = i18n.LANGUAGE if i18n.settings["language"] in i18n.SUPPORTED else ""
    return "" if lang == GLib.get_language_names()[0].split(".")[0].split("_")[0] else lang
KF_FLAGS = GLib.KeyFileFlags.KEEP_COMMENTS | GLib.KeyFileFlags.KEEP_TRANSLATIONS


class EntryError(Exception):
    pass


# ------------------------------------------------------------------ dossiers

def user_dir() -> str:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "autostart")


def system_dirs() -> list[str]:
    dirs = [d for d in (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":") if d]
    out = []
    for d in dirs:
        p = os.path.join(d, "autostart")
        if p not in out:
            out.append(p)
    return out


def current_desktops() -> list[str]:
    return [d for d in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":") if d]


# ------------------------------------------------------------------ commande (clé Exec)

_RESERVED = set(" \t\n\"'\\><~|&;$*?#()`")


def desktop_quote(arg: str) -> str:
    """Un argument écrit pour la clé Exec (norme Desktop Entry : guillemets doubles, \\ devant " ` $ \\ ;
    « % » doublé)."""
    arg = arg.replace("%", "%%")
    if arg and not (set(arg) & _RESERVED) and "=" not in arg[:1]:
        return arg
    return '"' + re.sub(r'(["`$\\])', r"\\\1", arg) + '"'


def join_exec(argv: list[str]) -> str:
    return " ".join(desktop_quote(a) for a in argv)


def _unescape_codes(arg: str) -> str:
    return re.sub(r"%(.)", lambda m: "%" if m.group(1) == "%" else ("" if m.group(1) in FIELD_CODES
                                                                     else m.group(0)), arg)


def exec_argv(exec_str: str) -> list[str]:
    """Arguments d'une clé Exec : codes %f / %U… retirés (rien à ouvrir au démarrage), « %% » → « % »."""
    try:
        _ok, argv = GLib.shell_parse_argv(exec_str)
    except GLib.Error as e:
        raise EntryError(e.message) from None
    out = []
    for a in argv:
        if len(a) == 2 and a[0] == "%" and a[1] in FIELD_CODES:
            continue
        out.append(_unescape_codes(a))
    return out


def command_argv(command: str) -> list[str]:
    """Arguments d'une commande tapée par l'utilisateur (syntaxe du shell, guillemets compris)."""
    command = command.strip()
    if not command:
        raise EntryError("empty")
    try:
        _ok, argv = GLib.shell_parse_argv(command)
    except GLib.Error as e:
        raise EntryError(e.message) from None
    return argv


def show_command(argv: list[str]) -> str:
    return shlex.join(argv)


def program_found(command: str) -> bool:
    """Le programme de la commande existe-t-il ? (prévenir, sans bloquer)"""
    try:
        prog = command_argv(command)[0]
    except (EntryError, IndexError):
        return False
    if "/" in prog:
        return os.path.isfile(os.path.expanduser(prog)) and os.access(os.path.expanduser(prog), os.X_OK)
    return GLib.find_program_in_path(prog) is not None


def keep_open_script(argv: list[str]) -> str:
    """Commande, puis « ⏎ » et attente d'Entrée : le terminal reste ouvert pour lire ce qu'elle affiche."""
    return f"{shlex.join(argv)}; printf '\\n%s ' {shlex.quote(KEEP_MSG)}; read -r _"


def build_exec(command: str, delay: int = 0, keep_open: bool = False) -> str:
    argv = command_argv(command)
    delay = max(0, min(MAX_DELAY, int(delay)))
    wait = f"sleep {delay} && " if delay else ""
    if keep_open:
        return join_exec(["sh", "-c", wait + keep_open_script(argv)])
    if delay:
        return join_exec(["sh", "-c", f"{wait}exec {shlex.join(argv)}"])
    return join_exec(argv)


def _plain(command: str) -> bool:
    """Commande que le shell lirait comme nous (sans « ~ », « $X », « | »…). Une enveloppe écrite à la main,
    `sh -c "sleep 10 && exec conky -c ~/.conkyrc"`, était réécrite avec '~/.conkyrc' entre apostrophes dès qu'on
    changeait le délai : conky ne trouvait plus son fichier."""
    try:
        return shlex.join(command_argv(command)) == command
    except EntryError:
        return False


def split_exec(exec_str: str, gnome_delay: int = 0) -> tuple[int, str, bool]:
    """(délai, commande à montrer, terminal gardé ouvert) d'une clé Exec : nos enveloppes `sh -c "…"`."""
    try:
        argv = exec_argv(exec_str)
    except EntryError:
        return gnome_delay, exec_str, False
    if len(argv) == 3 and argv[0] == "sh" and argv[1] == "-c":
        m = KEEP_RE.fullmatch(argv[2])
        if m and _plain(m.group(2)):
            return int(m.group(1) or 0), m.group(2), True
    d, cmd = split_delay(exec_str, gnome_delay)
    return d, cmd, False


def split_delay(exec_str: str, gnome_delay: int = 0) -> tuple[int, str]:
    """(délai, commande à montrer) d'une clé Exec : notre enveloppe `sh -c "sleep N && exec …"`, le script
    d'Ignition, sinon la clé X-GNOME-Autostart-Delay."""
    try:
        argv = exec_argv(exec_str)
    except EntryError:
        return gnome_delay, exec_str
    if len(argv) == 3 and argv[0] == "sh" and argv[1] == "-c":
        m = DELAY_RE.fullmatch(argv[2])
        if m and _plain(m.group(2)):
            return int(m.group(1)), m.group(2)
    if len(argv) == 1 and argv[0].endswith(".ignition_delay.sh"):
        try:
            with open(argv[0], encoding="utf-8") as fh:
                lines = fh.read().split("\n")
            m = re.fullmatch(r"\s*sleep\s+(\d+)\s+&&\s+(.+?)\s*", lines[1] if len(lines) > 1 else "")
            if m:
                return int(m.group(1)), m.group(2) if _plain(m.group(2)) else show_command(["sh", "-c", m.group(2)])
        except OSError:
            pass
    return gnome_delay, show_command(argv) if argv else ""


# ------------------------------------------------------------------ écriture sûre

def _real(path: str) -> str:
    return os.path.realpath(path) if os.path.islink(path) else path


def _borrowed(target: str) -> bool:
    """Lien vers un fichier qui n'est pas À l'autostart (« ln -s …/applications/x.desktop ~/.config/autostart/ »,
    geste courant) : l'écrire toucherait l'application elle-même — `Hidden=true` la retirait du menu — ou serait
    refusé (/usr/share). Un lien de dotfiles, lui, reste un lien."""
    return "applications" in os.path.dirname(target).split(os.sep) or not os.access(os.path.dirname(target), os.W_OK) \
        or (os.path.exists(target) and not os.path.isfile(target))


def write_safe(path: str, data: bytes):
    target = _real(path)
    if target != path and _borrowed(target):
        target = path                           # le lien devient une vraie copie, sa cible reste intacte
    folder = os.path.dirname(target)
    os.makedirs(folder, exist_ok=True)
    mode = None
    try:
        mode = os.stat(target).st_mode & 0o7777 if not os.path.islink(target) else None
    except FileNotFoundError:
        pass
    fd, tmp = tempfile.mkstemp(prefix=".eos-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode if mode is not None else 0o644)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    try:
        dfd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


def _read_bytes(path: str) -> Optional[bytes]:
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except FileNotFoundError:
        return None


@dataclass
class Snapshot:
    """État de fichiers AVANT une opération : `restore()` la défait."""
    files: dict = field(default_factory=dict)       # chemin → octets, ou None (n'existait pas)
    links: dict = field(default_factory=dict)       # chemin → cible, pour un lien symbolique

    def keep(self, *paths: str):
        for p in paths:
            if p and p not in self.files:
                self.files[p] = _read_bytes(p)
                if os.path.islink(p):
                    self.links[p] = os.readlink(p)
        return self

    def restore(self):
        for p, data in self.files.items():
            if data is None:
                try:
                    os.remove(p)
                except FileNotFoundError:
                    pass
            else:
                if p in self.links and not os.path.islink(p):       # lien retiré, ou devenu une copie : remis
                    if os.path.lexists(p):
                        os.remove(p)
                    os.symlink(self.links[p], p)
                    if _read_bytes(p) == data:
                        continue
                write_safe(p, data)


def trash_or_delete(path: str):
    from gi.repository import Gio
    try:
        Gio.File.new_for_path(path).trash(None)
    except GLib.Error:
        os.remove(path)


# ------------------------------------------------------------------ une entrée (un fichier)

def _load(kf: GLib.KeyFile, path: str):
    """Vieux fichier en latin-1 : GLib le lit, puis PyGObject lève à l'écriture (l'interrupteur ne faisait rien, sans
    un mot) → relu en cp1252, écrit ensuite en UTF-8 comme le veut la norme."""
    with open(path, "rb") as fh:
        data = fh.read()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("cp1252", "replace")
    kf.load_from_data(text, len(text.encode("utf-8")), KF_FLAGS)


class Entry:
    """Un fichier .desktop d'un dossier autostart."""

    def __init__(self, path: str, source: str):
        self.path = path
        self.source = source                # "user" ou "system"
        self.file_id = os.path.basename(path)
        self.kf = GLib.KeyFile()
        self.error = ""
        try:
            _load(self.kf, path)
            if not self.kf.has_group(GROUP):
                self.error = "no group"
        except GLib.Error as e:
            self.error = e.message
        except OSError as e:
            self.error = e.strerror or str(e)

    @classmethod
    def blank(cls, path: str) -> "Entry":
        e = cls.__new__(cls)
        e.path, e.source, e.file_id, e.error = path, "user", os.path.basename(path), ""
        e.kf = GLib.KeyFile()
        e.kf.set_string(GROUP, "Type", "Application")
        return e

    def copy_to(self, path: str) -> "Entry":
        e = Entry.blank(path)
        text = self.data().decode("utf-8", "replace")
        e.kf.load_from_data(text, len(text.encode("utf-8")), KF_FLAGS)
        return e

    # --- lecture ---

    def _str(self, key: str, default: str = "") -> str:
        try:
            return self.kf.get_string(GROUP, key)
        except GLib.Error:
            return default

    def _bool(self, key: str, default: bool = False) -> bool:
        try:
            return self.kf.get_boolean(GROUP, key)
        except GLib.Error:
            return default

    def _list(self, key: str) -> list[str]:
        try:
            return [s for s in self.kf.get_string_list(GROUP, key) if s]
        except GLib.Error:
            return []

    def _locale_key(self, key: str) -> str:
        """Langue choisie dans les Préférences, autre que celle du système : « Name[de] » s'il existe, sinon « Name ».
        « » : langue du système, GLib fait mieux que nous (variantes, catalogues d'Ubuntu)."""
        lang = forced_language()
        if not lang:
            return ""
        return f"{key}[{lang}]" if self._str(f"{key}[{lang}]") else key

    def _locale(self, key: str) -> str:
        own = self._locale_key(key)
        if own:
            return self._str(own)
        try:
            return self.kf.get_locale_string(GROUP, key, None)
        except GLib.Error:
            return ""

    @property
    def name(self) -> str:
        return self._locale("Name") or os.path.splitext(self.file_id)[0]

    @property
    def comment(self) -> str:
        return self._locale("Comment")

    @property
    def exec(self) -> str:
        return self._str("Exec")

    @property
    def icon(self) -> str:
        return self._str("Icon")

    @property
    def terminal(self) -> bool:
        return self._bool("Terminal")

    @property
    def enabled(self) -> bool:
        return not self._bool("Hidden") and self._bool("X-GNOME-Autostart-enabled", True)

    @property
    def no_display(self) -> bool:
        return self._bool("NoDisplay")

    @property
    def delay(self) -> int:
        return self.split()[0]

    @property
    def command(self) -> str:
        return self.split()[1]

    @property
    def keep_open(self) -> bool:
        return self.split()[2]

    def split(self) -> tuple[int, str, bool]:
        try:
            gnome = self.kf.get_integer(GROUP, "X-GNOME-Autostart-Delay")
        except GLib.Error:
            gnome = 0
        return split_exec(self.exec, max(0, gnome))

    def for_this_desktop(self, desktops: Optional[list[str]] = None) -> bool:
        desktops = current_desktops() if desktops is None else desktops
        only, never = self._list("OnlyShowIn"), self._list("NotShowIn")
        if only and not set(only) & set(desktops):
            return False
        return not (never and set(never) & set(desktops))

    @property
    def hidden_under_systemd(self) -> bool:
        """`X-GNOME-HiddenUnderSystemd=true` : sous GNOME (session menée par systemd), gnome-session ignore cette
        entrée, c'est un service systemd qui lance le programme (Tracker, réglages de GNOME…)."""
        return self._bool("X-GNOME-HiddenUnderSystemd")

    def program_missing(self) -> bool:
        return bool(self.missing_program())

    def missing_program(self) -> str:
        """Programme introuvable (TryExec, sinon le premier mot de la commande) ; "" s'il est là ou si la commande
        est une expression du shell qu'on ne sait pas juger. Cas courant : paquet désinstallé par `apt remove`, son
        entrée de /etc/xdg/autostart (fichier de configuration) est restée."""
        try_exec = self._str("TryExec")
        if try_exec:
            ok = os.access(try_exec, os.X_OK) if "/" in try_exec else GLib.find_program_in_path(try_exec)
            return "" if ok else try_exec
        try:
            words = shlex.split(self.command)
        except Exception:              # noqa: BLE001 — Exec illisible : signalé ailleurs (error)
            return ""
        words = [w for w in words if "=" not in w.split("/")[0]]       # VAR=valeur devant la commande
        if words and words[0] == "env":
            words = [w for w in words[1:] if not w.startswith("-")]
        if not words or any(c in words[0] for c in "$`~*?"):
            return ""
        prog = words[0]
        if "/" in prog:
            return "" if os.access(prog, os.X_OK) else prog
        return "" if GLib.find_program_in_path(prog) else prog

    def only_for(self) -> list[str]:
        return self._list("OnlyShowIn")

    def data(self) -> bytes:
        return self.kf.to_data()[0].encode("utf-8")

    def comparable(self) -> dict:
        """Clés et valeurs, sans l'état activé / coupé : une copie personnelle qui ne diffère que par lui est
        retirée quand on réactive le programme du système."""
        out = {}
        for group in self.kf.get_groups()[0]:
            for key in self.kf.get_keys(group)[0]:
                if group == GROUP and key in ENABLE_KEYS:
                    continue
                try:
                    out[(group, key)] = self.kf.get_value(group, key)
                except GLib.Error:
                    pass
        return out

    # --- écriture (en mémoire ; `save` écrit le fichier) ---

    def _set_locale(self, key: str, value: str):
        own = self._locale_key(key)
        if own:
            self.kf.set_string(GROUP, own, value)
            return
        try:
            loc = self.kf.get_locale_for_key(GROUP, key, None)
        except (GLib.Error, TypeError):
            loc = None
        if loc:
            self.kf.set_locale_string(GROUP, key, loc, value)
        else:
            self.kf.set_string(GROUP, key, value)

    def set_enabled(self, on: bool, explicit: bool = False):
        """`explicit` : activé ÉCRIT (Hidden=false…) — copie personnelle d'un programme coupé pour tous ; sans
        les clés, la copie le serait aussi à la relecture si on la comparait au système."""
        if on and explicit:
            self.kf.set_boolean(GROUP, "Hidden", False)
            self.kf.set_boolean(GROUP, "X-GNOME-Autostart-enabled", True)
        elif on:
            for key in ENABLE_KEYS:
                try:
                    self.kf.remove_key(GROUP, key)
                except GLib.Error:
                    pass
        else:
            self.kf.set_boolean(GROUP, "Hidden", True)
            self.kf.set_boolean(GROUP, "X-GNOME-Autostart-enabled", False)

    def set_name(self, value: str):
        self._set_locale("Name", value.strip())

    def set_comment(self, value: str):
        value = value.strip()
        if not value and not self.comment:
            return
        self._set_locale("Comment", value)

    def set_terminal(self, on: bool):
        if on:
            self.kf.set_boolean(GROUP, "Terminal", True)
        else:
            try:
                self.kf.remove_key(GROUP, "Terminal")
            except GLib.Error:
                pass

    def set_icon(self, icon: str):
        if icon:
            self.kf.set_string(GROUP, "Icon", icon)

    def set_command(self, command: str, delay: int, keep_open: bool = False):
        if self.split() == (delay, command, keep_open):
            return                              # rien de changé : la clé Exec reste telle quelle (%U compris)
        self.kf.set_string(GROUP, "Exec", build_exec(command, delay, keep_open))
        for key in ("X-GNOME-Autostart-Delay", "TryExec"):
            try:
                self.kf.remove_key(GROUP, key)
            except GLib.Error:
                pass

    def save(self, path: Optional[str] = None):
        self.kf.set_string(GROUP, "Type", "Application")
        write_safe(path or self.path, self.data())


# ------------------------------------------------------------------ programmes (fichier perso + du système)

@dataclass
class Item:
    file_id: str
    user: Optional[Entry] = None
    system: Optional[Entry] = None

    @property
    def entry(self) -> Entry:
        return self.user or self.system

    @property
    def kind(self) -> str:
        """user (à vous seul), system (du système, intact), override (du système, copie personnelle)."""
        if self.system is None:
            return "user"
        return "override" if self.user is not None else "system"

    @property
    def enabled(self) -> bool:
        return self.entry.enabled

    def not_here(self, desktops: Optional[list[str]] = None) -> Optional[tuple[str, str]]:
        """Entrée qui ne démarre pas dans CETTE session, même activée (vue chez un utilisateur : restes de XFCE) :
        ("desktop", « XFCE ») pour un autre bureau, ("missing", programme) pour un programme absent ; None sinon.
        Vaut aussi pour vos copies personnelles, que les réglages d'un autre bureau ont pu écrire."""
        e = self.entry
        if e is None or e.error:
            return None
        if not e.for_this_desktop(desktops):
            return "desktop", ", ".join(e.only_for())
        prog = e.missing_program()
        return ("missing", prog) if prog else None

    def internal(self, desktops: Optional[list[str]] = None) -> bool:
        """Entrée interne du système (services du bureau, masqués comme dans « Applications au démarrage » de
        GNOME), ou qui ne se lance pas ici (autre bureau, programme absent)."""
        e = self.system
        if e is None or self.user is not None:
            return False
        return bool(e.error) or e.no_display or not e.for_this_desktop(desktops) or e.program_missing()

    def systemd_unit(self, desktops: Optional[list[str]] = None) -> Optional[str]:
        """Programme lancé par systemd et pas par cette entrée (sous GNOME) : nom du service (« » s'il est
        introuvable), sinon None. Service = même nom que l'entrée, sinon que le programme lancé."""
        e = self.entry
        desktops = current_desktops() if desktops is None else desktops
        if not e.hidden_under_systemd or "GNOME" not in desktops:
            return None
        from .services import unit_exists
        names = [os.path.splitext(self.file_id)[0] + ".service"]
        try:
            argv = exec_argv(e.exec)
            if argv:
                names.append(os.path.basename(argv[0]) + ".service")
        except EntryError:
            pass
        return next((n for n in names if unit_exists(n)), "")

    def user_path(self) -> str:
        return self.user.path if self.user is not None else os.path.join(user_dir(), self.file_id)


def scan() -> list[Item]:
    items: dict[str, Item] = {}
    for d in reversed(system_dirs()):            # le premier dossier gagne : lu en dernier
        for path in _desktop_files(d):
            fid = os.path.basename(path)
            items[fid] = Item(fid, system=Entry(path, "system"))
    for path in _desktop_files(user_dir()):
        fid = os.path.basename(path)
        it = items.setdefault(fid, Item(fid))
        it.user = Entry(path, "user")
    return sorted(items.values(), key=lambda it: (it.entry.name.casefold(), it.file_id))


def _desktop_files(folder: str) -> list[str]:
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    out = []
    for n in names:
        if not n.endswith(SUFFIX) or n.startswith("."):
            continue
        p = os.path.join(folder, n)
        if os.path.isfile(p):                    # suit les liens ; un dossier « x.desktop » ignoré
            out.append(p)
    return out


# ------------------------------------------------------------------ opérations (rendent un Snapshot)

def set_enabled(item: Item, on: bool) -> Snapshot:
    path = item.user_path()
    snap = Snapshot().keep(path)
    if item.kind == "system":
        if on == item.system.enabled:
            return snap
        # différent de l'état prévu pour tous (coupé pour tous et activé pour vous — vu chez un utilisateur :
        # l'interrupteur de la liste ne faisait rien —, ou l'inverse) : copie personnelle
        e = item.system.copy_to(path)
        e.set_enabled(on, explicit=on)
        e.save()
        return snap
    e = item.user
    e.set_enabled(on, explicit=on and item.kind == "override" and not item.system.enabled)
    if item.kind == "override" and e.comparable() == item.system.comparable() and on == item.system.enabled:
        os.remove(path)                                 # copie redevenue identique : le système reprend
        return snap
    e.save()
    return snap


@dataclass
class Fields:
    name: str
    comment: str
    command: str
    terminal: bool = False
    delay: int = 0
    enabled: bool = True
    icon: str = ""
    keep_open: bool = False         # terminal gardé ouvert à la fin (seulement avec `terminal`)


def check(fields: Fields) -> str:
    """Erreur bloquante (« name », « command »), sinon ""."""
    if not fields.name.strip():
        return "name"
    try:
        command_argv(fields.command)
    except EntryError:
        return "command"
    return ""


def _apply(e: Entry, f: Fields):
    e.set_name(f.name)
    e.set_comment(f.comment)
    e.set_command(f.command.strip(), f.delay, f.keep_open and f.terminal)
    e.set_terminal(f.terminal)
    e.set_icon(f.icon)
    e.set_enabled(f.enabled)


def save_item(item: Item, f: Fields) -> Snapshot:
    """Modifier un programme : le fichier personnel, ou une copie personnelle de celui du système. Une copie
    redevenue identique au système est retirée."""
    if check(f):
        raise EntryError(check(f))
    path = item.user_path()
    snap = Snapshot().keep(path)
    e = item.user if item.user is not None else item.system.copy_to(path)
    _apply(e, f)
    if item.system is not None and f.enabled and not item.system.enabled:
        e.set_enabled(True, explicit=True)
    if item.system is not None and e.comparable() == item.system.comparable() and e.enabled == item.system.enabled:
        if item.user is not None:
            os.remove(path)
        return snap
    e.save(path)
    return snap


def free_path(name: str) -> str:
    """Nom de fichier libre pour un nouveau programme : ni chez vous, ni dans le système (sinon il en
    deviendrait la copie personnelle)."""
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.").lower() or "programme"
    slug = slug[:64]
    taken = lambda fid: os.path.lexists(os.path.join(user_dir(), fid)) or any(   # noqa: E731
        os.path.lexists(os.path.join(d, fid)) for d in system_dirs())
    fid, n = slug + SUFFIX, 2
    while taken(fid):
        fid, n = f"{slug}-{n}{SUFFIX}", n + 1
    return os.path.join(user_dir(), fid)


def create(f: Fields, file_id: str = "") -> tuple[str, Snapshot]:
    """Nouveau programme. `file_id` : celui de l'application choisie (« org.gnome.Calendar.desktop »)."""
    if check(f):
        raise EntryError(check(f))
    os.makedirs(user_dir(), exist_ok=True)
    path = os.path.join(user_dir(), file_id) if file_id else free_path(f.name)
    if file_id and any(os.path.lexists(os.path.join(d, file_id)) for d in system_dirs()):
        path = free_path(os.path.splitext(file_id)[0])      # sinon il deviendrait la copie de celui du système
    for _ in range(100):                        # réservé en exclusif : jamais par-dessus un fichier apparu
        try:
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
            break
        except FileExistsError:
            path = free_path(os.path.splitext(file_id)[0] if file_id else f.name)
    else:
        raise EntryError("exists")
    snap = Snapshot(files={path: None})
    try:
        e = Entry.blank(path)
        _apply(e, f)
        e.save(path)
    except BaseException:                       # disque plein : pas de fichier vide laissé dans la liste
        os.remove(path)
        raise
    return path, snap


def from_app(app_path: str) -> tuple[Fields, str]:
    """Champs d'un nouveau programme d'après une application installée (son .desktop)."""
    app = Entry(app_path, "app")
    _d, command = split_delay(app.exec)
    return Fields(name=app.name, comment=app.comment, command=command, terminal=app.terminal,
                  icon=app.icon), os.path.basename(app_path)


def remove(item: Item, permanently: bool = False) -> Snapshot:
    """Programme à vous : à la corbeille (définitivement : réglage `delete_permanently` ; « Annuler » marche
    toujours, l'instantané garde les octets). Copie d'un programme du système : retirée (le système reprend)."""
    path = item.user_path()
    snap = Snapshot().keep(path)
    if item.user is None:
        return snap
    delay_script = ""
    try:
        argv = exec_argv(item.user.exec)
        if len(argv) == 1 and argv[0].endswith(".ignition_delay.sh") \
                and os.path.dirname(argv[0]) == os.path.dirname(path):
            delay_script = argv[0]
            snap.keep(delay_script)
    except EntryError:
        pass
    if item.kind == "override" or permanently:
        os.remove(path)
    else:
        trash_or_delete(path)
    if delay_script and os.path.exists(delay_script):
        os.remove(delay_script) if permanently else trash_or_delete(delay_script)
    return snap


def launch_argv(item_or_fields) -> list[str]:
    """Arguments pour « Lancer maintenant » (délai ignoré)."""
    if isinstance(item_or_fields, Fields):
        return command_argv(item_or_fields.command)
    return command_argv(item_or_fields.entry.command)


def terminal_argv(argv: list[str]) -> list[str]:
    for term in ("gnome-terminal", "kgx", "ptyxis", "xfce4-terminal", "konsole", "xterm"):
        if shutil.which(term):
            sep = "--" if term in ("gnome-terminal", "kgx", "ptyxis") else "-x" if term == "xfce4-terminal" else "-e"
            return [term, sep] + argv
    return argv

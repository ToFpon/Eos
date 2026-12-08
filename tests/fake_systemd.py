"""Faux `systemctl --user` / `journalctl --user` (tests, captures) : remplace `services.run`. Mêmes sorties que
systemd 255 avec --plain --no-legend (colonnes séparées par des espaces, description en dernier)."""

import os
import subprocess
import threading


def _personal_mask(name: str, on: bool):
    """Comme systemd : `--user mask` = lien vers /dev/null dans ~/.config/systemd/user."""
    from eos.backend import services
    path = os.path.join(services.personal_dir(), name)
    if on:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not os.path.lexists(path):
            os.symlink("/dev/null", path)
    elif os.path.lexists(path) and os.path.realpath(path) == "/dev/null":
        os.remove(path)


class FakeSystemd:
    def __init__(self):
        self.lock = threading.Lock()
        self.calls = []
        # nom : état du fichier, actif, sous-état, description, commande, [Install] présent
        self.units = {
            "syncthing.service": ["enabled", "active", "running", "Syncthing - Open Source Continuous File Sync",
                                  "/usr/bin/syncthing serve --no-browser", True],
            "rclone-drive.service": ["disabled", "inactive", "dead", "Montage du Drive par rclone",
                                     "/usr/bin/rclone mount drive: /home/tof/Drive", True],
            "sauvegarde.service": ["enabled", "failed", "failed", "Sauvegarde du soir",
                                   "/home/tof/scripts/sauvegarde.sh", True],
            "aide-jeu.service": ["static", "inactive", "dead", "Aide du jeu", "/usr/bin/aide-jeu", False],
            "pipewire.service": ["enabled", "active", "running", "PipeWire Multimedia Service", "/usr/bin/pipewire",
                                 True],
            "wireplumber.service": ["enabled", "active", "running", "Multimedia Service Session Manager",
                                    "/usr/bin/wireplumber", True],
            "gvfs-daemon.service": ["static", "active", "running", "Virtual filesystem service",
                                    "/usr/libexec/gvfsd", False],
            "modele@.service": ["disabled", "", "", "Modèle", "/usr/bin/x %i", True],
            "eos-demo-indexer.service": ["static", "active", "running", "Indexation des fichiers", "/usr/bin/indexeur",
                                         False],
            "tracker-miner-fs-3.service": ["masked", "inactive", "dead", "", "/usr/libexec/tracker-miner-fs-3",
                                           True],
            "cache.service": ["static", "inactive", "dead", "Nettoyage du cache", "/usr/bin/cache-clean", False],
        }
        self.journal = {"sauvegarde.service": "2026-11-28T08:00:01+0100 tof sauvegarde.sh[1234]: disque absent\n"
                                              "2026-11-28T08:00:01+0100 tof systemd[900]: sauvegarde.service: "
                                              "Failed with result 'exit-code'."}

    def run(self, args):
        with self.lock:
            self.calls.append(list(args))
            out, err, code = self._answer(args)
        return subprocess.CompletedProcess(args, code, out, err)

    def _answer(self, args):
        if args[0] == "journalctl":
            name = args[args.index("-u") + 1]
            return self.journal.get(name, ""), "", 0
        cmd = args[2]
        if cmd == "list-unit-files":
            return "".join(f"{n} {u[0]} enabled\n" for n, u in self.units.items()), "", 0
        if cmd == "list-units":
            return "".join(f"{n} {'masked' if u[0] == 'masked' else 'loaded'} {u[1]} {u[2]} {u[3]}\n"
                           for n, u in self.units.items() if u[1]), "", 0
        name = args[-1]
        u = self.units.get(name)
        if u is None:
            return "", f"Unit {name} not found.", 5
        if cmd == "show":
            return (f"FragmentPath=/home/tof/.config/systemd/user/{name}\n"
                    f"StateChangeTimestamp=Sat 2026-11-28 08:00:01 CET\n"
                    f"ExecStart={{ path={u[4].split()[0]} ; argv[]={u[4]} ; ignore_errors=no ; start_time=[n/a] }}\n"), "", 0
        if cmd in ("enable", "disable"):
            if not u[5]:
                return "", ("The unit files have no installation config (WantedBy=, RequiredBy=, UpheldBy=,\n"
                            "Also=, or Alias= settings in the [Install] section, and DefaultInstance= for template\n"
                            "units). This means they are not meant to be enabled or disabled using systemctl."), 1
            u[0] = "enabled" if cmd == "enable" else "disabled"
            return "", "", 0
        if cmd == "mask":
            self.before_mask = getattr(self, "before_mask", {})
            self.before_mask[name] = u[0]
            u[0], u[1], u[2] = "masked", "inactive", "dead"
            _personal_mask(name, True)
            return "", "", 0
        if cmd == "unmask":
            if u[0] != "masked":
                return "", "", 0
            u[0] = getattr(self, "before_mask", {}).get(name) or ("disabled" if u[5] else "static")
            _personal_mask(name, False)
            return "", "", 0
        if cmd in ("start", "restart"):
            if u[0] == "masked":
                return "", f"Failed to start {name}: Unit {name} is masked.", 1
            u[1], u[2] = "active", "running"
            return "", "", 0
        if cmd == "stop":
            u[1], u[2] = "inactive", "dead"
            return "", "", 0
        return "", f"unknown {cmd}", 1

"""Services de session (systemd utilisateur) : lecture, verrou des essentiels, commandes, contre un faux systemd."""

import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from eos.backend import services as sv  # noqa: E402
from fake_systemd import FakeSystemd  # noqa: E402


class ServicesTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeSystemd()
        self.orig = sv.run
        sv.run = self.fake.run

    def tearDown(self):
        sv.run = self.orig

    def by_name(self):
        return {s.name: s for s in sv.scan()}

    def test_scan(self):
        units = self.by_name()
        self.assertNotIn("modele@.service", units)                  # modèle : rien à activer tel quel
        self.assertNotIn("cache.service", units)                    # statique et arrêté : sans intérêt
        self.assertNotIn("aide-jeu.service", units)
        self.assertIn("gvfs-daemon.service", units)                 # statique mais en marche : montré
        s = units["syncthing.service"]
        self.assertTrue(s.enabled and s.running and s.togglable and not s.locked)
        self.assertEqual(s.title, "Syncthing - Open Source Continuous File Sync")
        self.assertTrue(units["sauvegarde.service"].failed)
        self.assertTrue(units["pipewire.service"].locked and units["gvfs-daemon.service"].locked)

    def test_enable_start_stop(self):
        s = self.by_name()["rclone-drive.service"]
        sv.set_enabled(s, True)
        sv.start(s)
        s = self.by_name()["rclone-drive.service"]
        self.assertTrue(s.enabled and s.running)
        sv.stop(s)
        sv.set_enabled(s, False)
        s = self.by_name()["rclone-drive.service"]
        self.assertFalse(s.enabled or s.running)
        self.assertIn(["systemctl", "--user", "enable", "rclone-drive.service"], self.fake.calls)

    def test_locked_never_touched(self):
        pw = self.by_name()["pipewire.service"]
        for fn in (lambda: sv.set_enabled(pw, False), lambda: sv.stop(pw), lambda: sv.restart(pw)):
            with self.assertRaises(sv.ServiceError):
                fn()
        self.assertFalse([c for c in self.fake.calls if "pipewire.service" in c])

    def test_error_reported(self):
        self.fake.units["rclone-drive.service"][5] = False
        with self.assertRaises(sv.ServiceError) as cm:
            sv.set_enabled(self.by_name()["rclone-drive.service"], True)
        self.assertIn("installation config", str(cm.exception))

    def test_details_and_journal(self):
        d = sv.details("syncthing.service")
        self.assertEqual(d.command, "/usr/bin/syncthing serve --no-browser")
        self.assertTrue(d.path.endswith("syncthing.service"))
        self.assertIn("disque absent", sv.journal("sauvegarde.service"))

    def test_no_user_manager(self):
        """Sans gestionnaire systemd utilisateur : list-units échoue, la liste reste (état inconnu)."""
        def run(args):
            if "list-units" in args:
                return subprocess.CompletedProcess(args, 1, "", "Failed to connect to bus")
            return self.fake.run(args)
        sv.run = run
        units = self.by_name()
        self.assertIn("rclone-drive.service", units)
        self.assertEqual(units["rclone-drive.service"].active, "")

    def test_systemctl_missing(self):
        def run(args):
            raise FileNotFoundError(args[0])
        sv.run = run
        self.assertEqual(sv.scan(), [])
        self.assertIsNone(sv.journal("x.service"))


if __name__ == "__main__":
    unittest.main()

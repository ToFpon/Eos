"""Moteur des programmes au démarrage (sans GTK) : vrais fichiers dans des dossiers XDG jetables."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gi  # noqa: E402

gi.require_version("GLib", "2.0")
from gi.repository import GLib  # noqa: E402

from eos.backend import entries as en  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.home = os.path.join(self.d, "config")
        self.sys1 = os.path.join(self.d, "xdg1")
        self.sys2 = os.path.join(self.d, "xdg2")
        self.env = {k: os.environ.get(k) for k in ("XDG_CONFIG_HOME", "XDG_CONFIG_DIRS", "XDG_CURRENT_DESKTOP")}
        os.environ["XDG_CONFIG_HOME"] = self.home
        os.environ["XDG_CONFIG_DIRS"] = f"{self.sys1}:{self.sys2}"
        os.environ["XDG_CURRENT_DESKTOP"] = "zorin:GNOME"
        self.user = os.path.join(self.home, "autostart")

    def tearDown(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.d, ignore_errors=True)

    def sysfile(self, name, body, which=1):
        path = os.path.join(self.sys1 if which == 1 else self.sys2, "autostart", name)
        write(path, "[Desktop Entry]\nType=Application\n" + body)
        return path

    def userfile(self, name, body):
        path = os.path.join(self.user, name)
        write(path, "[Desktop Entry]\nType=Application\n" + body)
        return path

    def item(self, fid):
        return next(it for it in en.scan() if it.file_id == fid)


class ExecTest(Base):
    def test_quote_round_trip(self):
        for argv in (["prog"], ["my prog", "a b", 'q"uote', "do$llar", "back\\slash", "50%"],
                     ["sh", "-c", "echo 'hi' && ls"]):
            self.assertEqual(en.exec_argv(en.join_exec(argv)), argv, argv)

    def test_field_codes_removed(self):
        self.assertEqual(en.exec_argv("firefox %u"), ["firefox"])
        self.assertEqual(en.exec_argv("app --x=%f 100%%"), ["app", "--x=", "100%"])

    def test_delay_wrapper(self):
        exe = en.build_exec("my-app --flag 'two words'", 12)
        self.assertEqual(en.split_delay(exe), (12, "my-app --flag 'two words'"))
        self.assertEqual(en.split_delay(en.build_exec("date +%H", 3)), (3, "date +%H"))
        self.assertEqual(en.exec_argv(en.build_exec("date +%H", 0)), ["date", "+%H"])

    def test_keep_terminal_open(self):
        for delay in (0, 7):
            exe = en.build_exec("uname -r", delay, keep_open=True)
            self.assertEqual(en.split_exec(exe), (delay, "uname -r", True))
            argv = en.exec_argv(exe)
            self.assertEqual(argv[:2], ["sh", "-c"])
            self.assertIn("read -r _", argv[2])
        self.assertEqual(en.split_exec(en.build_exec("x", 3)), (3, "x", False))

    def test_gnome_delay_and_ignition_script(self):
        self.assertEqual(en.split_delay("prog -x", 7), (7, "prog -x"))
        script = os.path.join(self.d, "x.ignition_delay.sh")
        write(script, "#!/usr/bin/env sh\nsleep 30 && conky -c ~/.conky\n")
        self.assertEqual(en.split_delay(script), (30, "sh -c 'conky -c ~/.conky'"))

    def test_bad_command(self):
        for bad in ("", "   ", "prog 'unclosed"):
            with self.assertRaises(en.EntryError):
                en.command_argv(bad)


class ScanTest(Base):
    def test_user_system_override_and_priority(self):
        self.sysfile("a.desktop", "Name=A\nExec=a\n")
        self.sysfile("b.desktop", "Name=B first\nExec=b\n", 1)
        self.sysfile("b.desktop", "Name=B second\nExec=b2\n", 2)
        self.userfile("a.desktop", "Name=A mine\nExec=a --mine\n")
        self.userfile("mine.desktop", "Name=Mine\nExec=mine\n")
        items = {it.file_id: it for it in en.scan()}
        self.assertEqual(items["a.desktop"].kind, "override")
        self.assertEqual(items["a.desktop"].entry.name, "A mine")
        self.assertEqual(items["b.desktop"].kind, "system")
        self.assertEqual(items["b.desktop"].entry.name, "B first")     # le premier dossier de XDG_CONFIG_DIRS
        self.assertEqual(items["mine.desktop"].kind, "user")

    def test_internal_entries(self):
        self.sysfile("gsd.desktop", "Name=Daemon\nExec=gsd\nNoDisplay=true\n")
        self.sysfile("kde.desktop", "Name=KDE\nExec=k\nOnlyShowIn=KDE;\n")
        self.sysfile("notgnome.desktop", "Name=N\nExec=n\nNotShowIn=GNOME;\n")
        self.sysfile("gone.desktop", "Name=G\nExec=g\nTryExec=/nonexistent/prog\n")
        self.sysfile("ok.desktop", "Name=OK\nExec=sh -c true\nOnlyShowIn=GNOME;Unity;\n")
        self.sysfile("uninstalled.desktop", "Name=U\nExec=/usr/bin/eos-test-absent --x\n")   # apt remove : reste
        self.sysfile("env.desktop", "Name=E\nExec=env LANG=C sh -c true\n")
        items = {it.file_id: it for it in en.scan()}
        self.assertEqual({k for k, it in items.items() if it.internal()},
                         {"gsd.desktop", "kde.desktop", "notgnome.desktop", "gone.desktop", "uninstalled.desktop"})

    def test_not_here(self):
        """Retour d'un utilisateur : restes de XFCE (OnlyShowIn=XFCE) montrés comme actifs sous GNOME, y compris
        des copies personnelles écrites par les réglages de XFCE."""
        self.sysfile("xfce4-notifyd.desktop", "Name=Notif\nExec=sh -c true\nOnlyShowIn=XFCE;\n")
        self.userfile("xfsettingsd.desktop", "Name=Xfsettingsd\nExec=sh -c true\nOnlyShowIn=XFCE;\n")
        self.userfile("gone.desktop", "Name=Gone\nExec=eos-test-absent-prog --flag\n")
        self.userfile("shell.desktop", "Name=Shell\nExec=sh -c \"$HOME/x.sh\"\n")
        self.userfile("fine.desktop", "Name=Fine\nExec=sh -c true\nOnlyShowIn=GNOME;\n")
        items = {it.file_id: it for it in en.scan()}
        self.assertEqual(items["xfce4-notifyd.desktop"].not_here(["zorin", "GNOME"]), ("desktop", "XFCE"))
        self.assertEqual(items["xfsettingsd.desktop"].not_here(["GNOME"]), ("desktop", "XFCE"))
        self.assertFalse(items["xfsettingsd.desktop"].internal(["GNOME"]))      # la vôtre : toujours montrée
        self.assertEqual(items["gone.desktop"].not_here(["GNOME"]), ("missing", "eos-test-absent-prog"))
        self.assertIsNone(items["shell.desktop"].not_here(["GNOME"]))
        self.assertIsNone(items["fine.desktop"].not_here(["GNOME"]))

    def test_junk_ignored(self):
        os.makedirs(os.path.join(self.user, "dir.desktop"))
        write(os.path.join(self.user, "notes.txt"), "x")
        write(os.path.join(self.user, ".hidden.desktop"), "[Desktop Entry]\nName=H\n")
        broken = self.userfile("broken.desktop", "Name=B\n")
        write(broken, "pas un fichier desktop \x00")
        self.assertEqual([it.file_id for it in en.scan()], ["broken.desktop"])

    def test_hidden_under_systemd(self):
        self.sysfile("tracker-miner-fs-3.desktop", "Name=Tracker\nExec=/usr/libexec/tracker-miner-fs-3\n"
                     "X-GNOME-HiddenUnderSystemd=true\n")
        self.sysfile("other.desktop", "Name=O\nExec=o\n")
        units = os.path.join(self.home, "systemd", "user")
        write(os.path.join(units, "tracker-miner-fs-3.service"), "[Service]\nExecStart=x\n")
        items = {it.file_id: it for it in en.scan()}
        self.assertEqual(items["tracker-miner-fs-3.desktop"].systemd_unit(), "tracker-miner-fs-3.service")
        self.assertIsNone(items["other.desktop"].systemd_unit())
        self.assertIsNone(items["tracker-miner-fs-3.desktop"].systemd_unit(["KDE"]))   # ailleurs : l'entrée sert
        os.remove(os.path.join(units, "tracker-miner-fs-3.service"))
        from eos.backend import services as sv          # Tracker peut être installé sur la machine de test
        real, sv.unit_dirs = sv.unit_dirs, lambda: [units]
        self.addCleanup(setattr, sv, "unit_dirs", real)
        self.assertEqual(items["tracker-miner-fs-3.desktop"].systemd_unit(), "")       # service introuvable

    def test_disabled_keys(self):
        self.userfile("h.desktop", "Name=H\nExec=h\nHidden=true\n")
        self.userfile("g.desktop", "Name=G\nExec=g\nX-GNOME-Autostart-enabled=false\n")
        self.userfile("on.desktop", "Name=On\nExec=on\n")
        st = {it.file_id: it.enabled for it in en.scan()}
        self.assertEqual(st, {"h.desktop": False, "g.desktop": False, "on.desktop": True})


class OperationsTest(Base):
    def test_disable_system_makes_copy_and_reenable_removes_it(self):
        src = self.sysfile("tracker.desktop", "Name=Tracker\nName[fr]=Traqueur\nExec=tracker\nX-Extra=1\n")
        before = read(src)
        en.set_enabled(self.item("tracker.desktop"), False)
        mine = os.path.join(self.user, "tracker.desktop")
        self.assertTrue(os.path.exists(mine))
        it = self.item("tracker.desktop")
        self.assertEqual(it.kind, "override")
        self.assertFalse(it.enabled)
        self.assertIn("X-Extra=1", read(mine))                      # copie complète
        self.assertIn("Name[fr]=Traqueur", read(mine))
        en.set_enabled(it, True)
        self.assertFalse(os.path.exists(mine))                      # identique au système : retirée
        self.assertEqual(read(src), before)                         # le fichier du système n'est jamais touché

    def test_disabled_for_all_enabled_for_me(self):
        """Vu chez un utilisateur : update-notifier coupé pour tous (Hidden=true dans /etc/xdg/autostart) ;
        l'interrupteur de la liste ne l'activait pas pour lui (rien n'était écrit)."""
        src = self.sysfile("update-notifier.desktop", "Name=Update\nExec=update-notifier\nHidden=true\n")
        before = read(src)
        it = self.item("update-notifier.desktop")
        self.assertFalse(it.enabled)
        en.set_enabled(it, True)
        it = self.item("update-notifier.desktop")
        self.assertEqual((it.kind, it.enabled, it.system.enabled), ("override", True, False))
        en.set_enabled(it, False)                                 # comme pour tous : copie retirée
        self.assertEqual(self.item("update-notifier.desktop").kind, "system")
        en.set_enabled(self.item("update-notifier.desktop"), True)
        en.save_item(self.item("update-notifier.desktop"),       # page du programme : reste activé
                     en.Fields(name="Update 2", comment="", command="update-notifier", enabled=True))
        it = self.item("update-notifier.desktop")
        self.assertEqual((it.kind, it.enabled), ("override", True))
        en.save_item(it, en.Fields(name="Update", comment="", command="update-notifier", enabled=False))
        self.assertEqual(self.item("update-notifier.desktop").kind, "system")
        self.assertEqual(read(src), before)

    def test_reenable_edited_copy_keeps_it(self):
        self.sysfile("s.desktop", "Name=S\nExec=s\n")
        it = self.item("s.desktop")
        en.save_item(it, en.Fields(name="S", comment="", command="s --other", enabled=False))
        en.set_enabled(self.item("s.desktop"), True)
        it = self.item("s.desktop")
        self.assertEqual(it.kind, "override")
        self.assertTrue(it.enabled)
        self.assertEqual(it.entry.command, "s --other")

    def test_edit_back_to_system_removes_copy(self):
        self.sysfile("s.desktop", "Name=S\nExec=s\n")
        en.save_item(self.item("s.desktop"), en.Fields(name="S2", comment="", command="s"))
        self.assertEqual(self.item("s.desktop").kind, "override")
        en.save_item(self.item("s.desktop"), en.Fields(name="S", comment="", command="s"))
        self.assertEqual(self.item("s.desktop").kind, "system")

    def test_save_keeps_unknown_keys_and_exec_untouched(self):
        p = self.userfile("u.desktop", "# commentaire\nName=U\nExec=prog %U\nX-Mine=keep\nIcon=x\n")
        it = self.item("u.desktop")
        self.assertEqual(it.entry.command, "prog")
        en.save_item(it, en.Fields(name="U2", comment="Hello", command="prog", icon="x"))
        text = read(p)
        self.assertIn("Exec=prog %U", text)                         # commande inchangée : Exec gardée
        self.assertIn("X-Mine=keep", text)
        self.assertIn("# commentaire", text)
        self.assertIn("Name=U2", text)

    def test_localized_name_written_in_its_key(self):
        p = self.userfile("l.desktop", "Name=Calendar\nName[fr]=Agenda\nExec=cal\n")
        e = en.Entry(p, "user")
        locale = e.kf.get_locale_for_key(en.GROUP, "Name", None)
        e.set_name("Mon agenda")
        e.save()
        text = read(p)
        if locale:
            self.assertIn(f"Name[{locale}]=Mon agenda", text)
            self.assertIn("Name=Calendar", text)
        else:
            self.assertIn("Name=Mon agenda", text)

    def test_names_follow_the_chosen_language(self):
        """Éos mis en anglais sur un système allemand : les noms restaient en allemand (retour d'un utilisateur)."""
        code = """
import sys
from eos import i18n
i18n.settings.data["language"] = sys.argv[2]
i18n.LANGUAGE = i18n.current_language()
from eos.backend import entries as en
e = en.Entry(sys.argv[1], "user")
print(e.name, "|", e.comment)
if len(sys.argv) > 3:
    e.set_name(sys.argv[3])
    e.save()
"""
        p = self.userfile("l.desktop", "Name=Calendar\nName[de]=Kalender\nComment=Dates\nComment[de]=Termine\nExec=cal\n")
        env = {**os.environ, "LC_ALL": "C.UTF-8", "LANGUAGE": "de"}
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

        def run(lang, *args, **extra):
            return subprocess.run([sys.executable, "-c", code, p, lang, *args], cwd=root, env={**env, **extra},
                                  capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(run("en"), "Calendar | Dates")
        self.assertEqual(run("de", LANGUAGE="fr"), "Kalender | Termine")
        self.assertEqual(run("fr"), "Calendar | Dates")                  # pas traduit : le nom d'origine
        run("en", "My dates")
        self.assertIn("Name=My dates", read(p))
        self.assertIn("Name[de]=Kalender", read(p))                     # l'autre langue n'est pas touchée

    def test_delay_written_and_read(self):
        path, _snap = en.create(en.Fields(name="Conky", comment="", command="conky -c '/home/me/my conf'",
                                          delay=20))
        it = self.item(os.path.basename(path))
        self.assertEqual((it.entry.delay, it.entry.command), (20, "conky -c '/home/me/my conf'"))
        en.save_item(it, en.Fields(name="Conky", comment="", command=it.entry.command, delay=0))
        it = self.item(os.path.basename(path))
        self.assertEqual(en.exec_argv(it.entry.exec), ["conky", "-c", "/home/me/my conf"])

    def test_create_free_name_never_overwrites_nor_overrides_system(self):
        self.sysfile("conky.desktop", "Name=Sys\nExec=x\n")
        self.userfile("my-app.desktop", "Name=Old\nExec=old\n")
        p1, _ = en.create(en.Fields(name="My App", comment="", command="new"))
        self.assertEqual(os.path.basename(p1), "my-app-2.desktop")
        self.assertIn("Exec=old", read(os.path.join(self.user, "my-app.desktop")))
        p2, _ = en.create(en.Fields(name="Conky", comment="", command="conky"))
        self.assertEqual(os.path.basename(p2), "conky-2.desktop")
        p3, _ = en.create(en.Fields(name="x", comment="", command="c"), file_id="conky.desktop")
        self.assertNotEqual(os.path.basename(p3), "conky.desktop")

    def test_create_refuses_invalid(self):
        with self.assertRaises(en.EntryError):
            en.create(en.Fields(name=" ", comment="", command="x"))
        with self.assertRaises(en.EntryError):
            en.create(en.Fields(name="x", comment="", command="'oops"))
        self.assertFalse(os.path.exists(self.user) and os.listdir(self.user))

    def test_from_app(self):
        app = os.path.join(self.d, "apps", "org.example.App.desktop")
        write(app, "[Desktop Entry]\nType=Application\nName=Example\nComment=Does things\n"
                   "Exec=example --new-window %U\nIcon=example\nTerminal=false\nMimeType=text/plain;\n")
        f, fid = en.from_app(app)
        self.assertEqual((f.name, f.comment, f.command, f.icon, fid),
                         ("Example", "Does things", "example --new-window", "example", "org.example.App.desktop"))
        path, _ = en.create(f, fid)
        text = read(path)
        self.assertNotIn("MimeType", text)
        self.assertIn("Exec=example --new-window", text)

    def test_undo(self):
        self.sysfile("s.desktop", "Name=S\nExec=s\n")
        p = self.userfile("u.desktop", "Name=U\nExec=u\n")
        before = read(p)
        snap = en.save_item(self.item("u.desktop"), en.Fields(name="Changed", comment="", command="v"))
        snap.restore()
        self.assertEqual(read(p), before)
        snap = en.set_enabled(self.item("s.desktop"), False)
        snap.restore()
        self.assertEqual(self.item("s.desktop").kind, "system")
        path, snap = en.create(en.Fields(name="New", comment="", command="n"))
        snap.restore()
        self.assertFalse(os.path.exists(path))
        snap = en.remove(self.item("u.desktop"))
        self.assertFalse(os.path.exists(p))
        snap.restore()
        self.assertEqual(read(p), before)

    def test_keep_open_only_with_terminal(self):
        path, _ = en.create(en.Fields(name="K", comment="", command="uname -r", terminal=True, keep_open=True))
        it = self.item(os.path.basename(path))
        self.assertTrue(it.entry.keep_open and it.entry.terminal)
        self.assertEqual(it.entry.command, "uname -r")
        en.save_item(it, en.Fields(name="K", comment="", command="uname -r", terminal=False, keep_open=True))
        self.assertFalse(self.item(os.path.basename(path)).entry.keep_open)     # sans terminal : rien à garder

    def test_remove_permanently(self):
        p = self.userfile("u.desktop", "Name=U\nExec=u\n")
        before = read(p)
        os.environ["XDG_DATA_HOME"] = os.path.join(self.d, "data")
        try:
            snap = en.remove(self.item("u.desktop"), permanently=True)
            self.assertFalse(os.path.exists(p))
            self.assertFalse(os.path.exists(os.path.join(self.d, "data", "Trash")))     # pas dans la corbeille
            snap.restore()
            self.assertEqual(read(p), before)
        finally:
            os.environ.pop("XDG_DATA_HOME", None)

    def test_remove_override_restores_system(self):
        self.sysfile("s.desktop", "Name=S\nExec=s\n")
        en.set_enabled(self.item("s.desktop"), False)
        en.remove(self.item("s.desktop"))
        it = self.item("s.desktop")
        self.assertEqual((it.kind, it.enabled), ("system", True))

    def test_symlink_kept(self):
        real = os.path.join(self.d, "dotfiles", "x.desktop")
        write(real, "[Desktop Entry]\nType=Application\nName=X\nExec=x\n")
        os.makedirs(self.user, exist_ok=True)
        os.symlink(real, os.path.join(self.user, "x.desktop"))
        en.set_enabled(self.item("x.desktop"), False)
        self.assertTrue(os.path.islink(os.path.join(self.user, "x.desktop")))
        self.assertIn("Hidden=true", read(real))

    def test_permissions_kept(self):
        p = self.userfile("p.desktop", "Name=P\nExec=p\n")
        os.chmod(p, 0o600)
        en.set_enabled(self.item("p.desktop"), False)
        self.assertEqual(os.stat(p).st_mode & 0o777, 0o600)
        self.assertEqual([f for f in os.listdir(self.user) if f.startswith(".eos-")], [])

    def test_non_utf8_value(self):
        p = os.path.join(self.user, "latin.desktop")
        os.makedirs(self.user, exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(b"[Desktop Entry]\nType=Application\nName=Caf\xe9\nExec=x\n")
        items = en.scan()                                           # ne plante pas
        self.assertEqual(len(items), 1)

    def test_program_found(self):
        self.assertTrue(en.program_found("sh -c true"))
        self.assertFalse(en.program_found("surely-not-a-program-eos"))
        self.assertFalse(en.program_found("/nonexistent/x"))

    def test_glib_keyfile_available(self):
        self.assertTrue(hasattr(GLib, "KeyFile"))



class HuntTest(Base):
    """Chasse de décembre 2026 : chaque cas échouait sur la 0.2.8."""

    def link(self, where):
        app = os.path.join(self.d, where, "app.desktop")
        write(app, "[Desktop Entry]\nType=Application\nName=App\nExec=sh %U\n")
        os.makedirs(self.user, exist_ok=True)
        path = os.path.join(self.user, "app.desktop")
        os.symlink(app, path)
        return app, path, read(app)

    def test_link_to_an_application(self):
        """« ln -s …/applications/app.desktop ~/.config/autostart/ » : couper écrivait Hidden=true dans
        l'application elle-même, qui disparaissait du menu."""
        app, path, before = self.link("share/applications")
        snap = en.set_enabled(self.item("app.desktop"), False)
        self.assertEqual(read(app), before)
        self.assertFalse(self.item("app.desktop").enabled)
        snap.restore()
        self.assertEqual(os.readlink(path), app)
        self.assertTrue(self.item("app.desktop").enabled)
        snap = en.remove(self.item("app.desktop"), permanently=True)
        self.assertTrue(os.path.exists(app))
        snap.restore()
        self.assertEqual(os.readlink(path), app)

    def test_dotfiles_link_stays(self):
        app, path, _before = self.link("dotfiles")
        en.set_enabled(self.item("app.desktop"), False)
        self.assertTrue(os.path.islink(path))
        self.assertIn("Hidden=true", read(app))

    def test_shell_wrapper_is_not_rewritten(self):
        """Enveloppe écrite à la main : « ~ » finissait entre apostrophes au premier changement de délai."""
        self.userfile("conky.desktop", 'Name=Conky\nExec=sh -c "sleep 10 && exec conky -c ~/.conkyrc"\n')
        it = self.item("conky.desktop")
        en.save_item(it, en.Fields("Conky", "", it.entry.command, delay=20))
        argv = en.exec_argv(self.item("conky.desktop").entry.exec)
        while argv[0] == "sh":                             # ce que les shells emboîtés lancent à la fin
            script = argv[2].split("exec ", 1)[1]
            if "conky -c ~/.conkyrc" == script:
                break
            argv = GLib.shell_parse_argv(script)[1]
        self.assertEqual(argv[0], "sh", argv)

    def test_latin1_file(self):
        path = self.userfile("cafe.desktop", "Exec=sh\n")
        with open(path, "ab") as fh:
            fh.write("Name=Café\n".encode("latin-1"))
        self.assertEqual(self.item("cafe.desktop").entry.name, "Café")
        en.set_enabled(self.item("cafe.desktop"), False)
        self.assertIn("Name=Café", read(path))

    def test_full_disk_leaves_no_empty_entry(self):
        real = en.write_safe

        def full(*_a):
            raise OSError(28, "No space left on device")
        en.write_safe = full
        try:
            with self.assertRaises(OSError):
                en.create(en.Fields("Essai", "", "sh"))
        finally:
            en.write_safe = real
        self.assertEqual(os.listdir(self.user), [])


if __name__ == "__main__":
    unittest.main()

"""Interface d'Éos sur une session de démonstration (tests/demo.py). Doit finir par « Aucune erreur. »

    xvfb-run -a python3.12 tests/ui_smoke.py
    LANGUAGE=en xvfb-run -a python3.12 tests/ui_smoke.py
"""

import os
import shutil
import sys
import threading
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import demo  # noqa: E402

TMP = demo.make()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from eos import features  # noqa: E402
from eos.app import EosApp  # noqa: E402
from eos.backend import entries as en  # noqa: E402
from eos.i18n import tr  # noqa: E402
from eos.settings import settings  # noqa: E402
from eos.ui import window as uiw  # noqa: E402
from eos.backend import services as sv  # noqa: E402
from fake_systemd import FakeSystemd, _personal_mask  # noqa: E402

uiw.all_apps = lambda: [a for a in Gio.AppInfo.get_all() if (a.get_id() or "").startswith("eos-demo-")]
fake_sd = FakeSystemd()
sv.run = fake_sd.run
USER = en.user_dir()
SYS = en.system_dirs()[0]
errors: list = []
app = EosApp()
steps = []


def step(fn):
    steps.append(fn)
    return fn


class Wait:
    def __init__(self, seconds=0.3, until=None):
        self.seconds, self.until = seconds, until


def check(cond, msg):
    if cond:
        print("✓", msg)
    else:
        errors.append("ÉCHEC : " + msg)
        print("✗", msg)


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def rows(group):
    return [r for r in group.rows.values() if r.get_visible()]


def titles(group):
    return sorted(r.get_title() for r in rows(group))


def toasts(win):
    return win.toast_overlay


CRITICALS = []
_err_r, _err_w = os.pipe()
_err_orig = os.dup(2)
os.dup2(_err_w, 2)


def _tee():
    with os.fdopen(_err_r, "rb", 0) as f:
        for line in iter(f.readline, b""):
            os.write(_err_orig, line)
            if (b"-CRITICAL **" in line or b"-WARNING **" in line) and b"a11y" not in line:
                CRITICALS.append(line.decode("utf-8", "replace").strip())


threading.Thread(target=_tee, daemon=True).start()

last_toast = []
_orig_toast = uiw.toast


def _spy_toast(widget, text, button="", callback=None, timeout=4):
    last_toast.append((text, button, callback))
    _orig_toast(widget, text, button, callback, timeout)


uiw.toast = _spy_toast
import eos.ui.services_ui as svui  # noqa: E402
svui.toast = _spy_toast


@step
def liste(win):
    lp = win.list_page
    check(len(rows(lp.user)) == 4, "pour vous : 4 programmes")
    check(len(rows(lp.system)) == 5, "pour tout le monde : 5 programmes visibles (internes masqués)")
    check(lp.internal_row.get_visible() and "2" in lp.internal_row.get_subtitle(), "2 programmes internes masqués")
    chat = lp.user.rows["eos-demo-chat.desktop"]
    check(not chat.switch.get_active(), "programme coupé (Hidden=true) : interrupteur éteint")
    sync = lp.user.rows["eos-demo-sync.desktop"]
    check("20" in sync.get_subtitle(), "délai affiché dans la ligne")
    groups = []
    child = lp.internal_group.get_parent()
    c = child.get_first_child() if child is not None else None
    while c is not None:
        groups.append(c)
        c = c.get_next_sibling()
    check(groups.index(lp.internal_group) < groups.index(lp.system.widget),
          "interrupteur des programmes internes au-dessus de la liste qu'il complète")
    lp.internal_row.set_active(True)
    yield Wait(0.2)
    check(len(rows(lp.system)) == 7, "programmes internes affichés sur demande")
    lp.internal_row.set_active(False)
    yield Wait(0.2)
    check(len(rows(lp.system)) == 5 and not settings["show_internal"], "programmes internes masqués de nouveau")


@step
def lance_par_systemd(win):
    lp = win.list_page
    row = lp.system.rows["eos-demo-indexer.desktop"]
    check(not row.switch.get_visible() and row.systemd.get_visible()
          and "eos-demo-indexer.service" in row.get_subtitle(),
          "lancé par systemd (X-GNOME-HiddenUnderSystemd) : pas d'interrupteur, nom du service")
    unit_file = os.path.join(os.environ["XDG_CONFIG_HOME"], "systemd", "user", "eos-demo-indexer.service")
    os.rename(unit_file, unit_file + ".bak")
    os.symlink("/dev/null", unit_file)                  # masqué (systemctl --user mask)
    row.update(win.find("eos-demo-indexer.desktop"))
    check("masqu" in row.get_subtitle() or "mask" in row.get_subtitle() or "maskiert" in row.get_subtitle(),
          f"entrée d'un service masqué : « service masqué » ({row.get_subtitle()})")
    os.remove(unit_file)
    os.rename(unit_file + ".bak", unit_file)
    row.update(win.find("eos-demo-indexer.desktop"))
    win.open_details("eos-demo-indexer.desktop")
    yield Wait(0.6)
    page = win.nav.get_visible_page()
    check(page.systemd_group.get_visible() and not page.enabled_row.get_sensitive(),
          "page : explication, interrupteur grisé")
    page.unit_button.emit("clicked")                    # fonctionnalité coupée : question
    yield Wait(0.5)
    dialogs = [w for w in Gtk.Window.list_toplevels() if isinstance(w, Adw.MessageDialog) and w.get_visible()]
    check(len(dialogs) == 1, "« Voir le service » : propose d'activer les services de session")
    for d in dialogs:
        d.response("on")
        d.close()
    yield Wait(3, until=lambda: isinstance(win.nav.get_visible_page(), uiw.ServicePage))
    page = win.nav.get_visible_page()
    check(isinstance(page, uiw.ServicePage) and page.name == "eos-demo-indexer.service",
          "activé : page du service ouverte")
    features.set_enabled("user_services", False)
    win.nav.pop_to_tag("list")
    yield Wait(0.6)


@step
def couper_programme_du_systeme(win):
    lp = win.list_page
    row = lp.system.rows["eos-demo-calendar.desktop"]
    row.switch.set_active(False)
    yield Wait(0.3)
    mine = os.path.join(USER, "eos-demo-calendar.desktop")
    check(os.path.exists(mine) and "Hidden=true" in read(mine), "programme du système coupé : copie personnelle")
    check("Hidden" not in read(os.path.join(SYS, "eos-demo-calendar.desktop")), "fichier du système intact")
    row = lp.system.rows["eos-demo-calendar.desktop"]
    sub = row.get_subtitle()
    check(not row.switch.get_active() and any(w in sub for w in ("pour vous seulement", "only", "nur für Sie")),
          f"ligne : coupé « pour vous seulement » ({sub})")
    row.switch.set_active(True)
    yield Wait(0.3)
    check(not os.path.exists(mine), "réactivé : copie identique retirée")
    check(not row.for_all.get_visible(), "actif pour tous : pas de pastille")
    # coupé POUR TOUS (vu chez un utilisateur : update-notifier, Hidden=true dans /etc/xdg/autostart) : la liste
    # l'indique, et son interrupteur l'active bien pour vous
    sysorca = os.path.join(SYS, "eos-demo-orca.desktop")
    before = read(sysorca)
    row = lp.system.rows["eos-demo-orca.desktop"]
    check(not row.switch.get_active() and row.for_all.get_visible(), "coupé pour tous : pastille « coupé pour tous »")
    row.switch.set_active(True)
    yield Wait(0.3)
    mine = os.path.join(USER, "eos-demo-orca.desktop")
    row = lp.system.rows["eos-demo-orca.desktop"]
    check(os.path.exists(mine) and row.switch.get_active() and row.for_all.get_visible()
          and read(sysorca) == before, "activé pour vous depuis la liste : copie, pastille gardée, système intact")
    win.open_details("eos-demo-orca.desktop")
    yield Wait(0.6)
    page = win.nav.get_visible_page()
    check(page.enabled_row.get_active() and page.enabled_row.get_subtitle() != "",
          f"page : votre état + celui de tous ({page.enabled_row.get_subtitle()})")
    win.nav.pop()
    yield Wait(0.4)
    lp.system.rows["eos-demo-orca.desktop"].switch.set_active(False)
    yield Wait(0.3)
    check(not os.path.exists(mine), "recoupé : comme pour tous, copie retirée")


@step
def changement_exterieur(win):
    path = os.path.join(USER, "ajout-externe.desktop")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("[Desktop Entry]\nType=Application\nName=Tom & Jerry\nExec=notes\n")
    yield Wait(3, until=lambda: "ajout-externe.desktop" in win.list_page.user.rows)
    row = win.list_page.user.rows.get("ajout-externe.desktop")
    check(row is not None, "fichier ajouté ailleurs : apparaît tout seul")
    check(row is not None and row.get_title() == "Tom & Jerry", "nom avec « & » affiché tel quel")
    os.remove(path)
    yield Wait(3, until=lambda: "ajout-externe.desktop" not in win.list_page.user.rows)
    check("ajout-externe.desktop" not in win.list_page.user.rows, "fichier retiré ailleurs : disparaît")


@step
def reste_d_un_autre_bureau(win):
    """Retour d'un utilisateur : restes de XFCE (OnlyShowIn=XFCE) montrés « actifs » sous GNOME."""
    path = os.path.join(USER, "xfsettingsd.desktop")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("[Desktop Entry]\nType=Application\nName=Xfsettingsd\nExec=sh -c true\nOnlyShowIn=XFCE;\n")
    yield Wait(3, until=lambda: "xfsettingsd.desktop" in win.list_page.user.rows)
    row = win.list_page.user.rows.get("xfsettingsd.desktop")
    check(row is not None and not row.switch.get_visible() and row.elsewhere.get_visible()
          and "XFCE" in row.elsewhere.get_label(), "autre bureau : mention « XFCE seulement », pas d'interrupteur")
    win.open_details("xfsettingsd.desktop")
    yield Wait(0.5)
    page = win.nav.get_visible_page()
    check(page.elsewhere_group.get_visible() and not page.enabled_row.get_sensitive(),
          "page : explication, interrupteur grisé")
    win.nav.pop()
    yield Wait(0.5)
    os.remove(path)
    yield Wait(3, until=lambda: "xfsettingsd.desktop" not in win.list_page.user.rows)


@step
def recherche(win):
    lp = win.list_page
    win.activate_action("win.search", None)
    check(lp.search_bar.get_search_mode(), "Ctrl+F : recherche ouverte")
    lp.search.set_text("agenda")
    yield Wait(0.4)
    check(titles(lp.system) == ["Rappels d'agenda"] and not lp.user.widget.get_visible(),
          "recherche « agenda » : un résultat")
    lp.search.set_text("telephone")
    yield Wait(0.4)
    check(titles(lp.system) == ["Connexion du téléphone"], "recherche sans accents")
    lp.search.set_text("zzzz")
    yield Wait(0.4)
    check(lp.stack.get_visible_child_name() == "none", "aucun résultat : page dédiée")
    win._on_key(None, Gdk.KEY_Escape, 0, 0)
    yield Wait(0.3)
    check(not lp.search_bar.get_search_mode() and len(rows(lp.user)) == 4
          and lp.stack.get_visible_child_name() == "list", "Échap : recherche fermée, liste entière")


@step
def modifier(win):
    win.open_details("eos-demo-sync.desktop")
    yield Wait(0.6)
    page = win.nav.get_visible_page()
    check(isinstance(page, uiw.DetailsPage), "page du programme")
    check(page.command_row.get_text() == "synchro --minimise" and page.delay_row.get_value() == 20,
          "commande et délai relus (enveloppe sh -c)")
    check(not page.save_button.get_sensitive(), "rien de changé : « Enregistrer » grisé")
    check(not page.reset_button.get_visible() and page.delete_button.get_visible(),
          "programme à vous : « Supprimer », pas « Rétablir »")
    page.name_row.set_text("Synchro des dossiers")
    page.delay_row.set_value(5)
    yield Wait(0.2)
    check(page.save_button.get_sensitive(), "changement : « Enregistrer » actif")
    before = read(os.path.join(USER, "eos-demo-sync.desktop"))
    win.activate_action("win.save", None)
    yield Wait(0.3)
    text = read(os.path.join(USER, "eos-demo-sync.desktop"))
    check("Name=Synchro des dossiers" in text and "sleep 5" in text, "Ctrl+S : nom et délai enregistrés")
    check(last_toast and last_toast[-1][1], "notification avec « Annuler »")
    last_toast[-1][2]()
    yield Wait(0.5)
    check(read(os.path.join(USER, "eos-demo-sync.desktop")) == before, "« Annuler » : fichier d'avant")
    check(win.nav.get_visible_page() is win.list_page, "« Annuler » : retour à la liste")

    # quitter la page avec des changements : enregistrés
    win.open_details("eos-demo-notes.desktop")
    yield Wait(0.6)
    page = win.nav.get_visible_page()
    page.comment_row.set_text("Mes notes chaque matin")
    win._on_key(None, Gdk.KEY_Escape, 0, 0)
    yield Wait(0.6)
    check(win.nav.get_visible_page() is win.list_page, "Échap : retour à la liste")
    check("Comment=Mes notes chaque matin" in read(os.path.join(USER, "eos-demo-notes.desktop")),
          "page quittée : changements enregistrés")

    # commande invalide : rien d'enregistré
    win.open_details("eos-demo-notes.desktop")
    yield Wait(0.6)
    page = win.nav.get_visible_page()
    page.command_row.set_text("notes 'oups")
    yield Wait(0.2)
    check(not page.save_button.get_sensitive() and page.command_row.has_css_class("error"),
          "guillemet non refermé : commande en erreur, « Enregistrer » grisé")
    win.nav.pop()
    yield Wait(0.6)
    check("Exec=notes --aujourd-hui" in read(os.path.join(USER, "eos-demo-notes.desktop")),
          "commande invalide : fichier intact")


@step
def programme_du_systeme(win):
    win.open_details("eos-demo-updates.desktop")
    yield Wait(0.6)
    page = win.nav.get_visible_page()
    page.terminal_row.set_active(True)
    page.save()
    yield Wait(0.4)
    mine = os.path.join(USER, "eos-demo-updates.desktop")
    check(os.path.exists(mine) and "Terminal=true" in read(mine), "modifier un programme du système : copie")
    check(page.reset_button.get_visible() and not page.delete_button.get_visible(), "« Rétablir l'original »")
    page.reset_button.emit("clicked")
    yield Wait(0.6)
    check(not os.path.exists(mine) and win.nav.get_visible_page() is win.list_page,
          "« Rétablir l'original » : copie retirée, retour à la liste")
    last_toast[-1][2]()
    yield Wait(0.5)
    check(os.path.exists(mine), "« Annuler » : copie remise")
    os.remove(mine)
    yield Wait(0.5)


@step
def ajouter_application(win):
    win.activate_action("win.add", None)
    yield Wait(0.6)
    add = win.nav.get_visible_page()
    check(isinstance(add, uiw.AddPage) and len(add.app_rows) == 8, "Ctrl+N : applications installées")
    add.search.set_text("meteo")
    yield Wait(0.3)
    check([r.get_title() for r in add.app_rows if r.get_visible()] == ["Météo"], "recherche d'application")
    meteo = next(r for r in add.app_rows if r.get_visible())
    meteo.emit("activated")
    yield Wait(0.6)
    page = win.nav.get_visible_page()
    check(isinstance(page, uiw.DetailsPage) and page.is_new and page.name_row.get_text() == "Météo"
          and page.command_row.get_text() == "meteo", "application choisie : champs remplis")
    check(page.save_button.get_sensitive(), "« Ajouter » actif")
    page.save()
    yield Wait(0.4)
    path = os.path.join(USER, "eos-demo-weather.desktop")
    check(os.path.exists(path) and "Icon=eos-demo-weather" in read(path), "ajoutée : fichier à son nom, icône")
    check(not page.is_new and page.delete_button.get_visible(), "après l'ajout : page du programme")
    win.nav.pop_to_tag("list")
    yield Wait(0.6)
    check("eos-demo-weather.desktop" in win.list_page.user.rows, "dans la liste")
    # déjà là : sa page s'ouvre
    win.add_app(Gio.DesktopAppInfo.new("eos-demo-weather.desktop"))
    yield Wait(0.6)
    page = win.nav.get_visible_page()
    check(isinstance(page, uiw.DetailsPage) and not page.is_new and page.file_id == "eos-demo-weather.desktop",
          "application déjà au démarrage : sa page")
    win.nav.pop_to_tag("list")
    yield Wait(0.6)


@step
def nouvelle_commande(win):
    win.new_entry()
    yield Wait(0.6)
    page = win.nav.get_visible_page()
    check(page.is_new and not page.save_button.get_sensitive(), "nouvelle commande : « Ajouter » grisé")
    page.name_row.set_text("Mon script")
    check(not page.keep_row.get_visible(), "« garder le terminal ouvert » caché sans terminal")
    page.terminal_row.set_active(True)
    yield Wait(0.2)
    check(page.keep_row.get_visible() and page.keep_row.get_active(),
          "terminal demandé : « garder le terminal ouvert » coché d'office")
    page.terminal_row.set_active(False)
    page.command_row.set_text(f"touch {os.path.join(TMP, 'lance.txt')}")
    page.enabled_row.set_active(False)
    yield Wait(0.2)
    check(page.save_button.get_sensitive(), "nom et commande : « Ajouter » actif")
    page.run_now()
    yield Wait(3, until=lambda: os.path.exists(os.path.join(TMP, "lance.txt")))
    check(os.path.exists(os.path.join(TMP, "lance.txt")), "« Lancer maintenant » lance la commande")
    page.save()
    yield Wait(0.4)
    path = os.path.join(USER, "mon-script.desktop")
    check(os.path.exists(path) and "Hidden=true" in read(path), "ajouté coupé, nom de fichier tiré du nom")
    win.nav.pop_to_tag("list")
    yield Wait(0.6)

    # nouveau programme quitté sans l'ajouter : rien
    win.new_entry()
    yield Wait(0.6)
    win.nav.get_visible_page().name_row.set_text("Abandon")
    win.nav.get_visible_page().command_row.set_text("notes")
    win.nav.pop()
    yield Wait(0.6)
    check(not os.path.exists(os.path.join(USER, "abandon.desktop")), "nouveau programme quitté : rien d'écrit")


@step
def supprimer(win):
    win.open_details("mon-script.desktop")
    yield Wait(0.6)
    page = win.nav.get_visible_page()
    path = os.path.join(USER, "mon-script.desktop")
    before = read(path)
    page.delete_button.emit("clicked")
    yield Wait(0.6)
    check(not os.path.exists(path) and win.nav.get_visible_page() is win.list_page, "supprimé (corbeille)")
    check("mon-script.desktop" not in win.list_page.user.rows, "retiré de la liste")
    last_toast[-1][2]()
    yield Wait(0.6)
    check(os.path.exists(path) and read(path) == before, "« Annuler » : remis tel quel")
    settings["delete_permanently"] = True
    trash = os.path.join(os.environ["XDG_DATA_HOME"], "Trash", "files")
    in_trash = len(os.listdir(trash)) if os.path.isdir(trash) else 0
    win.remove("mon-script.desktop")
    yield Wait(0.4)
    check(not os.path.exists(path) and (len(os.listdir(trash)) if os.path.isdir(trash) else 0) == in_trash,
          "réglage « supprimer définitivement » : pas de corbeille")
    last_toast[-1][2]()
    yield Wait(0.4)
    check(os.path.exists(path), "et « Annuler » le remet quand même")
    settings["delete_permanently"] = False


@step
def fonctionnalites(win):
    features.set_enabled("system_entries", False)
    yield Wait(0.2)
    check(not win.list_page.system.widget.get_visible(), "fonctionnalité coupée : programmes du système masqués")
    features.set_enabled("system_entries", True)
    yield Wait(0.2)
    check(win.list_page.system.widget.get_visible(), "et revenus")
    features.set_enabled("run_now", False)
    win.open_details("eos-demo-notes.desktop")
    yield Wait(0.6)
    check(not win.nav.get_visible_page().run_button.get_visible(), "« Lancer maintenant » coupé")
    features.set_enabled("run_now", True)
    yield Wait(0.2)
    check(win.nav.get_visible_page().run_button.get_visible(), "« Lancer maintenant » revenu, en direct")
    win.nav.pop()
    yield Wait(0.6)


@step
def services_de_session(win):
    lp = win.list_page
    check(not lp.services.visible(), "services de session : coupés par défaut")
    _personal_mask("tracker-miner-fs-3.service", True)     # masqué pour soi (systemctl --user mask)
    features.set_enabled("user_services", True)
    yield Wait(3, until=lambda: lp.services.loaded and lp.services.rows)
    names = sorted(lp.services.rows)
    check(names == ["eos-demo-indexer.service", "rclone-drive.service", "sauvegarde.service", "syncthing.service",
                    "tracker-miner-fs-3.service"],
          f"services à vous + essentiel MASQUÉ (toujours montré) : {names}")
    check("3" in lp.internal_row.get_subtitle(), "3 services essentiels comptés avec les programmes internes")
    tr_row = lp.services.rows["tracker-miner-fs-3.service"]
    check(tr_row.badge.has_css_class("warning") and lp.services.placed.get("tracker-miner-fs-3.service") == "masked"
          and not tr_row.switch.get_visible(), "service masqué : marqué, sans interrupteur")
    check(tr_row.badge.get_label() == tr("masqué pour vous"), "masqué pour soi seul : « masqué pour vous »")
    win.open_service("tracker-miner-fs-3.service")
    yield Wait(0.8)
    page = win.nav.get_visible_page()
    check(page.scope_group.get_visible() and page.scope_row.get_title() == tr("Masqué pour vous seulement")
          and not page.command_hint.get_visible(),
          "masqué pour soi : la page dit que les autres utilisateurs ne sont pas concernés")
    check(page.unmask_button.get_visible() and not page.mask_button.get_visible()
          and not page.start_button.get_visible() and not page.enabled_row.get_sensitive(),
          "page d'un masqué : « Démasquer » seulement")
    page.unmask_button.emit("clicked")
    yield Wait(3, until=lambda: fake_sd.units["tracker-miner-fs-3.service"][0] != "masked")
    check(fake_sd.units["tracker-miner-fs-3.service"][0] != "masked", "« Démasquer » : systemctl --user unmask")
    win.nav.pop()
    yield Wait(0.6)
    win.open_service("rclone-drive.service")
    yield Wait(0.8)
    page = win.nav.get_visible_page()
    check(page.mask_button.get_visible(), "service ordinaire : « Masquer… » proposé")
    page.mask_button.emit("clicked")
    yield Wait(0.5)
    for w in Gtk.Window.list_toplevels():
        if isinstance(w, Adw.MessageDialog) and w.get_visible():
            w.response("mask")
            w.close()
    yield Wait(3, until=lambda: fake_sd.units["rclone-drive.service"][0] == "masked")
    check(fake_sd.units["rclone-drive.service"][0] == "masked", "« Masquer… » confirmé : masqué")
    last_toast[-1][2]()
    yield Wait(3, until=lambda: fake_sd.units["rclone-drive.service"][0] != "masked")
    check(fake_sd.units["rclone-drive.service"][0] != "masked", "« Annuler » : démasqué")
    win.nav.pop()
    yield Wait(0.6)
    check(lp.services.placed.get("syncthing.service") == "enabled"
          and lp.services.placed.get("rclone-drive.service") == "disabled",
          f"services rangés par état : {lp.services.placed}")
    check(lp.services.rows["syncthing.service"].badge.has_css_class("success"), "service en marche en vert")
    check(lp.services.rows["sauvegarde.service"].badge.has_css_class("error"), "service en échec signalé")
    # activer au démarrage, puis « Annuler »
    lp.services.rows["rclone-drive.service"].switch.set_active(True)
    yield Wait(3, until=lambda: fake_sd.units["rclone-drive.service"][0] == "enabled" and last_toast
               and "rclone" in last_toast[-1][0])
    check(fake_sd.units["rclone-drive.service"][0] == "enabled", "interrupteur : systemctl --user enable")
    last_toast[-1][2]()
    yield Wait(3, until=lambda: fake_sd.units["rclone-drive.service"][0] == "disabled")
    check(fake_sd.units["rclone-drive.service"][0] == "disabled", "« Annuler » : disable")
    # page d'un service en échec : journal, démarrer
    win.open_service("sauvegarde.service")
    yield Wait(3, until=lambda: "disque absent" in win.nav.get_visible_page().log.get_buffer().get_property("text"))
    page = win.nav.get_visible_page()
    check(isinstance(page, uiw.ServicePage if hasattr(uiw, "ServicePage") else object)
          and "disque absent" in page.log.get_buffer().get_property("text"), "page du service : journal")
    check(page.command_row.get_subtitle() == "/home/tof/scripts/sauvegarde.sh", "commande lue")
    check(page.start_button.get_visible() and not page.stop_button.get_visible(), "en échec : « Démarrer »")
    page.start_button.emit("clicked")
    yield Wait(3, until=lambda: page.stop_button.get_visible())
    check(fake_sd.units["sauvegarde.service"][1] == "active" and page.stop_button.get_visible(),
          "« Démarrer » : en marche, « Arrêter » proposé")
    win.nav.pop()
    yield Wait(0.6)
    # essentiels : visibles avec les programmes internes, en lecture seule
    settings["show_internal"] = True
    yield Wait(3, until=lambda: "pipewire.service" in lp.services.rows)
    row = lp.services.rows.get("pipewire.service")
    check(row is not None and row.lock.get_visible() and not row.switch.get_visible(), "essentiel : cadenas")
    before = len(fake_sd.calls)
    win.open_service("pipewire.service")
    yield Wait(0.8)
    page = win.nav.get_visible_page()
    check(not page.enabled_row.get_sensitive() and not page.stop_button.get_visible()
          and not page.restart_button.get_visible(), "page d'un essentiel : aucune commande")
    win.service_action("pipewire.service", "stop")                  # même forcé : refusé
    yield Wait(0.8)
    check(not [c for c in fake_sd.calls[before:] if "stop" in c], "essentiel jamais arrêté")
    for w in Gtk.Window.list_toplevels():
        if isinstance(w, Adw.MessageDialog):
            w.close()
    win.nav.pop()
    yield Wait(0.6)
    settings["show_internal"] = False
    # réglages faits pour TOUS (sudo systemctl --global), sans doute avant Éos : signalés, commande à copier
    import tempfile
    gdir = tempfile.mkdtemp()
    os.environ["EOS_GLOBAL_UNIT_DIR"] = gdir
    os.symlink("/dev/null", os.path.join(gdir, "tracker-miner-fs-3.service"))
    fake_sd.units["tracker-miner-fs-3.service"][0] = "masked"
    os.makedirs(os.path.join(gdir, "default.target.wants"))
    os.symlink("/usr/lib/systemd/user/syncthing.service", os.path.join(gdir, "default.target.wants",
                                                                       "syncthing.service"))
    win.refresh_services()
    yield Wait(3, until=lambda: (u := win.find_service("tracker-miner-fs-3.service")) and u.global_masked)
    row = lp.services.rows["tracker-miner-fs-3.service"]
    check(row.badge.get_label() == tr("masqué pour tous"), "masqué pour tous : pastille propre")
    win.open_service("tracker-miner-fs-3.service")
    yield Wait(0.8)
    page = win.nav.get_visible_page()
    check(page.scope_group.get_visible() and not page.unmask_button.get_visible()
          and page.command_hint.get_subtitle() == "sudo systemctl --global unmask tracker-miner-fs-3.service",
          "masqué pour tous : explication + commande, pas de « Démasquer » qui ne ferait rien")
    win.nav.pop()
    yield Wait(0.6)
    check(not lp.services.rows["syncthing.service"].switch.get_sensitive(), "activé pour tous : interrupteur grisé")
    win.open_service("syncthing.service")
    yield Wait(0.8)
    page = win.nav.get_visible_page()
    check(page.scope_group.get_visible() and not page.enabled_row.get_sensitive()
          and "--global disable" in page.command_hint.get_subtitle(), "activé pour tous : expliqué")
    win.nav.pop()
    yield Wait(0.6)
    check(not [c for c in fake_sd.calls if "--global" in c or "sudo" in c], "jamais de --global ni de sudo lancé")
    del os.environ["EOS_GLOBAL_UNIT_DIR"]
    shutil.rmtree(gdir)
    win.refresh_services()
    yield Wait(0.8)
    lp.search_bar.set_search_mode(True)
    lp.search.set_text("sync")
    yield Wait(0.5)
    check([r.get_title() for r in lp.services.rows.values() if r.get_visible()]
          == ["Syncthing - Open Source Continuous File Sync"], "recherche dans les services")
    lp.search_bar.set_search_mode(False)
    features.set_enabled("user_services", False)
    yield Wait(0.5)
    check(not lp.services.visible(), "fonctionnalité coupée : section masquée")


@step
def fenetres(win):
    from eos.ui.preferences import PreferencesWindow
    p = PreferencesWindow(win)
    p.present()
    yield Wait(0.4)
    check(set(p.feature_rows) == {f.id for f in features.FEATURES}, "préférences : fonctionnalités")
    p.close()
    win.activate_action("win.show-help-overlay", None)
    yield Wait(0.5)
    shown_windows = [w for w in Gtk.Window.list_toplevels() if isinstance(w, Gtk.ShortcutsWindow) and w.get_visible()]
    check(bool(shown_windows), "F1 : raccourcis clavier")
    for w in shown_windows:
        w.close()
    app.activate_action("about", None)
    yield Wait(0.5)
    about = [w for w in Gtk.Window.list_toplevels() if isinstance(w, Adw.AboutWindow) and w.get_visible()]
    check(bool(about), "À propos")
    for w in about:
        w.close()
    yield Wait(0.3)


def run_all(win):
    def driver():
        for fn in steps:
            gen = fn(win)
            if gen is not None and hasattr(gen, "__next__"):
                yield from gen
            yield Wait(0.1)

    it = driver()

    def tick():
        try:
            w = next(it)
        except StopIteration:
            app.quit()
            return False
        except Exception:
            errors.append(traceback.format_exc())
            app.quit()
            return False
        end = time.time() + w.seconds

        def waiting():
            if w.until is None and time.time() < end or w.until is not None and not w.until() \
                    and time.time() < end:
                return True
            GLib.idle_add(tick)
            return False
        GLib.timeout_add(20, waiting)
        return False

    GLib.idle_add(tick)
    return False


started = []


def on_window(_a, w):
    if not started:
        started.append(w)
        GLib.timeout_add(300, run_all, w)


app.connect("window-added", on_window)
app.run([sys.argv[0]])
shutil.rmtree(TMP, ignore_errors=True)
sys.stderr.flush()
time.sleep(0.2)
for line in CRITICALS:
    errors.append("ÉCHEC : avertissement critique de GTK / GLib : " + line)
if not started:
    errors.append("ÉCHEC : la fenêtre ne s'est jamais ouverte (exception au démarrage ?)")
print("\n".join(errors) if errors else "\nAucune erreur.")
sys.exit(1 if errors else 0)

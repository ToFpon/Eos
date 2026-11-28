"""Capture de la fenêtre sur la session de démonstration (tests/demo.py), sous Xvfb :

    xvfb-run -a -s "-screen 0 1400x1000x24" python3.12 tools/screenshot.py SORTIE.png [--dark] [--size=LxH]
        [--page=list|add|details|service] [--item=FICHIER] [--internal] [--search=TEXTE] [--services]
        [--prefs=general|features] [--scroll=PIXELS]
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
import demo  # noqa: E402

if os.environ.get("LANGUAGE", "").startswith("en"):
    os.environ["EOS_DEMO_EN"] = "1"

root = demo.make()
opts = dict(a[2:].split("=", 1) if "=" in a else (a[2:], "1") for a in sys.argv[2:] if a.startswith("--"))
_size = opts.get("size", "600x720").split("x")
os.makedirs(os.path.join(os.environ["XDG_CONFIG_HOME"], "eos"))
with open(os.path.join(os.environ["XDG_CONFIG_HOME"], "eos", "settings.json"), "w") as _fh:
    _fh.write('{"window_width": %d, "window_height": %d, "show_internal": %s, "features": {"user_services": %s}}'
              % (int(_size[0]), int(_size[1]), "true" if "internal" in opts else "false",
                 "true" if "services" in opts else "false"))

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from eos.app import EosApp  # noqa: E402
from eos.ui import window as uiw  # noqa: E402

if "services" in opts:                  # faux systemd utilisateur (tests/fake_systemd.py)
    from eos.backend import services as sv
    from fake_systemd import FakeSystemd
    sv.run = FakeSystemd().run
uiw.all_apps = lambda: [a for a in Gio.AppInfo.get_all() if (a.get_id() or "").startswith("eos-demo-")]
out = sys.argv[1]
app = EosApp()


def shoot(win):
    target = getattr(app, "_shot_target", None) or win
    snap = Gtk.WidgetPaintable.new(target)
    width, height = target.get_width(), target.get_height()
    s = Gtk.Snapshot()
    snap.snapshot(s, width, height)
    tex = target.get_native().get_renderer().render_texture(s.to_node(), None)
    tex.save_to_png(out)
    print(out, width, "x", height)
    app.quit()
    return False


def ready(win):
    page = opts.get("page", "list")
    if "search" in opts and page == "list":
        win.list_page.search_bar.set_search_mode(True)
        win.list_page.search.set_text(opts["search"])
    if page == "add":
        win.show_add()
        if "search" in opts:
            GLib.timeout_add(300, lambda: (win.add_page.search.set_text(opts["search"]), False)[1])
    elif page == "service":
        def open_when_listed():
            if win.find_service(opts.get("item", "sauvegarde.service")) is None:
                return True
            win.open_service(opts.get("item", "sauvegarde.service"))
            return False
        GLib.timeout_add(100, open_when_listed)
    elif page == "details":
        win.open_details(opts.get("item", "eos-demo-sync.desktop"))
    if "scroll" in opts:
        GLib.timeout_add(700, lambda: (win.list_page.page.get_first_child().get_vadjustment().set_value(
            float(opts["scroll"])), False)[1] if hasattr(win.list_page.page.get_first_child(), "get_vadjustment")
            else False)
    if "prefs" in opts:
        from eos.ui.preferences import PreferencesWindow
        p = PreferencesWindow(win)
        p.set_default_size(int(_size[0]), int(_size[1]))
        p.set_visible_page_name(opts["prefs"])
        p.present()
        app._shot_target = p
    GLib.timeout_add(int(opts.get("delay", "1400")), shoot, win)
    return False


def start(_a, win):
    if "dark" in opts:
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    if getattr(app, "_started", False):
        return
    app._started = True
    GLib.timeout_add(400, ready, win)


app.connect("window-added", start)
app.run([sys.argv[0]])

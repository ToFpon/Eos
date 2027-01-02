"""Fenêtre d'Éos : la liste des programmes lancés à l'ouverture de session, la page d'un programme et le choix
d'une application à ajouter (Adw.NavigationView, comme Ignition). Tout passe par `backend.entries` ; les
dossiers autostart sont suivis (Gio.FileMonitor) : un changement fait ailleurs apparaît tout de suite."""

from __future__ import annotations

import os
import unicodedata
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk  # noqa: E402

from .. import APP_NAME, features  # noqa: E402
from ..backend import entries as en  # noqa: E402
from ..i18n import ntr, tr  # noqa: E402
from ..settings import settings  # noqa: E402
from .common import alert, shown, toast  # noqa: E402
from ..backend.services import unit_masked  # noqa: E402
from .services_ui import ServicePage, ServicesMixin, ServicesSection, hidden_text  # noqa: E402

FALLBACK_ICON = "application-x-executable"
REFRESH_MS = 250
all_apps = Gio.AppInfo.get_all            # remplacé par les tests (applications de démonstration)
__all__ = ["ServicePage"]


def fold(text: str) -> str:
    """Comparaison sans accents ni casse (recherche)."""
    text = unicodedata.normalize("NFKD", shown(text))
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def matches(query: str, *texts: str) -> bool:
    words = fold(query).split()
    hay = " ".join(fold(t) for t in texts if t)
    return all(w in hay for w in words)


def set_icon(image: Gtk.Image, icon: str):
    """Icône d'un programme : nom du thème, chemin d'une image (snaps), sinon l'icône d'un programme."""
    if icon and os.path.isabs(icon):
        if os.path.isfile(icon):
            image.set_from_gicon(Gio.FileIcon.new(Gio.File.new_for_path(icon)))
            return
        icon = ""
    display = Gdk.Display.get_default()
    theme = Gtk.IconTheme.get_for_display(display) if display is not None else None
    if icon and (theme is None or theme.has_icon(icon)):
        image.set_from_icon_name(icon)
    else:
        image.set_from_icon_name(FALLBACK_ICON)


def row_title(row: Adw.PreferencesRow, title: str, subtitle: str = ""):
    """Titre et sous-titre en TEXTE BRUT (un nom « Tom & Jerry » s'affichait vide : libadwaita lit du balisage)."""
    row.set_use_markup(False)
    row.set_title(shown(title))
    if isinstance(row, Adw.ActionRow):
        row.set_subtitle(shown(subtitle))


def describe(item: en.Item) -> str:
    """Sous-titre d'une ligne : description (sinon la commande), délai, état « modifié pour vous »."""
    e = item.entry
    parts = [e.comment or e.command]
    if e.delay:
        parts.append(ntr("après {n} seconde", "après {n} secondes", e.delay).format(n=e.delay))
    if item.kind == "override":
        if item.user.enabled != item.system.enabled:      # l'écart avec l'état prévu pour tous, en clair
            parts.append(tr("activé pour vous") if item.user.enabled else tr("coupé pour vous seulement"))
        else:
            parts.append(tr("modifié pour vous"))
    unit = item.systemd_unit()
    if unit is not None:
        parts.append(tr("lancé par systemd : {unit}").format(unit=unit) if unit else tr("lancé par systemd"))
        if unit and unit_masked(unit):
            parts.append(tr("service masqué"))
    return " · ".join(p for p in parts if p)


def not_here_text(off: tuple[str, str]) -> tuple[str, str]:
    """(mention courte, explication) d'une entrée qui ne démarre pas dans cette session."""
    kind, what = off
    if kind == "desktop":
        if what:
            return (tr("{desktop} seulement").format(desktop=what),
                    tr("Prévu pour un autre bureau ({desktop}) : cette session ne le lance pas, même activé. Sans doute "
                       "un reste d'une installation de ce bureau ; vous pouvez le supprimer.").format(desktop=what))
        return (tr("Pas pour ce bureau"),
                tr("Exclu de ce bureau (NotShowIn) : cette session ne le lance pas, même activé."))
    return (tr("Programme absent"),
            tr("« {program} » n'est pas installé : rien ne démarre, même activé. Sans doute un reste d'un paquet "
               "désinstallé ; vous pouvez le supprimer.").format(program=what))


# ------------------------------------------------------------------ liste

class EntryRow(Adw.ActionRow):
    def __init__(self, win: "MainWindow", item: en.Item):
        super().__init__(activatable=True)
        self.win = win
        self.set_subtitle_lines(2)
        self.icon = Gtk.Image(pixel_size=32)
        self.add_prefix(self.icon)
        # état prévu pour TOUS les utilisateurs quand il est « coupé » (l'interrupteur, lui, est le vôtre)
        self.for_all = Gtk.Label(label=tr("coupé pour tous"), valign=Gtk.Align.CENTER, css_classes=["eos-badge"],
                                 tooltip_text=tr("Coupé pour tous les utilisateurs par le fichier du système ; "
                                                 "l'interrupteur montre ce qui démarre pour vous"))
        self.add_suffix(self.for_all)
        self.switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.switch.connect("notify::active", self._toggled)
        self.add_suffix(self.switch)
        self.systemd = Gtk.Label(label="systemd", valign=Gtk.Align.CENTER, css_classes=["caption", "dim-label"],
                                 tooltip_text=tr("Sous GNOME, c'est un service systemd qui le lance : cette entrée "
                                                 "est ignorée"))
        self.add_suffix(self.systemd)
        # ne démarre pas ici même activé (autre bureau, programme absent) : mention à la place de l'interrupteur
        self.elsewhere = Gtk.Label(valign=Gtk.Align.CENTER, css_classes=["caption", "dim-label"])
        self.add_suffix(self.elsewhere)
        self.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        self.connect("activated", lambda *_: self.win.open_details(self.item.file_id))
        self._quiet = False
        self.update(item)

    def update(self, item: en.Item):
        self.item = item
        row_title(self, item.entry.name, describe(item))
        set_icon(self.icon, item.entry.icon)
        self._quiet = True
        self.switch.set_active(item.enabled)
        self._quiet = False
        self.switch.set_tooltip_text(tr("Lancé à l'ouverture de session") if item.enabled
                                     else tr("Pas lancé à l'ouverture de session"))
        self.switch.update_property([Gtk.AccessibleProperty.LABEL], [shown(item.entry.name)])
        managed = item.systemd_unit() is not None             # interrupteur sans effet sous GNOME : remplacé
        off = None if managed else item.not_here()
        self.switch.set_visible(not managed and off is None)
        self.for_all.set_visible(item.system is not None and not item.system.enabled and not managed and off is None)
        self.systemd.set_visible(managed)
        self.elsewhere.set_visible(off is not None)
        if off is not None:
            label, why = not_here_text(off)
            self.elsewhere.set_label(label)
            self.elsewhere.set_tooltip_text(why)

    def _toggled(self, sw, *_):
        if self._quiet:
            return
        self.win.set_enabled(self.item.file_id, sw.get_active())


class Group:
    """Un Adw.PreferencesGroup tenu à jour sans tout reconstruire (défilement et focus gardés)."""

    def __init__(self, win: "MainWindow", title: str, description: str):
        self.win = win
        self.widget = Adw.PreferencesGroup(title=title, description=description)
        self.rows: dict[str, EntryRow] = {}
        self.order: list[str] = []
        self.extra: list[Gtk.Widget] = []

    def fill(self, items: list[en.Item]):
        ids = [it.file_id for it in items]
        if ids != self.order:
            for row in self.rows.values():
                self.widget.remove(row)
            for w in self.extra:
                self.widget.remove(w)
            old = self.rows
            self.rows = {}
            for it in items:
                row = old.get(it.file_id) or EntryRow(self.win, it)
                self.rows[it.file_id] = row
                self.widget.add(row)
            for w in self.extra:
                self.widget.add(w)
            self.order = ids
        for it in items:
            self.rows[it.file_id].update(it)

    def add_extra(self, w: Gtk.Widget):
        self.extra.append(w)
        self.widget.add(w)

    def filter(self, query: str) -> int:
        shown_rows = 0
        for row in self.rows.values():
            e = row.item.entry
            ok = not query or matches(query, e.name, e.comment, e.command, row.item.file_id)
            row.set_visible(ok)
            shown_rows += ok
        return shown_rows


class ListPage(Adw.NavigationPage):
    def __init__(self, win: "MainWindow"):
        super().__init__(title=APP_NAME, tag="list")
        self.win = win
        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text=tr("Ajouter un programme"),
                         action_name="win.add")
        header.pack_start(add)
        menu = Gio.Menu()
        menu.append(tr("Préférences"), "app.preferences")
        menu.append(tr("Raccourcis clavier"), "win.show-help-overlay")
        menu.append(tr("À propos d'Éos"), "app.about")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, primary=True,
                                       tooltip_text=tr("Menu principal")))
        self.search_button = Gtk.ToggleButton(icon_name="system-search-symbolic", tooltip_text=tr("Rechercher"))
        header.pack_end(self.search_button)
        view.add_top_bar(header)

        self.search_bar = Gtk.SearchBar()
        self.search = Gtk.SearchEntry(placeholder_text=tr("Rechercher un programme"), hexpand=True)
        clamp = Adw.Clamp(maximum_size=560, child=self.search)
        self.search_bar.set_child(clamp)
        self.search_bar.connect_entry(self.search)
        self.search_bar.bind_property("search-mode-enabled", self.search_button, "active",
                                      GObject.BindingFlags.BIDIRECTIONAL)
        self.search.connect("search-changed", lambda *_: self.apply_filter())
        view.add_top_bar(self.search_bar)

        self._has_hidden = self._sys_visible = False
        self.stack = Gtk.Stack()
        self.page = Adw.PreferencesPage()
        self.user = Group(win, tr("Pour vous"), tr("Lancés à l'ouverture de votre session"))
        self.empty_row = Adw.ActionRow(activatable=True)
        row_title(self.empty_row, tr("Ajouter un programme…"),
                  tr("Une application, un script ou une commande, lancé à chaque ouverture de session"))
        self.empty_row.add_prefix(Gtk.Image(icon_name="list-add-symbolic"))
        self.empty_row.set_action_name("win.add")
        self.user.add_extra(self.empty_row)
        self.page.add(self.user.widget)

        # interrupteur des programmes internes AU-DESSUS des listes qu'il complète : en bas, il partait sous la
        # liste dépliée et on le cherchait (retour d'un utilisateur)
        self.internal_group = Adw.PreferencesGroup()
        self.internal_row = Adw.SwitchRow(active=settings["show_internal"])
        row_title(self.internal_row, tr("Afficher les programmes internes"))
        self.internal_row.connect("notify::active",
                                  lambda r, *_: settings.__setitem__("show_internal", r.get_active()))
        self.internal_group.add(self.internal_row)
        self.page.add(self.internal_group)
        self.system = Group(win, tr("Programmes du système"),
                            tr("Installés pour tous les utilisateurs. L'interrupteur montre ce qui démarre pour "
                               "vous : le changer ne touche que votre session"))
        self.page.add(self.system.widget)
        self.services = ServicesSection(win)
        for g in self.services.groups:
            self.page.add(g)
        self._hidden_programs = 0
        self.stack.add_named(self.page, "list")
        self.no_result = Adw.StatusPage(icon_name="system-search-symbolic", title=tr("Aucun résultat"),
                                        description=tr("Essayez un autre mot. Éos montre ce qui démarre avec "
                                                       "votre session, pas les services de l'ordinateur, démarrés "
                                                       "avant elle"))
        self.stack.add_named(self.no_result, "none")
        view.set_content(self.stack)
        self.set_child(view)

    def fill(self, items: list[en.Item]):
        internal_on = settings["show_internal"]
        mine = [it for it in items if it.kind == "user"]
        system = [it for it in items if it.kind != "user"]
        hidden = [it for it in system if it.internal()]
        visible = system if internal_on else [it for it in system if not it.internal()]
        self.user.fill(mine)
        self.system.fill(visible)
        self._sys_visible = features.enabled("system_entries") and bool(visible or hidden)
        self._hidden_programs = len(hidden) if features.enabled("system_entries") else 0
        self.internal_row.set_active(internal_on)
        self._sync_internal()
        self.apply_filter()

    def fill_services(self, services):
        self.services.fill(services)
        self._sync_internal()
        self.apply_filter()

    def _sync_internal(self):
        n_srv = self.services.hidden if self.win.services_on() else 0
        parts = []
        if self._hidden_programs:
            parts.append(ntr("{n} service du bureau, d'un autre bureau ou d'un programme absent",
                             "{n} services du bureau, d'autres bureaux ou de programmes absents",
                             self._hidden_programs).format(n=self._hidden_programs))
        if n_srv:
            parts.append(hidden_text(n_srv))
        self.internal_row.set_subtitle(" · ".join(parts))
        self._has_hidden = bool(parts) or settings["show_internal"]

    def apply_filter(self):
        q = self.search.get_text().strip() if self.search_bar.get_search_mode() else ""
        n_user = self.user.filter(q)
        n_sys = self.system.filter(q) if features.enabled("system_entries") else 0
        self.empty_row.set_visible(not q and not self.user.rows)
        n_srv = self.services.filter(q, matches) if self.win.services_on() else 0
        self.internal_group.set_visible(self._has_hidden and not q)
        self.user.widget.set_visible(not q or n_user > 0)
        self.system.widget.set_visible(self._sys_visible and (not q or n_sys > 0))
        self.services.set_visible(self.win.services_on() and (not q or n_srv > 0))
        self.stack.set_visible_child_name("none" if q and n_user + n_sys + n_srv == 0 else "list")

    def toggle_search(self):
        self.search_bar.set_search_mode(not self.search_bar.get_search_mode())
        if self.search_bar.get_search_mode():
            self.search.grab_focus()


# ------------------------------------------------------------------ page d'un programme

class DetailsPage(Adw.NavigationPage):
    """Un programme (existant : `file_id`) ou un nouveau (`fields` pré-remplis, `app_id` d'une application)."""

    def __init__(self, win: "MainWindow", file_id: str = "", fields: Optional[en.Fields] = None,
                 app_id: str = ""):
        super().__init__(tag="details")
        self.win = win
        self.file_id = file_id
        self.app_id = app_id
        self.item = win.find(file_id) if file_id else None
        self.is_new = self.item is None
        self.original = fields or (self._fields_of(self.item) if self.item else en.Fields("", "", ""))
        self.saved_now = False
        self.set_title(shown(self.original.name) if not self.is_new else tr("Nouveau programme"))

        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.save_button = Gtk.Button(label=tr("Ajouter") if self.is_new else tr("Enregistrer"),
                                      css_classes=["suggested-action"])
        self.save_button.connect("clicked", lambda *_: self.save())
        header.pack_end(self.save_button)
        view.add_top_bar(header)

        page = Adw.PreferencesPage()
        top = Adw.PreferencesGroup()
        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_bottom=6)
        self.big_icon = Gtk.Image(pixel_size=64, css_classes=["icon-dropshadow"])
        set_icon(self.big_icon, self.original.icon)
        head.append(self.big_icon)
        self.heading = Gtk.Label(css_classes=["title-2"], wrap=True, justify=Gtk.Justification.CENTER)
        self.heading.set_label(shown(self.original.name) or tr("Nouveau programme"))
        head.append(self.heading)
        self.where = Gtk.Label(css_classes=["dim-label"], wrap=True, justify=Gtk.Justification.CENTER)
        head.append(self.where)
        top.add(head)
        page.add(top)

        main = Adw.PreferencesGroup()
        self.enabled_row = Adw.SwitchRow(active=self.original.enabled)
        row_title(self.enabled_row, tr("Lancer à l'ouverture de votre session"))
        main.add(self.enabled_row)
        page.add(main)

        # programme lancé par systemd (X-GNOME-HiddenUnderSystemd) : l'entrée ne sert pas sous GNOME
        self.systemd_group = Adw.PreferencesGroup()
        self.systemd_row = Adw.ActionRow()
        self.systemd_row.set_subtitle_lines(0)
        self.systemd_row.add_prefix(Gtk.Image(icon_name="dialog-information-symbolic"))
        self.unit_button = Gtk.Button(label=tr("Voir le service"), valign=Gtk.Align.CENTER)
        self.unit_button.connect("clicked", lambda *_: self.win.open_unit(self._unit))
        self.systemd_row.add_suffix(self.unit_button)
        self.systemd_group.add(self.systemd_row)
        page.add(self.systemd_group)
        self._unit = None

        # ne démarre pas ici (autre bureau, programme absent)
        self.elsewhere_group = Adw.PreferencesGroup()
        self.elsewhere_row = Adw.ActionRow()
        self.elsewhere_row.set_subtitle_lines(0)
        self.elsewhere_row.add_prefix(Gtk.Image(icon_name="dialog-information-symbolic"))
        self.elsewhere_group.add(self.elsewhere_row)
        page.add(self.elsewhere_group)

        prog = Adw.PreferencesGroup(title=tr("Programme"))
        self.name_row = Adw.EntryRow(title=tr("Nom"))
        self.name_row.set_text(shown(self.original.name))
        prog.add(self.name_row)
        self.comment_row = Adw.EntryRow(title=tr("Description"))
        self.comment_row.set_text(shown(self.original.comment))
        prog.add(self.comment_row)
        self.command_row = Adw.EntryRow(title=tr("Commande"))
        self.command_row.set_text(shown(self.original.command))
        pick = Gtk.Button(icon_name="document-open-symbolic", valign=Gtk.Align.CENTER,
                          tooltip_text=tr("Choisir un script ou un programme"), css_classes=["flat"])
        pick.connect("clicked", lambda *_: self.pick_script())
        self.command_row.add_suffix(pick)
        prog.add(self.command_row)
        self.command_note = Gtk.Label(xalign=0, wrap=True, margin_top=6, css_classes=["caption", "dim-label"])
        prog.add(self.command_note)
        self.terminal_row = Adw.SwitchRow(active=self.original.terminal)
        row_title(self.terminal_row, tr("Ouvrir dans un terminal"))
        self.terminal_row.set_subtitle(tr("Pour un script qui affiche quelque chose ou pose une question"))
        prog.add(self.terminal_row)
        self.keep_row = Adw.SwitchRow(active=self.original.keep_open)
        row_title(self.keep_row, tr("Garder le terminal ouvert à la fin"))
        self.keep_row.set_subtitle(tr("Pour lire ce qu'affiche la commande ; Entrée le ferme"))
        prog.add(self.keep_row)
        self.delay_row = Adw.SpinRow.new_with_range(0, en.MAX_DELAY, 1)
        row_title(self.delay_row, tr("Attendre avant de lancer"))
        self.delay_row.set_subtitle(tr("En secondes, après l'ouverture de session (0 : tout de suite)"))
        self.delay_row.set_value(self.original.delay)
        prog.add(self.delay_row)
        page.add(prog)

        actions = Adw.PreferencesGroup()
        box = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER, margin_top=6)
        self.run_button = Gtk.Button(label=tr("Lancer maintenant"), css_classes=["pill"])
        self.run_button.connect("clicked", lambda *_: self.run_now())
        box.append(self.run_button)
        self.reset_button = Gtk.Button(label=tr("Rétablir l'original"), css_classes=["pill"],
                                       tooltip_text=tr("Retirer votre copie : le programme du système reprend"))
        self.reset_button.connect("clicked", lambda *_: self.win.remove(self.file_id))
        box.append(self.reset_button)
        self.delete_button = Gtk.Button(label=tr("Supprimer"), css_classes=["pill", "destructive-action"])
        self.delete_button.connect("clicked", lambda *_: self.win.remove(self.file_id))
        box.append(self.delete_button)
        actions.add(box)
        page.add(actions)

        self.file_group = Adw.PreferencesGroup()
        self.file_row = Adw.ActionRow(subtitle_selectable=True)
        row_title(self.file_row, tr("Fichier"))
        folder = Gtk.Button(icon_name="folder-open-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"],
                            tooltip_text=tr("Ouvrir le dossier"))
        folder.connect("clicked", lambda *_: self.open_folder())
        self.file_row.add_suffix(folder)
        self.file_group.add(self.file_row)
        page.add(self.file_group)

        view.set_content(page)
        self.set_child(view)
        for row in (self.name_row, self.comment_row, self.command_row):
            row.connect("changed", lambda *_: self.sync())
        for row in (self.enabled_row, self.terminal_row, self.keep_row):
            row.connect("notify::active", lambda *_: self.sync())
        self.terminal_row.connect("notify::active", self._terminal_toggled)
        self.delay_row.connect("notify::value", lambda *_: self.sync())
        self.connect("hidden", self._on_hidden)
        self.refresh_item()
        self.sync()

    @staticmethod
    def _fields_of(item: en.Item) -> en.Fields:
        e = item.entry
        return en.Fields(name=e.name, comment=e.comment, command=e.command, terminal=e.terminal, delay=e.delay,
                         enabled=e.enabled, icon=e.icon, keep_open=e.keep_open)

    def fields(self) -> en.Fields:
        return en.Fields(name=self.name_row.get_text(), comment=self.comment_row.get_text(),
                         command=self.command_row.get_text(), terminal=self.terminal_row.get_active(),
                         delay=int(self.delay_row.get_value()), enabled=self.enabled_row.get_active(),
                         icon=self.original.icon,
                         keep_open=self.terminal_row.get_active() and self.keep_row.get_active())

    def changed(self) -> bool:
        f, o = self.fields(), self.original
        return (f.name.strip(), f.comment.strip(), f.command.strip(), f.terminal, f.delay, f.enabled, f.keep_open) != \
            (o.name.strip(), o.comment.strip(), o.command.strip(), o.terminal, o.delay, o.enabled, o.keep_open)

    def _terminal_toggled(self, row, *_):
        """Terminal demandé : gardé ouvert à la fin d'office (sinon il se referme aussitôt sur une commande courte —
        « uname -r » ne montrait rien, retour d'un utilisateur) ; décochable."""
        if row.get_active() and not self.original.terminal:
            self.keep_row.set_active(True)

    def refresh_item(self):
        """Programme relu (enregistré ici ou changé ailleurs) : boutons et ligne « Fichier »."""
        if not self.is_new:
            self.item = self.win.find(self.file_id) or self.item
        it = self.item
        kind = it.kind if it else "new"
        self.where.set_label({
            "user": tr("Programme à vous"),
            "system": tr("Programme du système : vos changements en feront une copie personnelle"),
            "override": tr("Programme du système, modifié pour vous"),
            "new": tr("Nouveau programme, lancé à chaque ouverture de votre session"),
        }[kind])
        self.reset_button.set_visible(kind == "override")
        if it is not None and it.system is not None:          # état prévu pour tous, à côté du vôtre
            self.enabled_row.set_subtitle(tr("Pour tous les utilisateurs : activé") if it.system.enabled
                                          else tr("Pour tous les utilisateurs : coupé"))
        else:
            self.enabled_row.set_subtitle("")
        self.delete_button.set_visible(kind == "user")
        self._unit = it.systemd_unit() if it is not None else None
        self.systemd_group.set_visible(self._unit is not None)
        if self._unit is not None:
            row_title(self.systemd_row, tr("Lancé par systemd : {unit}").format(unit=self._unit) if self._unit
                      else tr("Lancé par systemd"),
                      tr("Sous GNOME, cette entrée est ignorée : c'est le service systemd qui lance le programme. "
                         "Pour l'arrêter ou l'empêcher de démarrer, passez par le service.")
                      + ("\n" + tr("Le service est masqué : le programme ne démarre pas.")
                         if self._unit and unit_masked(self._unit) else ""))
            self.unit_button.set_visible(bool(self._unit))
        off = it.not_here() if it is not None and self._unit is None else None
        self.elsewhere_group.set_visible(off is not None)
        if off is not None:
            label, why = not_here_text(off)
            row_title(self.elsewhere_row, label, why)
        self.enabled_row.set_sensitive(self._unit is None and off is None)
        self.run_button.set_visible(features.enabled("run_now"))
        self.file_group.set_visible(it is not None)
        if it is not None:
            self.file_row.set_subtitle(shown(it.entry.path))

    def sync(self):
        self.keep_row.set_visible(self.terminal_row.get_active())
        f = self.fields()
        err = en.check(f)
        for row, key in ((self.name_row, "name"), (self.command_row, "command")):
            bad = err == key and (bool(getattr(f, key).strip()) or key == "command" and not self.is_new)
            if bad:
                row.add_css_class("error")
            else:
                row.remove_css_class("error")
        if err == "command" and f.command.strip():
            note = tr("Commande incomplète : un guillemet n'est pas refermé")
        elif f.command.strip() and not en.program_found(f.command):
            note = tr("⚠ Programme introuvable : vérifiez son nom ou son chemin")
        else:
            note = tr("La commande est lancée telle quelle, sans shell : pour « | », « && » ou « > », "
                      "passez par un script")
        self.command_note.set_label(note)
        self.save_button.set_sensitive(not err and (self.is_new or self.changed()))
        self.run_button.set_sensitive(err != "command")
        title = f.name.strip() or (tr("Nouveau programme") if self.is_new else self.original.name)
        self.heading.set_label(shown(title))

    def save(self, quiet: bool = False) -> bool:
        f = self.fields()
        if en.check(f) or not (self.is_new or self.changed()):
            return False
        try:
            if self.is_new:
                path, snap = en.create(f, self.app_id)
                self.file_id = os.path.basename(path)
                self.is_new = False
                self.save_button.set_label(tr("Enregistrer"))
                self.win.refresh()
                self.win.done(tr("« {name} » sera lancé à l'ouverture de session").format(name=f.name.strip())
                              if f.enabled else tr("« {name} » ajouté, coupé pour l'instant").format(
                                  name=f.name.strip()), snap)
            else:
                item = self.win.find(self.file_id) or self.item
                snap = en.save_item(item, f)
                self.win.refresh()
                self.win.done(tr("Modifications enregistrées"), snap)
        except (en.EntryError, OSError, GLib.Error) as e:
            alert(self, tr("Impossible d'enregistrer"), shown(str(e)))
            return False
        self.original = f
        self.saved_now = True
        self.set_title(shown(f.name.strip()))
        self.refresh_item()
        self.sync()
        return True

    def _on_hidden(self, *_):
        """Page quittée avec des changements valides : enregistrés (rien n'est perdu) ; un nouveau programme non
        ajouté est abandonné (c'est « Annuler »)."""
        if not self.is_new and self.changed():
            if en.check(self.fields()):
                toast(self.win, tr("Modifications abandonnées : nom ou commande manquant"))
            else:
                self.save()

    def pick_script(self):
        dialog = Gtk.FileDialog(title=tr("Choisir un script ou un programme"), modal=True)
        dialog.set_initial_folder(Gio.File.new_for_path(GLib.get_home_dir()))
        dialog.open(self.win, None, self._picked)

    def _picked(self, dialog, result):
        try:
            f = dialog.open_finish(result)
        except GLib.Error:
            return
        path = f.get_path() if f is not None else None
        if not path:
            return
        if not os.access(path, os.X_OK):
            def answer(r):
                if r == "chmod":
                    try:
                        os.chmod(path, os.stat(path).st_mode | 0o100)
                    except OSError as e:
                        alert(self, tr("Impossible de le rendre exécutable"), shown(str(e)))
                        return
                    self._use_script(path)
            alert(self, tr("Ce fichier n'est pas exécutable"),
                  tr("Pour être lancé à l'ouverture de session, « {name} » doit pouvoir s'exécuter.").format(
                      name=shown(os.path.basename(path))),
                  responses=(("cancel", tr("Annuler")), ("chmod", tr("Le rendre exécutable"))),
                  default="chmod", suggested="chmod", callback=answer)
            return
        self._use_script(path)

    def _use_script(self, path: str):
        self.command_row.set_text(shown(en.show_command([path])))
        if not self.name_row.get_text().strip():
            self.name_row.set_text(shown(os.path.splitext(os.path.basename(path))[0]))

    def run_now(self):
        try:
            argv = en.command_argv(self.command_row.get_text())
        except en.EntryError:
            return
        if self.terminal_row.get_active():
            if self.keep_row.get_active():
                argv = ["sh", "-c", en.keep_open_script(argv)]
            argv = en.terminal_argv(argv)
        try:
            # pas GLib.spawn_async : celui d'Ubuntu 26.10 refuse une sortie envoyée à la poubelle, et ne lance rien
            launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDOUT_SILENCE
                                                  | Gio.SubprocessFlags.STDERR_SILENCE)
            launcher.set_cwd(GLib.get_home_dir())
            launcher.spawnv(argv)
        except GLib.Error as e:
            alert(self, tr("Impossible de lancer « {name} »").format(name=shown(self.name_row.get_text())),
                  shown(e.message))
            return
        toast(self.win, tr("« {name} » lancé").format(name=shown(self.name_row.get_text().strip() or argv[0])))

    def open_folder(self):
        if self.item is None:
            return
        launcher = Gtk.FileLauncher.new(Gio.File.new_for_path(self.item.entry.path))
        launcher.open_containing_folder(self.win, None, None)


# ------------------------------------------------------------------ ajouter : applications installées

def app_texts(app) -> tuple[str, str]:
    """Nom et description, dans la langue choisie pour Éos : GIO ne connaît que celle du système."""
    if en.forced_language():
        entry = en.Entry(app.get_filename(), "app")
        if entry.name:
            return entry.name, entry.comment
    return app.get_display_name() or app.get_name() or app.get_id() or "", app.get_description() or ""


class AddPage(Adw.NavigationPage):
    def __init__(self, win: "MainWindow"):
        super().__init__(title=tr("Ajouter un programme"), tag="add")
        self.win = win
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        self.search = Gtk.SearchEntry(placeholder_text=tr("Rechercher une application"), hexpand=True,
                                      margin_start=12, margin_end=12, margin_bottom=6)
        self.search.connect("search-changed", lambda *_: self.apply_filter())
        view.add_top_bar(Adw.Clamp(maximum_size=560, child=self.search))
        page = Adw.PreferencesPage()
        other = Adw.PreferencesGroup()
        script = Adw.ActionRow(activatable=True)
        row_title(script, tr("Un script ou un programme…"), tr("Choisir un fichier exécutable"))
        script.add_prefix(Gtk.Image(icon_name="text-x-script-symbolic"))
        script.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        script.connect("activated", lambda *_: self.win.new_entry(pick=True))
        other.add(script)
        command = Adw.ActionRow(activatable=True)
        row_title(command, tr("Une commande…"), tr("Écrire la commande à lancer"))
        command.add_prefix(Gtk.Image(icon_name="utilities-terminal-symbolic"))
        command.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        command.connect("activated", lambda *_: self.win.new_entry())
        other.add(command)
        page.add(other)
        self.apps = Adw.PreferencesGroup(title=tr("Applications"))
        page.add(self.apps)
        self.app_rows: list[Adw.ActionRow] = []
        view.set_content(page)
        self.set_child(view)
        self._filled = False
        self.connect("showing", lambda *_: self._fill())
        self.connect("shown", lambda *_: (self.search.grab_focus(), None)[1])

    def _fill(self):
        if self._filled:
            return
        self._filled = True
        apps = [a for a in all_apps() if a.should_show() and isinstance(a, Gio.DesktopAppInfo)
                and a.get_filename()]
        texts = {a: app_texts(a) for a in apps}
        apps.sort(key=lambda a: fold(texts[a][0]))
        own = "io.github.eos.Eos.desktop"
        for app in apps:
            if app.get_id() == own:
                continue
            row = Adw.ActionRow(activatable=True)
            name, comment = texts[app]
            row_title(row, name, comment)
            row.set_subtitle_lines(1)
            img = Gtk.Image(pixel_size=32)
            gicon = app.get_icon()
            if gicon is not None:
                img.set_from_gicon(gicon)
            else:
                img.set_from_icon_name(FALLBACK_ICON)
            row.add_prefix(img)
            row._app = app
            row._key = " ".join([name, comment, app.get_id() or "",
                                 " ".join(app.get_keywords() or [])])
            row.connect("activated", lambda r: self.win.add_app(r._app))
            self.apps.add(row)
            self.app_rows.append(row)
        self.apply_filter()

    def apply_filter(self):
        q = self.search.get_text().strip()
        n = 0
        for row in self.app_rows:
            ok = not q or matches(q, row._key)
            row.set_visible(ok)
            n += ok
        self.apps.set_visible(n > 0)


# ------------------------------------------------------------------ fenêtre

class MainWindow(ServicesMixin, Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=APP_NAME)
        self.set_default_size(settings["window_width"], settings["window_height"])
        self.set_size_request(360, 400)
        if settings["window_maximized"]:
            self.maximize()
        self.items: list[en.Item] = []
        self.toast_overlay = Adw.ToastOverlay()
        self.nav = Adw.NavigationView()
        self.toast_overlay.set_child(self.nav)
        self.set_content(self.toast_overlay)
        self.list_page = ListPage(self)
        self.nav.add(self.list_page)
        self.add_page = None
        self._monitors = []
        self.init_services()
        self._refresh_id = 0

        from .shortcuts import shortcuts_window
        for name, cb, accels in (
                ("add", self.show_add, ["<Control>n"]),
                ("search", self.toggle_search, ["<Control>f"]),
                ("save", self.save_current, ["<Control>s"]),
                ("close", self.close, ["<Control>w"]),
                ("show-help-overlay", lambda: self._shortcuts(shortcuts_window), ["F1", "<Control>question"])):
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", lambda _a, _p, cb=cb: cb())
            self.add_action(a)
            app.set_accels_for_action(f"win.{name}", accels)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)
        self.connect("close-request", self._on_close)
        settings.connect(self._on_setting)
        self.refresh()
        self._watch()
        self.refresh_services()
        self.nav.connect("popped", lambda *_: self.refresh_services() if self.nav.get_visible_page()
                         is self.list_page else None)

    # --- données ---

    def find(self, file_id: str) -> Optional[en.Item]:
        return next((it for it in self.items if it.file_id == file_id), None)

    def refresh(self) -> bool:
        self._refresh_id = 0
        self.items = en.scan()
        self.list_page.fill(self.items)
        page = self.nav.get_visible_page()
        if isinstance(page, DetailsPage):
            page.refresh_item()
        return False

    def refresh_soon(self, *_):
        if not self._refresh_id:
            self._refresh_id = GLib.timeout_add(REFRESH_MS, self.refresh)

    def _watch(self):
        os.makedirs(en.user_dir(), exist_ok=True)
        for d in [en.user_dir()] + en.system_dirs():
            if not os.path.isdir(d):
                continue
            try:
                mon = Gio.File.new_for_path(d).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
            except GLib.Error:
                continue
            mon.connect("changed", self.refresh_soon)
            self._monitors.append(mon)

    def _on_setting(self, key, _value):
        if key in ("show_internal", "features"):
            self.list_page.fill(self.items)
            self.refresh_services()
            page = self.nav.get_visible_page()
            if isinstance(page, DetailsPage):
                page.refresh_item()

    # --- actions ---

    def done(self, text: str, snap: Optional[en.Snapshot]):
        """Notification avec « Annuler » (l'instantané d'avant l'opération)."""
        def undo():
            try:
                snap.restore()
            except OSError as e:
                alert(self, tr("Impossible d'annuler"), shown(str(e)))
            self.refresh()
            page = self.nav.get_visible_page()
            if isinstance(page, DetailsPage) and not page.is_new:
                self.nav.pop()
        toast(self, text, tr("Annuler") if snap is not None and snap.files else "", undo)

    def set_enabled(self, file_id: str, on: bool):
        item = self.find(file_id)
        if item is None or item.enabled == on:
            return
        try:
            en.set_enabled(item, on)
        except (OSError, GLib.Error) as e:
            alert(self, tr("Impossible de changer « {name} »").format(name=shown(item.entry.name)), shown(str(e)))
        self.refresh()

    def remove(self, file_id: str):
        item = self.find(file_id)
        if item is None:
            return
        name = item.entry.name
        try:
            snap = en.remove(item, permanently=settings["delete_permanently"])
        except (OSError, GLib.Error) as e:
            alert(self, tr("Impossible de supprimer « {name} »").format(name=shown(name)), shown(str(e)))
            return
        if isinstance(self.nav.get_visible_page(), DetailsPage):
            self.nav.get_visible_page().original = self.nav.get_visible_page().fields()     # rien à enregistrer
            self.nav.pop_to_tag("list")
        self.refresh()
        self.done(tr("« {name} » : original du système rétabli").format(name=shown(name)) if item.kind == "override"
                  else (tr("« {name} » supprimé").format(name=shown(name)) if settings["delete_permanently"]
                        else tr("« {name} » mis à la corbeille").format(name=shown(name))), snap)

    def open_unit(self, unit: str):
        """« Voir le service » d'un programme lancé par systemd : sa page dans « Services de session » (proposé
        d'activer la fonctionnalité si elle est coupée)."""
        if not unit:
            return
        if not self.services_on():
            def answer(r):
                if r == "on":
                    features.set_enabled("user_services", True)
                    self._open_unit_when_listed(unit, 50)
            alert(self, tr("Afficher les services de session ?"),
                  tr("Ce programme est lancé par le service systemd « {unit} ». Les services de session sont une "
                     "fonctionnalité pour les utilisateurs avertis, coupée par défaut.").format(unit=unit),
                  responses=(("cancel", tr("Annuler")), ("on", tr("Activer"))), default="on", suggested="on",
                  callback=answer)
            return
        if self.find_service(unit) is not None:
            self.open_service(unit)
        else:
            self.refresh_services()
            self._open_unit_when_listed(unit, 50)

    def _open_unit_when_listed(self, unit: str, tries: int):
        def check():
            nonlocal tries
            if self.find_service(unit) is not None:
                self.open_service(unit)
                return False
            tries -= 1
            if tries <= 0:
                toast(self, tr("Service « {unit} » introuvable").format(unit=unit))
                return False
            return True
        GLib.timeout_add(100, check)

    def open_details(self, file_id: str):
        if self.find(file_id) is None:
            return
        self.nav.push(DetailsPage(self, file_id=file_id))

    def show_add(self):
        if self.nav.get_visible_page() is not self.list_page:
            self.nav.pop_to_tag("list")
        if self.add_page is None:
            self.add_page = AddPage(self)
        self.add_page.search.set_text("")
        self.nav.push(self.add_page)

    def add_app(self, app: Gio.DesktopAppInfo):
        fid = app.get_id() or os.path.basename(app.get_filename())
        existing = self.find(fid)
        if existing is not None:
            toast(self, tr("« {name} » est déjà dans la liste").format(name=shown(existing.entry.name)))
            self.nav.push(DetailsPage(self, file_id=fid))
            return
        fields, _fid = en.from_app(app.get_filename())
        self.nav.push(DetailsPage(self, fields=fields, app_id=fid))

    def new_entry(self, pick: bool = False):
        page = DetailsPage(self, fields=en.Fields("", "", ""))
        self.nav.push(page)
        if pick:
            page.pick_script()
        else:
            GLib.idle_add(lambda: (page.name_row.grab_focus(), False)[1])

    def save_current(self):
        page = self.nav.get_visible_page()
        if isinstance(page, DetailsPage):
            page.save()

    def toggle_search(self):
        page = self.nav.get_visible_page()
        if page is self.list_page:
            self.list_page.toggle_search()
        elif isinstance(page, AddPage):
            page.search.grab_focus()

    def _shortcuts(self, factory: Callable):
        w = factory()
        w.set_transient_for(self)
        w.present()

    def _on_key(self, ctl, keyval, keycode, state):
        if keyval == Gdk.KEY_Escape and not state & Gdk.ModifierType.CONTROL_MASK:
            if self.nav.get_visible_page() is self.list_page and self.list_page.search_bar.get_search_mode():
                self.list_page.search_bar.set_search_mode(False)
                return True
            if self.nav.get_visible_page() is not self.list_page:
                self.nav.pop()
                return True
        if state & Gdk.ModifierType.CONTROL_MASK:              # Ctrl+? sur tous les claviers (repris de Nausicaa)
            typed = keyval
            try:
                ok, typed, *_ = self.get_display().translate_key(keycode, state & ~Gdk.ModifierType.CONTROL_MASK,
                                                                  0)
                if not ok:
                    typed = keyval
            except (TypeError, ValueError, AttributeError):
                typed = keyval
            if Gdk.keyval_to_unicode(typed) == ord("?"):
                self.activate_action("win.show-help-overlay", None)
                return True
        return False

    def _on_close(self, *_):
        page = self.nav.get_visible_page()
        if isinstance(page, DetailsPage) and not page.is_new and page.changed() and not en.check(page.fields()):
            page.save()
        settings["window_maximized"] = self.is_maximized()
        if not self.is_maximized():
            w, h = self.get_default_size()
            if w > 0 and h > 0:
                settings["window_width"], settings["window_height"] = w, h
        self.stop_services()
        for mon in self._monitors:
            mon.cancel()
        self._monitors = []
        settings.disconnect(self._on_setting)
        return False

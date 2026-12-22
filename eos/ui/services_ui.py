"""Services de session (systemd utilisateur) dans Éos : une section de la liste et une page par service. Toutes
les commandes systemctl / journalctl tournent dans un fil (`run_bg`) : la fenêtre ne se fige jamais. Fonctionnalité
`user_services`, coupée par défaut (pour les utilisateurs avertis) ; services essentiels en lecture seule, masqués
avec les programmes internes."""

from __future__ import annotations

import threading
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from .. import features  # noqa: E402
from ..backend import services as sv  # noqa: E402
from ..i18n import ntr, tr  # noqa: E402
from ..settings import settings  # noqa: E402
from .common import alert, copy_to_clipboard, shown, toast  # noqa: E402


def run_bg(fn: Callable, done: Callable[[object, Optional[Exception]], None]):
    """`fn()` dans un fil, puis `done(résultat, erreur)` dans la boucle GLib."""
    def work():
        try:
            res, err = fn(), None
        except Exception as e:          # noqa: BLE001 — rendu à l'interface, jamais perdu
            res, err = None, e
        GLib.idle_add(lambda: (done(res, err), False)[1])
    threading.Thread(target=work, daemon=True).start()


def state_text(s: sv.Service) -> str:
    if s.failed:
        return tr("en échec")
    if s.running:
        return tr("en marche")
    if s.active:
        return tr("arrêté")
    return ""


def describe(s: sv.Service) -> str:
    parts = [s.name]
    if s.file_state == "static" and not s.masked:
        parts.append(tr("lancé à la demande"))
    if s.global_enabled and not s.masked:
        parts.append(tr("activé pour tous les utilisateurs"))
    elif s.global_enabled and s.personal_masked and not s.global_masked:
        parts.append(tr("démarré pour les autres utilisateurs"))
    return " · ".join(parts)


def badge_of(s: sv.Service) -> tuple[str, str]:
    """Pastille de la ligne : (texte, classe de couleur du thème) ; ("", "") = rien."""
    if s.global_masked:
        return tr("masqué pour tous"), "warning"
    if s.personal_masked:
        return tr("masqué pour vous"), "warning"
    if s.masked:
        return tr("masqué"), "warning"
    if s.failed:
        return tr("en échec"), "error"
    if s.running:
        return tr("en marche"), "success"
    if s.active:
        return tr("arrêté"), "dim"
    return "", ""


def section_of(s: sv.Service) -> str:
    if s.masked:
        return "masked"
    return "enabled" if s.enabled else "disabled"


def _error_text(err: Exception) -> str:
    text = str(err)
    if text == "locked":
        return tr("Service essentiel de la session : Éos n'y touche pas")
    if "no installation config" in text or "no [Install]" in text.lower():
        return tr("Ce service ne prévoit pas de démarrage automatique (pas de section [Install])")
    return text


class ServiceRow(Adw.ActionRow):
    def __init__(self, win, s: sv.Service):
        super().__init__(activatable=True)
        self.win = win
        self.set_subtitle_lines(2)
        self.add_prefix(Gtk.Image(icon_name="system-run-symbolic", pixel_size=24))
        self.badge = Gtk.Label(valign=Gtk.Align.CENTER, css_classes=["eos-badge"])
        self.add_suffix(self.badge)
        self.lock = Gtk.Image(icon_name="changes-prevent-symbolic", tooltip_text=tr("Service essentiel : lecture seule"))
        self.add_suffix(self.lock)
        self.switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.switch.connect("notify::active", self._toggled)
        self.add_suffix(self.switch)
        self.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        self.connect("activated", lambda *_: self.win.open_service(self.service.name))
        self._quiet = False
        self.update(s)

    def update(self, s: sv.Service):
        self.service = s
        self.set_use_markup(False)
        self.set_title(shown(s.title))
        self.set_subtitle(shown(describe(s)))
        text, colour = badge_of(s)
        self.badge.set_label(text)
        self.badge.set_visible(bool(text))
        for c in ("success", "error", "warning", "dim"):
            if c == colour:
                self.badge.add_css_class(c)
            else:
                self.badge.remove_css_class(c)
        self.lock.set_visible(s.locked and not s.masked)
        self.switch.set_visible(s.togglable and not s.locked and not s.masked)
        self.switch.set_sensitive(not s.global_enabled)        # réglage pour tous : `--user disable` n'y peut rien
        self._quiet = True
        self.switch.set_active(s.enabled)
        self._quiet = False
        self.switch.set_tooltip_text(tr("Démarré à l'ouverture de session") if s.enabled
                                     else tr("Pas démarré à l'ouverture de session"))

    def _toggled(self, sw, *_):
        if not self._quiet:
            self.win.service_enable(self.service.name, sw.get_active())


SECTIONS = ("enabled", "disabled", "masked")


class ServicesSection:
    """En-tête « Services de session » puis une sous-section par état (demande de Tof : démarrés à l'ouverture,
    pas démarrés, masqués) ; chaque groupe vide est caché. `groups` sont ajoutés à la page dans l'ordre."""

    def __init__(self, win):
        self.win = win
        self.header = Adw.PreferencesGroup(
            title=tr("Services de session"),
            description=tr("Services systemd de votre session (systemctl --user), pour les utilisateurs avertis. Les "
                           "réglages faits pour tous les utilisateurs (sudo systemctl --global) sont signalés : ils "
                           "passent avant les vôtres"))
        self.parts = {
            "enabled": Adw.PreferencesGroup(title=tr("Démarrés à l'ouverture de session")),
            "disabled": Adw.PreferencesGroup(title=tr("Pas démarrés à l'ouverture de session")),
            "masked": Adw.PreferencesGroup(
                title=tr("Masqués"), description=tr("Ne peuvent pas démarrer, même à la demande d'un autre programme")),
        }
        self.groups = [self.header] + [self.parts[k] for k in SECTIONS]
        self.rows: dict[str, ServiceRow] = {}
        self.placed: dict[str, str] = {}             # nom → sous-section où la ligne est posée
        self.order: list[tuple[str, str]] = []
        self.empty = Adw.ActionRow()
        self.empty.set_use_markup(False)
        self.empty.set_title(tr("Aucun service à vous"))
        self.empty.set_subtitle(tr("Les services essentiels de la session sont avec les programmes internes"))
        self._empty_in = False           # posée seulement si utile : un groupe sans ligne visible laisse un trait
        self.hidden = 0
        self.loaded = False
        self._shown = True
        self._sync()

    def fill(self, all_services: list[sv.Service]):
        show_internal = settings["show_internal"]
        visible = [s for s in all_services if show_internal or not s.locked or s.masked]   # masqués : toujours
        self.hidden = len(all_services) - len(visible)
        ids = [(section_of(s), s.name) for s in visible]
        if ids != self.order:                        # ordre ou sous-section changés : lignes reposées
            for name, row in self.rows.items():
                self.parts[self.placed[name]].remove(row)
            old, self.rows, self.placed = self.rows, {}, {}
            for s in visible:
                row = old.get(s.name) or ServiceRow(self.win, s)
                part = section_of(s)
                self.rows[s.name] = row
                self.placed[s.name] = part
                self.parts[part].add(row)
            self.order = ids
        for s in visible:
            self.rows[s.name].update(s)
        self.loaded = True
        self._sync()

    def filter(self, query: str, matches) -> int:
        n = 0
        for row in self.rows.values():
            s = row.service
            ok = not query or matches(query, s.title, s.name)
            row.set_visible(ok)
            n += ok
        want = not query and self.loaded and not self.rows
        if want != self._empty_in:
            (self.header.add if want else self.header.remove)(self.empty)
            self._empty_in = want
        self._sync()
        return n

    def set_visible(self, on: bool):
        self._shown = on
        self._sync()

    def visible(self) -> bool:
        return self._shown

    def _sync(self):
        self.header.set_visible(self._shown)
        for part, group in self.parts.items():
            group.set_visible(self._shown and any(self.placed.get(n) == part and r.get_visible()
                                                  for n, r in self.rows.items()))


# ------------------------------------------------------------------ page d'un service

class ServicePage(Adw.NavigationPage):
    def __init__(self, win, name: str):
        super().__init__(tag="service")
        self.win = win
        self.name = name
        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text=tr("Actualiser"))
        refresh.connect("clicked", lambda *_: self.reload())
        header.pack_end(refresh)
        view.add_top_bar(header)
        page = Adw.PreferencesPage()

        top = Adw.PreferencesGroup()
        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_bottom=6)
        head.append(Gtk.Image(icon_name="system-run-symbolic", pixel_size=64, css_classes=["dim-label"]))
        self.heading = Gtk.Label(css_classes=["title-2"], wrap=True, justify=Gtk.Justification.CENTER)
        head.append(self.heading)
        self.sub = Gtk.Label(css_classes=["dim-label"], wrap=True, justify=Gtk.Justification.CENTER)
        head.append(self.sub)
        top.add(head)
        page.add(top)

        main = Adw.PreferencesGroup()
        self.enabled_row = Adw.SwitchRow()
        self.enabled_row.set_use_markup(False)
        self.enabled_row.set_title(tr("Démarrer à l'ouverture de session"))
        self.enabled_row.connect("notify::active", self._toggled)
        main.add(self.enabled_row)
        self.state_row = Adw.ActionRow()
        self.state_row.set_use_markup(False)
        self.state_row.set_title(tr("État"))
        main.add(self.state_row)
        page.add(main)

        # réglage fait pour TOUS les utilisateurs (sudo systemctl --global) : il passe avant ceux d'ici
        self.scope_group = Adw.PreferencesGroup()
        self.scope_row = Adw.ActionRow()
        self.scope_row.set_use_markup(False)
        self.scope_row.set_subtitle_lines(0)
        self.scope_row.add_prefix(Gtk.Image(icon_name="dialog-information-symbolic"))
        self.scope_group.add(self.scope_row)
        self.command_hint = Adw.ActionRow(subtitle_selectable=True)
        self.command_hint.set_use_markup(False)
        self.command_hint.set_title(tr("Dans un terminal"))
        self.command_hint.add_css_class("monospace")
        copy = Gtk.Button(icon_name="edit-copy-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"],
                          tooltip_text=tr("Copier la commande"))
        copy.connect("clicked", lambda b: (copy_to_clipboard(b, self.command_hint.get_subtitle() or ""),
                                           toast(b, tr("Commande copiée"))))
        self.command_hint.add_suffix(copy)
        self.scope_group.add(self.command_hint)
        page.add(self.scope_group)

        box = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER, margin_top=6)
        self.start_button = Gtk.Button(label=tr("Démarrer"), css_classes=["pill", "suggested-action"])
        self.start_button.connect("clicked", lambda *_: self.win.service_action(self.name, "start"))
        self.stop_button = Gtk.Button(label=tr("Arrêter"), css_classes=["pill"])
        self.stop_button.connect("clicked", lambda *_: self.win.service_action(self.name, "stop"))
        self.restart_button = Gtk.Button(label=tr("Redémarrer"), css_classes=["pill"])
        self.restart_button.connect("clicked", lambda *_: self.win.service_action(self.name, "restart"))
        self.unmask_button = Gtk.Button(label=tr("Démasquer"), css_classes=["pill", "suggested-action"])
        self.unmask_button.connect("clicked", lambda *_: self.win.service_mask(self.name, False))
        self.mask_button = Gtk.Button(label=tr("Masquer…"), css_classes=["pill", "destructive-action"],
                                      tooltip_text=tr("Empêcher tout démarrage, même à la demande d'un autre programme"))
        self.mask_button.connect("clicked", lambda *_: self.win.service_mask(self.name, True))
        for b in (self.start_button, self.stop_button, self.restart_button, self.unmask_button, self.mask_button):
            box.append(b)
        actions = Adw.PreferencesGroup()
        actions.add(box)
        page.add(actions)

        info = Adw.PreferencesGroup()
        self.command_row = Adw.ActionRow(subtitle_selectable=True)
        self.command_row.set_use_markup(False)
        self.command_row.set_title(tr("Commande"))
        info.add(self.command_row)
        self.file_row = Adw.ActionRow(subtitle_selectable=True)
        self.file_row.set_use_markup(False)
        self.file_row.set_title(tr("Fichier"))
        info.add(self.file_row)
        page.add(info)

        log = Adw.PreferencesGroup(title=tr("Journal"), description=tr("Dernières lignes"))
        self.log = Gtk.TextView(editable=False, cursor_visible=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                top_margin=10, bottom_margin=10, left_margin=12, right_margin=12)
        self.log.add_css_class("card")
        scroll = Gtk.ScrolledWindow(child=self.log, min_content_height=200, max_content_height=360,
                                    propagate_natural_height=True)
        log.add(scroll)
        page.add(log)
        view.set_content(page)
        self.set_child(view)
        self._quiet = False
        self.update()
        self.reload()

    def service(self) -> Optional[sv.Service]:
        return self.win.find_service(self.name)

    def update(self):
        s = self.service() or sv.Service(self.name)
        self.set_title(shown(s.title))
        self.heading.set_label(shown(s.title))
        if s.personal_masked and not s.global_masked:
            self.sub.set_label(tr("Masqué pour vous : ce service ne peut pas démarrer dans votre session, ni à "
                                  "l'ouverture, ni à la demande d'un autre programme"))
        elif s.masked:
            self.sub.set_label(tr("Masqué : ce service ne peut pas démarrer, ni à l'ouverture de session, ni à la "
                                  "demande d'un autre programme"))
        else:
            self.sub.set_label(shown(tr("Service essentiel de la session : lecture seule") if s.locked else s.name))
        self._sync_scope(s)
        self._quiet = True
        self.enabled_row.set_active(s.enabled)
        self._quiet = False
        self.enabled_row.set_sensitive(s.togglable and not s.locked and not s.masked and not s.global_enabled)
        if s.file_state == "static":
            self.enabled_row.set_subtitle(tr("Lancé à la demande par un autre programme"))
        elif not s.togglable:
            self.enabled_row.set_subtitle(shown(s.file_state))
        else:
            self.enabled_row.set_subtitle("")
        self.state_row.set_subtitle(shown(state_text(s) or tr("inconnu")) + (f" ({s.sub})" if s.sub and s.sub != s.active else ""))
        if s.failed:
            self.state_row.add_css_class("error")
        else:
            self.state_row.remove_css_class("error")
        editable = not s.locked and not s.masked
        self.start_button.set_visible(editable and not s.running)
        self.stop_button.set_visible(editable and s.running)
        self.restart_button.set_visible(editable and s.running)
        # masqué pour tous seulement : « Démasquer » (pour vous) ne changerait rien → commande à taper
        self.unmask_button.set_visible(s.masked and (s.personal_masked or not s.global_masked))
        self.mask_button.set_visible(not s.masked and not s.locked)

    def _sync_scope(self, s: sv.Service):
        if s.global_masked:
            self.scope_row.set_title(tr("Masqué pour tous les utilisateurs"))
            self.scope_row.set_subtitle(
                tr("Réglage fait avec les droits d'administrateur (« systemctl --global mask »), sans doute avant "
                   "l'installation d'Éos. Il passe avant vos réglages : les commandes « systemctl --user », et donc "
                   "Éos, n'y peuvent rien. Pour le démasquer :")
                + ("\n" + tr("Il est aussi masqué pour vous seul : « Démasquer » ci-dessous retire ce masque-là.")
                   if s.personal_masked else ""))
            self.command_hint.set_subtitle(sv.global_command("unmask", s.name))
            self.command_hint.set_visible(True)
            self.scope_group.set_visible(True)
        elif s.global_enabled and not s.personal_masked:
            self.scope_row.set_title(tr("Démarré pour tous les utilisateurs"))
            self.scope_row.set_subtitle(
                tr("Réglage fait avec les droits d'administrateur (« systemctl --global enable ») : le couper pour "
                   "vous seul ne change rien. Pour l'empêcher de démarrer pour vous, utilisez « Masquer… » ; pour "
                   "tout le monde :"))
            self.command_hint.set_subtitle(sv.global_command("disable", s.name))
            self.command_hint.set_visible(True)
            self.scope_group.set_visible(True)
        elif s.personal_masked:
            # retour d'un utilisateur : « masqué » ne disait pas si c'était pour lui seul ou pour tout le monde
            self.scope_row.set_title(tr("Masqué pour vous seulement"))
            self.scope_row.set_subtitle(
                tr("Les autres utilisateurs de cet ordinateur ne sont pas concernés : pour eux, ce service garde ses "
                   "réglages.")
                + "\n" + (tr("Il est activé pour tous les utilisateurs : il démarre à l'ouverture de leur session.")
                          if s.global_enabled else
                          tr("Il n'est pas activé pour tous : il démarre pour un autre utilisateur seulement si "
                             "celui-ci l'a activé, ou à la demande d'un programme.")))
            self.command_hint.set_visible(False)
            self.scope_group.set_visible(True)
        else:
            self.scope_group.set_visible(False)

    def reload(self):
        """Détails et journal relus dans un fil."""
        name = self.name
        run_bg(lambda: (sv.details(name), sv.journal(name)), self._loaded)

    def _loaded(self, res, err):
        if err is not None or res is None:
            return
        d, log = res
        self.command_row.set_subtitle(shown(d.command) or "—")
        self.file_row.set_subtitle(shown(d.path) or "—")
        self.log.get_buffer().set_text(shown(log) if log else (tr("Journal vide") if log is not None
                                                               else tr("Journal illisible")))

    def _toggled(self, row, *_):
        if not self._quiet:
            self.win.service_enable(self.name, row.get_active())


# ------------------------------------------------------------------ actions (mélangées à MainWindow)

class ServicesMixin:
    """Ce que la fenêtre principale sait faire des services."""

    def init_services(self):
        self.services: list[sv.Service] = []
        self._services_seq = 0
        self._services_mon = None
        folder = GLib.build_filenamev([GLib.get_user_config_dir(), "systemd", "user"])
        try:
            from gi.repository import Gio
            self._services_mon = Gio.File.new_for_path(folder).monitor_directory(Gio.FileMonitorFlags.NONE, None)
            self._services_mon.connect("changed", lambda *_: self.refresh_services())
        except GLib.Error:
            self._services_mon = None

    def services_on(self) -> bool:
        return features.enabled("user_services") and not features.blocked("user_services")

    def refresh_services(self):
        """Liste relue dans un fil ; la plus récente demande gagne."""
        if not self.services_on():
            self.services = []
            self.list_page.fill_services([])
            return
        self._services_seq += 1
        seq = self._services_seq

        def done(res, err):
            if seq != self._services_seq:
                return
            self.services = res or []
            self.list_page.fill_services(self.services)
            page = self.nav.get_visible_page()
            if isinstance(page, ServicePage):
                page.update()
        run_bg(sv.scan, done)

    def find_service(self, name: str) -> Optional[sv.Service]:
        return next((s for s in self.services if s.name == name), None)

    def open_service(self, name: str):
        if self.find_service(name) is not None:
            self.nav.push(ServicePage(self, name))

    def _after(self, name: str, text: str, undo: Optional[Callable] = None):
        def done(_res, err):
            self.refresh_services()
            page = self.nav.get_visible_page()
            if isinstance(page, ServicePage):
                page.reload()
            if err is not None:
                alert(self, tr("« {name} »").format(name=shown(name)), shown(_error_text(err)))
                return
            toast(self, text, tr("Annuler") if undo else "", undo)
        return done

    def service_enable(self, name: str, on: bool):
        s = self.find_service(name)
        if s is None:                   # pas de comparaison à s.enabled : la liste peut être en retard (« Annuler »)
            return
        title = s.title
        undo = lambda: self.service_enable(name, not on)        # noqa: E731
        text = (tr("« {name} » démarrera à l'ouverture de session") if on
                else tr("« {name} » ne démarrera plus à l'ouverture de session")).format(name=shown(title))
        run_bg(lambda: sv.set_enabled(s, on), self._after(name, text, undo))

    def service_mask(self, name: str, on: bool, confirmed: bool = False):
        """Masquer (confirmé d'abord ; jamais un essentiel) / démasquer (toujours), avec « Annuler »."""
        s = self.find_service(name) or sv.Service(name)
        title = s.title
        if on and not confirmed:
            def answer(r):
                if r == "mask":
                    self.service_mask(name, True, confirmed=True)
            alert(self, tr("Masquer « {name} » ?").format(name=shown(title)),
                  tr("Il est arrêté et ne pourra plus démarrer du tout, même si un autre programme le demande, "
                     "jusqu'à ce que vous le démasquiez."),
                  responses=(("cancel", tr("Annuler")), ("mask", tr("Masquer"))), default="cancel",
                  destructive="mask", callback=answer)
            return
        text = (tr("« {name} » masqué") if on else tr("« {name} » démasqué")).format(name=shown(title))
        if on:
            undo = lambda: self.service_mask(name, False)                       # noqa: E731
        else:                       # un essentiel démasqué n'est jamais remasqué par Éos
            undo = None if s.locked else (lambda: self.service_mask(name, True, confirmed=True))
        run_bg(lambda: (sv.mask if on else sv.unmask)(s), self._after(name, text, undo))

    def service_action(self, name: str, action: str):
        s = self.find_service(name) or sv.Service(name)
        title = s.title
        fn = {"start": sv.start, "stop": sv.stop, "restart": sv.restart}[action]
        text = {"start": tr("« {name} » démarré"), "stop": tr("« {name} » arrêté"),
                "restart": tr("« {name} » redémarré")}[action].format(name=shown(title))
        undo = {"start": lambda: self.service_action(name, "stop"),
                "stop": lambda: self.service_action(name, "start")}.get(action)
        run_bg(lambda: fn(s), self._after(name, text, undo))

    def stop_services(self):
        if self._services_mon is not None:
            self._services_mon.cancel()
            self._services_mon = None


def hidden_text(n: int) -> str:
    return ntr("{n} service essentiel de la session", "{n} services essentiels de la session", n).format(n=n)


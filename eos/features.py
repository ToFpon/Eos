"""Fonctionnalités facultatives d'Éos, toutes désactivables sans redémarrage.

Chaque fonctionnalité se consulte au moment de l'usage (enabled(id)), jamais à l'import :
Préférences → Fonctionnalités l'active ou la coupe tout de suite. (Repris de Sirène.)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from .i18n import tr
from .settings import settings


@dataclass(frozen=True)
class Feature:
    id: str
    title: str
    description: str
    icon: str
    default: bool = True
    available: Optional[Callable[[], bool]] = None    # composant indispensable présent ? (sinon grisée)
    missing: str = ""                                 # ce qu'il faut installer


def _systemd() -> bool:
    from .backend.services import available
    return available()


FEATURES = [
    Feature("system_entries", tr("Programmes du système"),
            tr("Montrer aussi les programmes lancés pour tout le monde (/etc/xdg/autostart) : les couper ou les "
               "modifier en fait une copie personnelle, sans droits d'administrateur"),
            "computer-symbolic"),
    Feature("user_services", tr("Services de session"),
            tr("Pour les utilisateurs avertis : les services systemd de votre session (systemctl --user), à "
               "activer, démarrer ou arrêter, avec leur journal ; les services essentiels restent en lecture seule"),
            "system-run-symbolic", default=False, available=_systemd,
            missing=tr("Demande systemd (systemctl)")),
    Feature("run_now", tr("Lancer maintenant"),
            tr("Un bouton dans la page d'un programme pour l'essayer tout de suite, sans fermer la session"),
            "media-playback-start-symbolic"),
]

BY_ID = {f.id: f for f in FEATURES}


def enabled(fid: str) -> bool:
    f = BY_ID.get(fid)
    if f is None:
        return False
    value = settings["features"].get(fid, f.default)
    return value if isinstance(value, bool) else f.default     # « "no" » écrit à la main ne vaut pas vrai


def blocked(fid: str) -> bool:
    f = BY_ID.get(fid)
    return f is not None and f.available is not None and not f.available()


def set_enabled(fid: str, value: bool):
    feats = dict(settings["features"])
    feats[fid] = bool(value)
    settings["features"] = feats

"""Verrou d'instance : une seule dictée à la fois.

Deux dictées simultanées écriraient deux fois le même texte et mélangeraient les
frappes. Le verrou est un `flock` sur un fichier d'état : il est propre au noyau,
donc libéré automatiquement si le processus meurt, sans fichier périmé à
nettoyer. Si le verrou lui-même est indisponible (système de fichiers exotique),
on continue : mieux vaut dicter que bloquer sur un détail.
"""

from __future__ import annotations

import fcntl
import os
from pathlib import Path

from . import paths

#: Message renvoyé quand une dictée est déjà en cours.
BUSY = "une dictée est déjà en cours"


def lock_path() -> Path:
    """Fichier de verrou, dans l'état de l'utilisateur."""
    return paths.state_dir() / "dictation.lock"


def busy_message() -> str:
    """Message affiché à l'utilisateur quand le verrou est déjà pris."""
    return f"{BUSY} : laissez-la se terminer (silence, ou Échap)"


class DictationLock:
    """Verrou exclusif non bloquant, à utiliser comme contexte."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or lock_path()
        self._fd = -1
        self.ok = False
        self.detail = ""

    def acquire(self) -> bool:
        """Prend le verrou ; renvoie False si une dictée tourne déjà."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        except OSError as error:  # noqa: BLE001 - on ne bloque pas la dictée
            self.ok, self.detail = True, f"verrou indisponible ({error}) : on continue"
            return True
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            self.ok, self.detail = False, busy_message()
            return False
        try:
            os.ftruncate(fd, 0)
            os.write(fd, str(os.getpid()).encode("utf-8"))
        except OSError:
            pass
        self._fd = fd
        self.ok, self.detail = True, "verrou pris"
        return True

    def release(self) -> None:
        """Rend le verrou (sans supprimer le fichier : `flock` suffit)."""
        if self._fd < 0:
            return
        try:
            fcntl.flock(self._fd, fcntl.LOCK_UN)
        finally:
            os.close(self._fd)
            self._fd = -1
            self.ok = False

    def __enter__(self) -> "DictationLock":
        self.acquire()
        return self

    def __exit__(self, *_exc) -> None:
        self.release()

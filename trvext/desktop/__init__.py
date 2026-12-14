"""Desktop alerts: flash the Habbo window and play a sound.

The work that depends on the operating system lives in one backend per
system, ``_linux`` (X11) and ``_windows``, which offer the same functions:
``find_habbo_window``, ``flash_window``, ``is_window_focused`` and
``play_sound``, plus ``ERRORS`` (what those may raise) and
``DEFAULT_SOUND``. The backend is chosen once, at import time.
"""

import sys
import threading
import time
from pathlib import Path

from trvext.console import Tag, log

if sys.platform == "win32":
    from trvext.desktop import _windows as _backend
else:
    from trvext.desktop import _linux as _backend

#: Sound played on alerts on this system unless the settings say otherwise.
DEFAULT_SOUND: Path = _backend.DEFAULT_SOUND


class DesktopAlerter:
    """Flashes the Habbo window and rings while it is not focused.

    Only one ringing loop runs at a time: alerts raised while it rings only
    flash the window again.

    Args:
        sound: Sound to play, or ``None`` to only flash the window.
        interval: Pause, in seconds, between repetitions of the sound.
    """

    def __init__(self, sound: Path | None, interval: float) -> None:
        """Configure the alert sound and its repetition interval."""
        self._sound = sound
        self._interval = interval
        self._ringing = threading.Lock()

    def alert(self) -> None:
        """Start an alert in the background and return immediately.

        Packet handlers hold their packet until they return, and the
        desktop tools take from milliseconds to seconds, so the work runs on
        a separate thread.
        """
        threading.Thread(target=self._run_alert, daemon=True).start()

    def _run_alert(self) -> None:
        """Flash the window, then ring while it is not focused.

        Nothing rings if the user is already looking at the Habbo window.
        """
        window_id = self._flash_habbo_window()
        sound = self._sound
        if sound is None or not self._ringing.acquire(blocking=False):
            return
        try:
            # Check before every ring, the first one included.
            while self._should_ring(window_id) and self._play(sound):
                time.sleep(self._interval)
        finally:
            self._ringing.release()

    @staticmethod
    def _flash_habbo_window() -> "_backend.WindowId | None":
        """Flash the intercepted client's window.

        Returns:
            The window id, or ``None`` if it was not found or the tools
            failed (a warning is logged in both cases).
        """
        try:
            window_id = _backend.find_habbo_window()
            if window_id is None:
                log(Tag.WARNING, "Janela do Habbo conectada ao G-Earth não encontrada")
                return None
            _backend.flash_window(window_id)
            return window_id
        except _backend.ERRORS as error:
            log(Tag.WARNING, f"Não foi possível piscar a janela do Habbo: {error}")
            return None

    @staticmethod
    def _play(sound: Path) -> bool:
        """Play the alert sound once and wait for it.

        Returns:
            True if it played; False if it failed (a warning is logged).
        """
        try:
            _backend.play_sound(sound)
            return True
        except _backend.ERRORS as error:
            log(Tag.WARNING, f"Não foi possível tocar o som: {error}")
            return False

    @staticmethod
    def _should_ring(window_id: "_backend.WindowId | None") -> bool:
        """Decide whether the sound should play (again).

        Stops whenever the answer is uncertain (unknown window, tool error,
        window closed or client disconnected) so it never rings forever.

        Args:
            window_id: Window flashed by the current alert.

        Returns:
            True while the window still exists and is not focused.
        """
        if window_id is None:
            return False
        try:
            return (
                _backend.find_habbo_window() == window_id
                and not _backend.is_window_focused(window_id)
            )
        except (*_backend.ERRORS, ValueError):
            return False

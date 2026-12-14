"""Desktop alerts: flash the Habbo window and play a sound (Linux/X11).

Relies on the ``ss``, ``wmctrl``, ``xprop`` and ``paplay`` command-line
tools, and must run as the desktop user, not as root, to reach the user's
windows and audio session.
"""

import subprocess
import threading
import time
from pathlib import Path

from trvext.console import Tag, log

#: Errors raised when one of the command-line tools is missing or fails.
_TOOL_ERRORS = (OSError, subprocess.CalledProcessError)


def _run(*command: str) -> str:
    """Run a command and return its standard output.

    Args:
        *command: Program and arguments.

    Returns:
        The captured standard output.

    Raises:
        OSError: If the program cannot be started.
        subprocess.CalledProcessError: If it exits with a non-zero status.
    """
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout


def intercepted_client_pids() -> set[int]:
    """Find the Habbo clients connected through G-Earth.

    A client intercepted by G-Earth talks to it on the local machine, while
    a client opened without G-Earth connects straight to the hotel. This is
    how the right window is told apart when several clients are open.

    Returns:
        Process ids of Habbo clients with a connection to ``127.0.0.0/8``.

    Raises:
        OSError: If ``ss`` cannot be started.
        subprocess.CalledProcessError: If ``ss`` fails.
    """
    pids = set()
    for line in _run("ss", "-tnpH", "state", "established").splitlines():
        # Columns: Recv-Q Send-Q Local Peer users:(("Habbo",pid=123,fd=20))
        columns = line.split()
        if len(columns) < 5 or not columns[3].startswith("127."):
            continue
        if '"Habbo"' in columns[4]:
            pids.add(int(columns[4].split("pid=")[1].split(",")[0]))
    return pids


def find_habbo_window() -> str | None:
    """Find the window of the Habbo client intercepted by G-Earth.

    Returns:
        The X11 window id as printed by ``wmctrl`` (e.g. ``0x06000003``),
        or ``None`` if no such window exists.

    Raises:
        OSError: If ``ss`` or ``wmctrl`` cannot be started.
        subprocess.CalledProcessError: If either of them fails.
    """
    pids = intercepted_client_pids()
    for line in _run("wmctrl", "-lp").splitlines():
        # Columns: window_id desktop pid host title...
        columns = line.split(maxsplit=3)
        if len(columns) >= 3 and columns[2].isdigit() and int(columns[2]) in pids:
            return columns[0]
    return None


def flash_window(window_id: str) -> None:
    """Make a window's taskbar entry flash until the window gets focus.

    The "demands attention" flag is removed and set again: if it were still
    set from a previous alert, setting it once more would not flash.

    Args:
        window_id: X11 window id.

    Raises:
        OSError: If ``wmctrl`` cannot be started.
        subprocess.CalledProcessError: If ``wmctrl`` fails.
    """
    for action in ("remove", "add"):
        _run("wmctrl", "-i", "-r", window_id, "-b", f"{action},demands_attention")


def is_window_focused(window_id: str) -> bool:
    """Check whether a window is the active one.

    ``wmctrl`` prints ids zero-padded (``0x06000003``) and ``xprop`` does
    not (``0x6000003``), so the ids are compared as numbers.

    Args:
        window_id: X11 window id.

    Returns:
        True if the window currently has focus.

    Raises:
        OSError: If ``xprop`` cannot be started.
        subprocess.CalledProcessError: If ``xprop`` fails.
        ValueError: If the output of ``xprop`` cannot be parsed.
    """
    # Output: _NET_ACTIVE_WINDOW(WINDOW): window id # 0x520157a
    output = _run("xprop", "-root", "_NET_ACTIVE_WINDOW")
    return int(output.rsplit("#", 1)[-1].strip(), 16) == int(window_id, 16)


def play_sound(path: Path) -> bool:
    """Play a sound file through the session's audio server and wait for it.

    Args:
        path: Sound file to play.

    Returns:
        True if the sound played; False if it failed (a warning is logged).
    """
    try:
        _run("paplay", str(path))
        return True
    except _TOOL_ERRORS as error:
        log(Tag.WARNING, f"Não foi possível tocar o som: {error}")
        return False


class DesktopAlerter:
    """Flashes the Habbo window and rings until the user opens it.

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
        """Flash the window, then ring until it is focused."""
        window_id = self._flash_habbo_window()
        if self._sound is None or not self._ringing.acquire(blocking=False):
            return
        try:
            # Ring at least once, even if the window is already focused.
            while play_sound(self._sound) and self._should_keep_ringing(window_id):
                time.sleep(self._interval)
        finally:
            self._ringing.release()

    @staticmethod
    def _flash_habbo_window() -> str | None:
        """Flash the intercepted client's window.

        Returns:
            The window id, or ``None`` if it was not found or the tools
            failed (a warning is logged in both cases).
        """
        try:
            window_id = find_habbo_window()
            if window_id is None:
                log(Tag.WARNING, "Janela do Habbo conectada ao G-Earth não encontrada")
                return None
            flash_window(window_id)
            return window_id
        except _TOOL_ERRORS as error:
            log(Tag.WARNING, f"Não foi possível piscar a janela do Habbo: {error}")
            return None

    @staticmethod
    def _should_keep_ringing(window_id: str | None) -> bool:
        """Decide whether the sound should play again.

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
            return find_habbo_window() == window_id and not is_window_focused(window_id)
        except (*_TOOL_ERRORS, ValueError):
            return False

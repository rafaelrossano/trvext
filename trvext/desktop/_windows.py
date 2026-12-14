"""Windows backend for desktop alerts.

Uses only the standard library: ``netstat`` to find the client connected to
G-Earth, the Win32 API through :mod:`ctypes` to find, flash and inspect its
window, and :mod:`winsound` to play the alert (WAV files only).
"""

import sys

# Tells type checkers to skip this module on other systems.
assert sys.platform == "win32", "backend only for Windows"

import ctypes  # noqa: E402
import os  # noqa: E402
import subprocess  # noqa: E402
import winsound  # noqa: E402
from ctypes import wintypes  # noqa: E402
from pathlib import Path, PureWindowsPath  # noqa: E402

#: Win32 window handle (``HWND``) as an integer.
WindowId = int

#: Errors raised when ``netstat``, the Win32 API or ``winsound`` fail.
ERRORS: tuple[type[Exception], ...] = (
    OSError,
    subprocess.CalledProcessError,
    RuntimeError,
)

#: Sound played on alerts unless the settings say otherwise.
DEFAULT_SOUND = (
    Path(os.environ.get("SystemRoot", r"C:\Windows"))
    / "Media"
    / "Windows Notify System Generic.wav"
)

#: Executable name of the Habbo client, without ``.exe``, in lower case.
_CLIENT_NAME = "habbo"

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_FLASHW_STOP = 0x0
_FLASHW_TRAY = 0x2
_FLASHW_TIMERNOFG = 0xC  #: Flash until the window comes to the foreground.

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class _FLASHWINFO(ctypes.Structure):
    """Argument of ``FlashWindowEx``."""

    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("hwnd", wintypes.HWND),
        ("dwFlags", wintypes.DWORD),
        ("uCount", wintypes.UINT),
        ("dwTimeout", wintypes.DWORD),
    ]


# Explicit signatures: without them ctypes passes and returns C ints, which
# truncates handles on 64-bit Windows.
_user32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
_user32.EnumWindows.restype = wintypes.BOOL
_user32.GetWindowThreadProcessId.argtypes = [
    wintypes.HWND,
    ctypes.POINTER(wintypes.DWORD),
]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD
_user32.IsWindowVisible.argtypes = [wintypes.HWND]
_user32.IsWindowVisible.restype = wintypes.BOOL
_user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
_user32.GetWindowTextLengthW.restype = ctypes.c_int
_user32.GetForegroundWindow.argtypes = []
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.IsWindow.argtypes = [wintypes.HWND]
_user32.IsWindow.restype = wintypes.BOOL
_user32.FlashWindowEx.argtypes = [ctypes.POINTER(_FLASHWINFO)]
_user32.FlashWindowEx.restype = wintypes.BOOL
_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
_kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL


def _loopback_peer_pids() -> set[int]:
    """Find processes with a TCP connection to an address in ``127.0.0.0/8``.

    Only addresses and the PID column are read, never the state column,
    whose text is translated to the system language.

    Returns:
        Process ids owning such a connection.

    Raises:
        OSError: If ``netstat`` cannot be started.
        subprocess.CalledProcessError: If ``netstat`` fails.
    """
    output = subprocess.run(
        ["netstat", "-ano", "-p", "TCP"],
        capture_output=True,
        text=True,
        errors="replace",
        check=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ).stdout
    pids = set()
    for line in output.splitlines():
        # Columns: TCP local_address foreign_address state pid
        columns = line.split()
        if len(columns) != 5 or columns[0] != "TCP" or not columns[4].isdigit():
            continue
        foreign = columns[2]
        # Listening sockets have the foreign address "0.0.0.0:0".
        if foreign.startswith("127.") and not foreign.endswith(":0"):
            pids.add(int(columns[4]))
    return pids


def _process_name(pid: int) -> str | None:
    """Return a process's executable name, e.g. ``Habbo.exe``.

    Args:
        pid: Process id.

    Returns:
        The file name, or ``None`` if the process cannot be queried (it has
        exited, or belongs to another user or to the system).
    """
    handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        size = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not _kernel32.QueryFullProcessImageNameW(
            handle, 0, buffer, ctypes.byref(size)
        ):
            return None
        return PureWindowsPath(buffer.value).name
    finally:
        _kernel32.CloseHandle(handle)


def intercepted_client_pids() -> set[int]:
    """Find the Habbo clients connected through G-Earth.

    A client intercepted by G-Earth talks to it on the local machine, while
    a client opened without G-Earth connects straight to the hotel. G-Earth
    itself also has local connections, so the processes are filtered by
    executable name.

    Returns:
        Process ids of Habbo clients with a connection to ``127.0.0.0/8``.

    Raises:
        OSError: If ``netstat`` cannot be started.
        subprocess.CalledProcessError: If ``netstat`` fails.
    """
    pids = set()
    for pid in _loopback_peer_pids():
        name = _process_name(pid)
        if name is not None and PureWindowsPath(name).stem.lower() == _CLIENT_NAME:
            pids.add(pid)
    return pids


def find_habbo_window() -> WindowId | None:
    """Find the window of the Habbo client intercepted by G-Earth.

    Only visible windows with a title are considered, which skips the
    hidden helper windows many programs create.

    Returns:
        The window handle, or ``None`` if no such window exists.

    Raises:
        OSError: If ``netstat`` cannot be started.
        subprocess.CalledProcessError: If ``netstat`` fails.
    """
    pids = intercepted_client_pids()
    if not pids:
        return None
    found: list[int] = []

    @_WNDENUMPROC
    def visit(hwnd: int | None, _lparam: int) -> bool:
        # Exceptions cannot cross back into Windows: keep this trivial.
        pid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if (
            hwnd
            and pid.value in pids
            and _user32.IsWindowVisible(hwnd)
            and _user32.GetWindowTextLengthW(hwnd) > 0
        ):
            found.append(hwnd)
            return False  # Stop enumerating.
        return True

    _user32.EnumWindows(visit, 0)
    return found[0] if found else None


def flash_window(window_id: WindowId) -> None:
    """Make a window's taskbar button flash until the window gets focus.

    Any flashing left over from a previous alert is stopped first, so that
    the new alert flashes again.

    Args:
        window_id: Window handle.

    Raises:
        OSError: If the handle no longer names a window.
    """
    if not _user32.IsWindow(window_id):
        raise OSError(f"janela {window_id:#x} não existe mais")
    for flags in (_FLASHW_STOP, _FLASHW_TRAY | _FLASHW_TIMERNOFG):
        info = _FLASHWINFO(ctypes.sizeof(_FLASHWINFO), window_id, flags, 0, 0)
        _user32.FlashWindowEx(ctypes.byref(info))


def is_window_focused(window_id: WindowId) -> bool:
    """Check whether a window is the foreground (active) one.

    Args:
        window_id: Window handle.

    Returns:
        True if the window currently has focus.
    """
    return _user32.GetForegroundWindow() == window_id


def play_sound(path: Path) -> None:
    """Play a WAV file and wait for it to finish.

    Args:
        path: Sound file to play.

    Raises:
        RuntimeError: If the file is missing or cannot be played.
    """
    # SND_NODEFAULT: fail instead of playing the system's default beep.
    winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_NODEFAULT)

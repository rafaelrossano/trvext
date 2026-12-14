"""Coloured, timestamped log lines for the terminal."""

import sys
from datetime import datetime
from enum import StrEnum


class Tag(StrEnum):
    """Label shown in brackets at the start of each log line."""

    INFO = "INFO"
    JOINED = "ENTROU"
    LEFT = "SAIU"
    ROOM = "QUARTO"
    WAVE = "EXPR"
    MOTTO = "MOTTO"
    WARNING = "AVISO"
    WHISPER = "WHISPER"
    BEHIND = "ATRAS"


_COLORS = {
    Tag.INFO: "\033[36m",  # cyan
    Tag.JOINED: "\033[32m",  # green
    Tag.LEFT: "\033[31m",  # red
    Tag.ROOM: "\033[35m",  # magenta
    Tag.WAVE: "\033[33m",  # yellow
    Tag.MOTTO: "\033[34m",  # blue
    Tag.WARNING: "\033[91m",  # light red
    Tag.WHISPER: "\033[95m",  # pink
    Tag.BEHIND: "\033[93m",  # light yellow
}
_RESET = "\033[0m"
_TAG_WIDTH = 9


def _enable_windows_colors() -> bool:
    """Make the Windows console interpret ANSI colour codes.

    Windows Terminal does so already; the classic console (``conhost``)
    needs virtual terminal processing turned on for its output handle.

    Returns:
        True if the console now understands the codes.
    """
    if sys.platform != "win32":  # Also tells type checkers what follows.
        return False
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetStdHandle.argtypes = [wintypes.DWORD]
    kernel32.GetStdHandle.restype = wintypes.HANDLE
    kernel32.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetConsoleMode.restype = wintypes.BOOL
    kernel32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.SetConsoleMode.restype = wintypes.BOOL

    std_output_handle = wintypes.DWORD(-11).value
    enable_virtual_terminal_processing = 0x0004
    handle = kernel32.GetStdHandle(std_output_handle)
    mode = wintypes.DWORD()
    if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
        return False
    return bool(
        kernel32.SetConsoleMode(handle, mode.value | enable_virtual_terminal_processing)
    )


#: Colours are used only when stdout is a terminal that understands them, so
#: that redirected output (e.g. to a file) stays free of escape codes.
_USE_COLORS = sys.stdout.isatty() and (
    sys.platform != "win32" or _enable_windows_colors()
)


def log(tag: Tag, message: str) -> None:
    """Print a line formatted as ``HH:MM:SS [TAG] message``.

    Args:
        tag: Category of the event, shown in brackets.
        message: Text of the log line.
    """
    timestamp = datetime.now().strftime("%H:%M:%S")
    label = f"[{tag}]".ljust(_TAG_WIDTH)
    if _USE_COLORS:
        label = f"{_COLORS.get(tag, '')}{label}{_RESET}"
    print(f"{timestamp} {label} {message}", flush=True)

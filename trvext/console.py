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


def log(tag: Tag, message: str) -> None:
    """Print a line formatted as ``HH:MM:SS [TAG] message``.

    Colours are used only when stdout is a terminal, so that redirected
    output (e.g. to a file) stays free of escape codes.

    Args:
        tag: Category of the event, shown in brackets.
        message: Text of the log line.
    """
    timestamp = datetime.now().strftime("%H:%M:%S")
    label = f"[{tag}]".ljust(_TAG_WIDTH)
    if sys.stdout.isatty():
        label = f"{_COLORS.get(tag, '')}{label}{_RESET}"
    print(f"{timestamp} {label} {message}", flush=True)

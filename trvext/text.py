"""Helpers for text carried by packets."""

import threading


def decode_text(raw: str) -> str:
    """Fix the encoding of a string read from a packet.

    g_python decodes packet strings as ISO-8859-1, but the hotel sends
    UTF-8, so without this fix "olá" would read as "olÃ¡".

    Args:
        raw: String as returned by ``HPacket.read_string``.

    Returns:
        The correctly decoded text. Invalid sequences are replaced with
        U+FFFD instead of raising.
    """
    return raw.encode("iso-8859-1").decode("utf-8", errors="replace")


class PendingTexts:
    """Texts that were just sent and whose server echo is expected.

    The hotel echoes the user's own messages back as incoming packets with
    the same text. Remembering what was sent lets the extension recognise
    those echoes. Each text is consumed by the first matching echo.

    Thread-safe: G-Earth handlers may run on different threads.

    Args:
        limit: Maximum number of texts kept. Older ones are dropped, so
            texts that never get an echo (e.g. hotel commands) cannot make
            the list grow forever.
    """

    def __init__(self, limit: int = 50) -> None:
        """Create an empty collection that keeps at most ``limit`` texts."""
        self._texts: list[str] = []
        self._lock = threading.Lock()
        self._limit = limit

    def add(self, text: str) -> None:
        """Remember a text whose echo is expected.

        Args:
            text: The text that was sent.
        """
        with self._lock:
            self._texts.append(text)
            del self._texts[: -self._limit]

    def consume(self, text: str) -> bool:
        """Check whether a text was pending, forgetting it if so.

        Args:
            text: Text of an incoming packet.

        Returns:
            True if the text was pending (so the packet is an echo).
        """
        with self._lock:
            if text in self._texts:
                self._texts.remove(text)
                return True
            return False

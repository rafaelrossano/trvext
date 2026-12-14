"""In-game notices (local whispers) and desktop alerts."""

from typing import Protocol

from g_python.hpacket import HPacket

from trvext.config import NOTICE_WHISPER_BUBBLE, NOTICE_WHISPER_INDEX, Packets
from trvext.text import PendingTexts


class PacketSender(Protocol):
    """The part of ``g_python.gextension.Extension`` used to send packets."""

    def send_to_client(self, packet: HPacket) -> None:
        """Send a packet to the game client."""

    def send_to_server(self, packet: HPacket) -> None:
        """Send a packet to the hotel server."""


class Alerter(Protocol):
    """Something that draws the user's attention, e.g. ``DesktopAlerter``."""

    def alert(self) -> None:
        """Raise an alert without blocking the caller."""


class Notifier:
    """Shows notices to the user in game and on the desktop.

    Notices are whispers injected into the user's own client: only the user
    sees them and nothing reaches the server.

    Args:
        sender: Used to inject the notice whispers into the client.
        alerter: Used for desktop alerts.

    Attributes:
        own_whispers: Whispers sent by the user or by this notifier, whose
            echoes must not be mistaken for someone whispering to the user.
    """

    def __init__(self, sender: PacketSender, alerter: Alerter) -> None:
        """Store the packet sender and the desktop alerter."""
        self._sender = sender
        self._alerter = alerter
        self.own_whispers = PendingTexts()

    def whisper(self, text: str) -> None:
        """Show a whisper in the user's client only.

        Args:
            text: Notice text.
        """
        self.own_whispers.add(text)
        self._sender.send_to_client(
            HPacket(
                Packets.WHISPER,
                NOTICE_WHISPER_INDEX,
                text,
                0,
                NOTICE_WHISPER_BUBBLE,
                0,
                -1,
                NOTICE_WHISPER_INDEX,
                -1,
            )
        )

    def alert(self) -> None:
        """Raise a desktop alert (window flash and sound)."""
        self._alerter.alert()

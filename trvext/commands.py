"""Chat commands that turn alerts on and off.

Commands are typed in chat, shout or whisper. They are executed locally and
never reach the server.
"""

from enum import StrEnum

from trvext.console import Tag, log
from trvext.notifier import Notifier


class Alert(StrEnum):
    """Alert kinds. Each value is also the name of its chat command."""

    WAVE = "aceno"  #: A player with the motto filter waved.
    WHISPER = "sussurro"  #: Someone whispered to the user.
    SPEECH = "fala"  #: Someone spoke right behind the user.


#: Command that shows the state of every alert.
STATUS_COMMAND = ":status"


class AlertToggles:
    """Which alerts are enabled. Every alert starts enabled."""

    def __init__(self) -> None:
        """Enable every alert."""
        self._enabled = {alert: True for alert in Alert}

    def is_enabled(self, alert: Alert) -> bool:
        """Check whether an alert is enabled.

        Args:
            alert: Alert to check.

        Returns:
            True if the alert is enabled.
        """
        return self._enabled[alert]

    def toggle(self, alert: Alert) -> bool:
        """Enable a disabled alert or disable an enabled one.

        Args:
            alert: Alert to toggle.

        Returns:
            The new state: True if the alert is now enabled.
        """
        self._enabled[alert] = not self._enabled[alert]
        return self._enabled[alert]

    def state_label(self, alert: Alert) -> str:
        """Describe the state of an alert in the user's language.

        Args:
            alert: Alert to describe.

        Returns:
            ``"ativado"`` or ``"desativado"``.
        """
        return "ativado" if self._enabled[alert] else "desativado"

    def status_text(self) -> str:
        """Summarise every alert on one line.

        Returns:
            E.g. ``"Aceno: desativado / Sussurro: ativado / Fala: ativado"``.
        """
        return " / ".join(
            f"{alert.value.capitalize()}: {self.state_label(alert)}" for alert in Alert
        )


class CommandProcessor:
    """Recognises and executes the extension's chat commands.

    Args:
        toggles: Alert states changed by the commands.
        notifier: Used to answer each command with a local whisper.
    """

    def __init__(self, toggles: AlertToggles, notifier: Notifier) -> None:
        """Store the alert states and the notifier used for answers."""
        self._toggles = toggles
        self._notifier = notifier
        self._commands = {f":{alert.value}": alert for alert in Alert}

    def execute(self, text: str) -> bool:
        """Execute ``text`` if it is one of the extension's commands.

        ``:status`` shows every alert's state; ``:aceno``, ``:sussurro`` and
        ``:fala`` toggle the matching alert. Matching ignores case and
        surrounding spaces. Any other text, including the hotel's own
        commands such as ``:sit``, is left alone.

        Args:
            text: Message the user is sending.

        Returns:
            True if the text was a command; the caller must then block the
            packet so nothing reaches the server.
        """
        command = text.strip().lower()
        if command == STATUS_COMMAND:
            status = self._toggles.status_text()
            log(Tag.INFO, status)
            self._notifier.whisper(status)
            return True
        alert = self._commands.get(command)
        if alert is None:
            return False
        self._toggles.toggle(alert)
        state = self._toggles.state_label(alert)
        log(Tag.INFO, f"Aviso de {alert.value} {state}")
        self._notifier.whisper(f"Aviso de {alert.value}: {state}")
        return True

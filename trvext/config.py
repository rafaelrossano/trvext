"""Static configuration: extension metadata, packet identifiers and settings."""

from dataclasses import dataclass
from pathlib import Path

from trvext import __version__
from trvext.desktop import DEFAULT_SOUND

#: Metadata shown by G-Earth in its extensions list.
EXTENSION_INFO = {
    "title": "trvext",
    "description": "Extensão G-Earth",
    "version": __version__,
    "author": "rafael",
}


class Packets:
    """Identifiers of the packets the extension intercepts or sends.

    Each value is either the packet name known by G-Earth or its numeric
    header id. Intercepting a name that does not exist on this hotel fails
    silently: the handler is simply never called. When that happens, replace
    the name with the numeric id, as was done for ``EXPRESSION`` and
    ``USERS``.
    """

    # Incoming (server -> client).
    EXPRESSION = 3209  #: Someone made an expression, e.g. waved.
    USERS = 1245  #: Players entered (or the initial room population).
    USER_REMOVE = "UserRemove"  #: A player left; carries the room index.
    ROOM_READY = "RoomReady"  #: The user entered another room.
    USER_CHANGE = "UserChange"  #: A player changed figure, gender or motto.
    USER_UPDATE = "UserUpdate"  #: Player positions and directions.
    USER_OBJECT = "UserObject"  #: The user's own data, sent at login.
    WHISPER = "Whisper"  #: A whisper (also used for local notices).
    CHAT = "Chat"  #: Someone talked in the room.
    SHOUT = "Shout"  #: Someone shouted in the room.

    # Outgoing (client -> server).
    WHISPER_OUT = "Whisper"  #: The user whispered.
    CHAT_OUT = "Chat"  #: The user talked.
    SHOUT_OUT = "Shout"  #: The user shouted.
    START_TYPING = "StartTyping"  #: The user started typing.
    CANCEL_TYPING = "CancelTyping"  #: The user stopped typing.


#: ``Expression`` type value that means "wave".
WAVE_EXPRESSION = 1

#: Room index and bubble style of the local notice whispers. Taken from the
#: whisper layout used on this hotel:
#: ``{in:Whisper}{i:104}{s:text}{i:0}{i:210}{i:0}{i:-1}{i:104}{i:-1}``.
NOTICE_WHISPER_INDEX = 104
NOTICE_WHISPER_BUBBLE = 210


@dataclass
class Settings:
    """Behaviour that can be tuned without touching the logic.

    Attributes:
        motto_filter: Text that must appear in a player's motto for their
            wave to raise an alert.
        behind_distance: How many tiles behind the user a speaker must be
            for their message to raise an alert.
        force_shout: Whether normal chat messages are re-sent as shouts.
        block_typing: Whether the "typing..." indicator is hidden from
            other players.
        game_command_prefix: Prefix of the hotel's own chat commands (e.g.
            ``:sit``); these are never converted to shouts.
        alert_sound: Sound played on alerts, or ``None`` to disable sound.
            Defaults to a system sound; on Windows it must be a WAV file.
        sound_interval: Pause, in seconds, between repetitions of the alert
            sound while the Habbo window is not focused.
    """

    motto_filter: str = "DIC"
    behind_distance: int = 2
    force_shout: bool = True
    block_typing: bool = True
    game_command_prefix: str = ":"
    alert_sound: Path | None = DEFAULT_SOUND
    sound_interval: float = 0.5

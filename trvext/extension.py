"""The extension itself: packet handlers wired to the room model and alerts."""

import sys

from g_python.gextension import Extension
from g_python.hmessage import Direction, HMessage
from g_python.hpacket import HPacket

from trvext.commands import Alert, AlertToggles, CommandProcessor
from trvext.config import EXTENSION_INFO, WAVE_EXPRESSION, Packets, Settings
from trvext.console import Tag, log
from trvext.desktop import DesktopAlerter
from trvext.notifier import Alerter, Notifier, PacketSender
from trvext.parsers import parse_user_updates, parse_users
from trvext.room import Room, User, is_behind, region
from trvext.text import PendingTexts, decode_text


class TrvExtension:
    """Tracks the room and reacts to packets.

    Handlers registered with ``register`` run on G-Earth's threads and hold
    their packet until they return, so they only do quick work; desktop
    alerts run in the background.

    Args:
        sender: Used to send packets to the client and the server.
        settings: Tunable behaviour.
        alerter: Used for desktop alerts.

    Attributes:
        room: Players in the current room.
        toggles: Which alerts are enabled.
    """

    def __init__(self, sender: PacketSender, settings: Settings, alerter: Alerter) -> None:
        """Build the room model, notifier and command processor."""
        self._sender = sender
        self._settings = settings
        self.room = Room()
        self.toggles = AlertToggles()
        self._notifier = Notifier(sender, alerter)
        self._commands = CommandProcessor(self.toggles, self._notifier)
        self._own_speech = PendingTexts()
        self._warned_bad_user_update = False

    def register(self, ext: Extension) -> None:
        """Register every packet handler.

        Must be called before ``ext.start()`` so no packet is missed.

        Args:
            ext: The G-Earth extension to register the handlers on.
        """
        incoming = {
            Packets.USERS: self.on_users,
            Packets.USER_REMOVE: self.on_user_remove,
            Packets.USER_CHANGE: self.on_user_change,
            Packets.USER_UPDATE: self.on_user_update,
            Packets.ROOM_READY: self.on_room_ready,
            Packets.USER_OBJECT: self.on_user_object,
            Packets.EXPRESSION: self.on_expression,
            Packets.WHISPER: self.on_whisper,
            Packets.CHAT: self.on_speech,
            Packets.SHOUT: self.on_speech,
        }
        outgoing = {
            Packets.CHAT_OUT: self.on_chat_sent,
            Packets.SHOUT_OUT: self.on_shout_sent,
            Packets.WHISPER_OUT: self.on_whisper_sent,
            Packets.START_TYPING: self.on_typing,
            Packets.CANCEL_TYPING: self.on_typing,
        }
        for packet, handler in incoming.items():
            ext.intercept(Direction.TO_CLIENT, handler, packet)
        for packet, handler in outgoing.items():
            ext.intercept(Direction.TO_SERVER, handler, packet)

    # ------------------------------------------------------------------
    # Room tracking
    # ------------------------------------------------------------------

    def on_users(self, message: HMessage) -> None:
        """Handle ``{in:Users}``: add every player who entered the room.

        On entering a room this packet carries everyone already there.
        It is fully parsed before anything is applied, so a packet with an
        unexpected layout adds nobody; that case is logged. Pets and bots
        are ignored.

        Args:
            message: The intercepted packet.
        """
        try:
            entered = parse_users(message.packet)
        except (ValueError, IndexError) as error:
            log(
                Tag.WARNING,
                f"Users em formato inesperado ({error}); jogadores não adicionados",
            )
            return
        for entry in entered:
            user = User(
                user_id=entry.user_id,
                name=decode_text(entry.name),
                motto=decode_text(entry.motto),
                index=entry.index,
                x=entry.x,
                y=entry.y,
                direction=entry.direction,
            )
            self.room.add(user)
            log(Tag.JOINED, f"{user.describe()}  | {len(self.room)} no quarto")

    def on_user_remove(self, message: HMessage) -> None:
        """Handle ``{in:UserRemove}``: remove the player who left.

        The packet carries only the room index, as a string.

        Args:
            message: The intercepted packet.
        """
        user = self.room.remove(int(message.packet.read_string()))
        if user is not None:
            log(Tag.LEFT, f"{user.describe()}  | {len(self.room)} no quarto")

    def on_user_change(self, message: HMessage) -> None:
        """Handle ``{in:UserChange}``: keep mottos up to date.

        Layout: ``{i:index}{s:figure}{s:gender}{s:motto}{i:score}``. The
        packet also arrives on figure changes, so only an actual motto
        change is logged.

        Args:
            message: The intercepted packet.
        """
        index, _figure, _gender, raw_motto = message.packet.read("isss")
        user = self.room.get(index)
        if user is None:
            return
        motto = decode_text(raw_motto)
        if motto == user.motto:
            return
        old_motto, user.motto = user.motto, motto
        log(Tag.MOTTO, f'{user.name} (id={user.user_id}): "{old_motto}" -> "{motto}"')

    def on_user_update(self, message: HMessage) -> None:
        """Handle ``{in:UserUpdate}``: update positions and directions.

        The packet is fully parsed before anything is applied, so a packet
        with an unexpected layout changes nothing. That case is logged once.

        Args:
            message: The intercepted packet.
        """
        try:
            updates = parse_user_updates(message.packet)
        except (ValueError, IndexError, UnicodeDecodeError) as error:
            if not self._warned_bad_user_update:
                self._warned_bad_user_update = True
                log(
                    Tag.WARNING,
                    f"UserUpdate em formato inesperado ({error}); "
                    "posições não serão atualizadas",
                )
            return
        for update in updates:
            user = self.room.get(update.index)
            if user is not None:
                user.x, user.y, user.direction = update.x, update.y, update.direction

    def on_room_ready(self, _message: HMessage) -> None:
        """Handle ``{in:RoomReady}``: start an empty list for the new room.

        Args:
            _message: The intercepted packet (unused).
        """
        self.room.clear()
        log(Tag.ROOM, "Entrou em um novo quarto; lista de usuários zerada")

    # ------------------------------------------------------------------
    # Identifying the user
    # ------------------------------------------------------------------

    def on_user_object(self, message: HMessage) -> None:
        """Handle ``{in:UserObject}``: learn the user's id at login.

        Layout: ``{i:id}{s:name}...``.

        Args:
            message: The intercepted packet.
        """
        user_id, _name = message.packet.read("is")
        self._set_my_id(user_id, "UserObject")

    def _set_my_id(self, user_id: int, source: str) -> None:
        """Record the user's own id, logging when it changes.

        Args:
            user_id: The user's account id.
            source: How the id was found, for the log line.
        """
        if self.room.my_id == user_id:
            return
        self.room.my_id = user_id
        me = self.room.me()
        name = me.name if me else "?"
        log(Tag.INFO, f"Você é {name} (id={user_id}), identificado por {source}")

    # ------------------------------------------------------------------
    # Alerts
    # ------------------------------------------------------------------

    def on_expression(self, message: HMessage) -> None:
        """Handle ``{in:Expression}``: alert when someone waves.

        Layout: ``{i:index}{i:type}``. Waves from players whose motto lacks
        the motto filter are ignored. Waves from someone not in the list are
        alerted anyway: without a known motto there is nothing to filter on.

        Args:
            message: The intercepted packet.
        """
        index, expression = message.packet.read("ii")
        if expression != WAVE_EXPRESSION or not self.toggles.is_enabled(Alert.WAVE):
            return
        user = self.room.get(index)
        if user is None:
            log(Tag.WAVE, f"Alguém acenou (índice={index}, fora da lista)")
            self._notifier.whisper("Alguém acenou.")
        elif self._settings.motto_filter in user.motto:
            log(
                Tag.WAVE,
                f"{user.name} (id={user.user_id}) acenou de {region(user.x, user.y)} "
                f"(x={user.x}, y={user.y})",
            )
            self._notifier.whisper(f"{user.name} acenou!")
        else:
            return
        self._notifier.alert()

    def on_whisper(self, message: HMessage) -> None:
        """Handle ``{in:Whisper}``: alert when someone whispers to the user.

        Layout: ``{i:index}{s:text}{i:gesture}{i:bubble}...``. Echoes of the
        user's own whispers and of this extension's notices are skipped.
        Whispers coming from the user's own index (e.g. room wireds) are
        only logged; every other source, known or not, raises an alert.

        Args:
            message: The intercepted packet.
        """
        index, raw_text = message.packet.read("is")
        text = decode_text(raw_text)
        if self._notifier.own_whispers.consume(text):
            return
        if not self.toggles.is_enabled(Alert.WHISPER):
            return
        user = self.room.get(index)
        if user is not None and user is self.room.me():
            log(Tag.WHISPER, f'(ignorado, veio do seu próprio índice): "{text}"')
            return
        sender = (
            f"{user.name} (id={user.user_id})"
            if user
            else f"(fonte desconhecida, índice={index})"
        )
        log(Tag.WHISPER, f'{sender}: "{text}"')
        self._notifier.alert()

    def on_speech(self, message: HMessage) -> None:
        """Handle ``{in:Chat}`` and ``{in:Shout}``.

        Layout: ``{i:index}{s:text}{i:gesture}...``. The echo of the user's
        own message reveals their room index, and so their id. Messages from
        other players standing exactly ``behind_distance`` tiles behind the
        user raise an alert.

        Args:
            message: The intercepted packet.
        """
        index, raw_text = message.packet.read("is")
        text = decode_text(raw_text)
        user = self.room.get(index)

        if self._own_speech.consume(text):
            if user is not None:
                self._set_my_id(user.user_id, "sua fala no chat")
            return

        me = self.room.me()
        if user is None or me is None or user is me:
            return
        if not self.toggles.is_enabled(Alert.SPEECH):
            return
        if is_behind(me, user, self._settings.behind_distance):
            log(Tag.BEHIND, f'{user.name} (id={user.user_id}) falou atrás de você: "{text}"')
            self._notifier.whisper(f"{user.name} falou atrás de você!")
            self._notifier.alert()

    # ------------------------------------------------------------------
    # Outgoing messages
    # ------------------------------------------------------------------

    def on_chat_sent(self, message: HMessage) -> None:
        """Handle ``{out:Chat}``: run commands and turn chat into shouts.

        Layout: ``{s:text}{i:bubble}...``. Commands are blocked. Other
        messages are blocked and re-sent as ``{out:Shout}{s:text}{i:bubble}``
        when ``force_shout`` is on, except the hotel's own commands.

        Args:
            message: The intercepted packet.
        """
        raw_text, bubble = message.packet.read("si")
        text = decode_text(raw_text)
        if self._commands.execute(text):
            message.is_blocked = True
            return
        # Remembered either way: the echo, chat or shout, identifies the user.
        self._own_speech.add(text)
        if not self._settings.force_shout or text.startswith(
            self._settings.game_command_prefix
        ):
            return
        message.is_blocked = True
        self._sender.send_to_server(HPacket(Packets.SHOUT_OUT, text, bubble))
        log(Tag.INFO, f'Fala enviada como grito: "{text}"')

    def on_shout_sent(self, message: HMessage) -> None:
        """Handle ``{out:Shout}``: run commands, remember other shouts.

        Layout: ``{s:text}{i:bubble}``.

        Args:
            message: The intercepted packet.
        """
        text = decode_text(message.packet.read_string())
        if self._commands.execute(text):
            message.is_blocked = True
            return
        self._own_speech.add(text)

    def on_whisper_sent(self, message: HMessage) -> None:
        """Handle ``{out:Whisper}``: run commands, remember other whispers.

        Layout: ``{s:"recipient message"}{i:bubble}``. A command whispered to
        someone is blocked, so the recipient receives nothing.

        Args:
            message: The intercepted packet.
        """
        _recipient, _, text = decode_text(message.packet.read_string()).partition(" ")
        if self._commands.execute(text):
            message.is_blocked = True
            return
        self._notifier.own_whispers.add(text)

    def on_typing(self, message: HMessage) -> None:
        """Handle ``{out:StartTyping}`` and ``{out:CancelTyping}``.

        Blocks them when ``block_typing`` is on, so other players never see
        the "typing..." bubble.

        Args:
            message: The intercepted packet.
        """
        if self._settings.block_typing:
            message.is_blocked = True


def main() -> None:
    """Create the extension, connect to G-Earth and run until disconnected."""
    settings = Settings()
    ext = Extension(EXTENSION_INFO, sys.argv)
    alerter = DesktopAlerter(settings.alert_sound, settings.sound_interval)
    TrvExtension(ext, settings, alerter).register(ext)

    ext.on_event("init", lambda: log(Tag.INFO, "Inicializada pelo G-Earth"))
    ext.on_event(
        "connection_start",
        lambda: log(Tag.INFO, f"Conectado ao jogo: {ext.connection_info}"),
    )
    ext.on_event("connection_end", lambda: log(Tag.INFO, "Desconectado do jogo"))
    ext.start()

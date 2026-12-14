"""Parsers for packets whose g_python parser does not fit this hotel."""

from dataclasses import dataclass
from enum import IntEnum

from g_python.hpacket import HPacket

from trvext.room import DIRECTION_STEPS

#: Sanity limits. g_python's ``read_int`` returns 0 instead of raising when
#: it reads past the end of a packet, so an unexpected layout produces
#: nonsense numbers rather than errors; these bounds catch that.
MAX_UPDATES = 500
MAX_USERS = 500
MAX_COORDINATE = 512
MAX_BOT_SKILLS = 100


class EntityType(IntEnum):
    """Kinds of room entity in a ``Users`` packet."""

    HABBO = 1
    PET = 2
    OLD_BOT = 3
    BOT = 4


@dataclass(frozen=True)
class EnteredUser:
    """A player from a ``Users`` packet.

    Strings are returned as read by g_python; decode them with
    ``trvext.text.decode_text``.

    Attributes:
        user_id: Account id.
        name: Player name, undecoded.
        motto: Player motto, undecoded.
        index: Room index.
        x: Tile column.
        y: Tile row.
        direction: Body direction, from 0 to 7.
    """

    user_id: int
    name: str
    motto: str
    index: int
    x: int
    y: int
    direction: int


@dataclass(frozen=True)
class PositionUpdate:
    """Position and body direction of one player from a ``UserUpdate``.

    Attributes:
        index: Room index of the player.
        x: Tile column.
        y: Tile row.
        direction: Body direction, from 0 to 7.
    """

    index: int
    x: int
    y: int
    direction: int


def parse_user_updates(packet: HPacket) -> list[PositionUpdate]:
    """Read every entry of a ``UserUpdate`` packet.

    Expected layout, repeated ``{i:count}`` times:
    ``{i:index}{i:x}{i:y}{s:z}{i:head}{i:body}{s:action}``.

    Unlike g_python's ``HUserUpdate``, this does not convert directions into
    an enum (which crashed on this hotel) and validates every value.

    Args:
        packet: The incoming ``UserUpdate`` packet, positioned at the start.

    Returns:
        One update per player in the packet.

    Raises:
        ValueError: If any value is out of range, meaning the packet does
            not follow the expected layout.
        IndexError: If the packet ends prematurely.
        UnicodeDecodeError: If a string field is not valid text.
    """
    count = packet.read_int()
    if not 0 <= count <= MAX_UPDATES:
        raise ValueError(f"count={count}")
    updates = []
    for _ in range(count):
        index, x, y, _z, _head, body, _action = packet.read("iiisiis")
        if not (0 <= x <= MAX_COORDINATE and 0 <= y <= MAX_COORDINATE):
            raise ValueError(f"x={x}, y={y}")
        if body not in DIRECTION_STEPS:
            raise ValueError(f"direction={body}")
        updates.append(PositionUpdate(index, x, y, body))
    return updates


def _skip_entity_extra(packet: HPacket, entity_type: EntityType) -> None:
    """Read past the fields that only one entity type carries.

    Layouts after the common fields (``{i:type}`` included):

    - HABBO: ``{s:gender}{i:group_id}{i:group_status}{s:group_name}
      {s:swim_figure}{i:achievement_score}{b:is_moderator}{i:?}``. The
      last int (always -1 so far) is specific to this hotel.
    - PET: ``{i:pet_type}{i:owner_id}{s:owner_name}{i:rarity}`` six
      ``{b}`` flags, ``{i:level}{s:posture}``. Not seen on this hotel yet.
    - OLD_BOT: nothing.
    - BOT: ``{s:gender}{i:owner_id}{s:owner_name}{i:count}`` then
      ``count`` skill ids as ``{u}``.

    Args:
        packet: Packet positioned right after the entity's type.
        entity_type: Type just read.

    Raises:
        ValueError: If the bot skill count is out of range.
    """
    if entity_type is EntityType.HABBO:
        packet.read("siissiBi")
    elif entity_type is EntityType.PET:
        packet.read("iisiBBBBBBis")
    elif entity_type is EntityType.BOT:
        packet.read("sis")
        skills = packet.read_int()
        if not 0 <= skills <= MAX_BOT_SKILLS:
            raise ValueError(f"bot skills={skills}")
        packet.read("u" * skills)


def parse_users(packet: HPacket) -> list[EnteredUser]:
    """Read every entity of a ``Users`` packet and return the players.

    Expected layout, repeated ``{i:count}`` times:
    ``{i:id}{s:name}{s:motto}{s:figure}{i:index}{i:x}{i:y}{s:z}
    {i:direction}{i:type}`` followed by the type's own fields (see
    ``_skip_entity_extra``).

    Unlike g_python's ``HEntity``, this knows the extra int this hotel
    appends to every player, so a packet with several players stays
    aligned, and every value is validated.

    Args:
        packet: The incoming ``Users`` packet, positioned at the start.

    Returns:
        The players in the packet; pets and bots are left out.

    Raises:
        ValueError: If any value is out of range or the entity type is
            unknown, meaning the packet does not follow the expected layout.
        IndexError: If the packet ends prematurely.
    """
    count = packet.read_int()
    if not 0 <= count <= MAX_USERS:
        raise ValueError(f"count={count}")
    users = []
    for _ in range(count):
        user_id, name, motto, _figure, index, x, y, z, direction, type_id = (
            packet.read("isssiiisii")
        )
        if not (0 <= x <= MAX_COORDINATE and 0 <= y <= MAX_COORDINATE):
            raise ValueError(f"x={x}, y={y}")
        if direction not in DIRECTION_STEPS:
            raise ValueError(f"direction={direction}")
        float(z)  # Raises ValueError when the layout went out of step.
        entity_type = EntityType(type_id)  # ValueError if unknown.
        _skip_entity_extra(packet, entity_type)
        if entity_type is EntityType.HABBO:
            users.append(EnteredUser(user_id, name, motto, index, x, y, direction))
    return users

"""Parsers for packets whose g_python parser does not fit this hotel."""

from dataclasses import dataclass

from g_python.hpacket import HPacket

from trvext.room import DIRECTION_STEPS

#: Sanity limits. g_python's ``read_int`` returns 0 instead of raising when
#: it reads past the end of a packet, so an unexpected layout produces
#: nonsense numbers rather than errors; these bounds catch that.
MAX_UPDATES = 500
MAX_COORDINATE = 512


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

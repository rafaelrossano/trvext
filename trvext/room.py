"""Room model: the players present and where they stand."""

from dataclasses import dataclass

#: Body direction (0 to 7) -> ``(dx, dy)`` step of one tile forward.
#: 0 is north (y decreases), 2 is east (x increases), and so on clockwise,
#: with the diagonals on the odd values.
DIRECTION_STEPS: dict[int, tuple[int, int]] = {
    0: (0, -1),
    1: (1, -1),
    2: (1, 0),
    3: (1, 1),
    4: (0, 1),
    5: (-1, 1),
    6: (-1, 0),
    7: (-1, -1),
}


@dataclass
class User:
    """A player present in the current room.

    Attributes:
        user_id: Account id, stable across rooms and sessions.
        name: Player name.
        motto: Player motto.
        index: Index of the entity in the room. ``UserRemove``,
            ``UserChange``, ``UserUpdate``, ``Expression`` and chat packets
            identify players by this index, which changes every time the
            player enters a room.
        x: Current tile column.
        y: Current tile row.
        direction: Body direction (see ``DIRECTION_STEPS``), or ``None``
            until the first ``UserUpdate`` including the player arrives.
    """

    user_id: int
    name: str
    motto: str
    index: int
    x: int
    y: int
    direction: int | None = None

    def describe(self) -> str:
        """Format the player as an aligned log line fragment.

        Returns:
            Name, id and motto, padded so consecutive lines line up.
        """
        motto = f'"{self.motto}"' if self.motto else "(sem motto)"
        return f"{self.name:<20} id={self.user_id:<10} motto={motto}"


def region(x: int, y: int) -> str:
    """Name the part of the room a tile belongs to.

    Args:
        x: Tile column.
        y: Tile row.

    Returns:
        A short region name, shown in wave log lines.
    """
    # TODO(human): the room is not divided into regions yet.
    return "?"


def is_behind(me: User, other: User, distance: int) -> bool:
    """Check whether ``other`` stands exactly ``distance`` tiles behind ``me``.

    "Behind" is the direction opposite to the one ``me`` is facing.

    Args:
        me: Reference player; their direction defines front and back.
        other: Player whose position is checked.
        distance: Number of tiles behind ``me``.

    Returns:
        True if ``other`` is on that exact tile. Always False while the
        direction of ``me`` is unknown.
    """
    if me.direction is None:
        return False
    dx, dy = DIRECTION_STEPS[me.direction]
    return (other.x, other.y) == (me.x - dx * distance, me.y - dy * distance)


class Room:
    """The players in the current room, indexed by their room index.

    Attributes:
        my_id: The user's own account id, once known. It identifies the user
            in every room, so ``clear`` keeps it.
    """

    def __init__(self) -> None:
        """Create an empty room with an unknown user id."""
        self._by_index: dict[int, User] = {}
        self.my_id: int | None = None

    def __len__(self) -> int:
        """Return the number of players in the room."""
        return len(self._by_index)

    @property
    def users(self) -> list[User]:
        """Players present, in the order they entered."""
        return list(self._by_index.values())

    def me(self) -> User | None:
        """Return the user's own entry in this room.

        Returns:
            The user, or ``None`` if their id is still unknown or they are
            not in the list.
        """
        if self.my_id is None:
            return None
        for user in self._by_index.values():
            if user.user_id == self.my_id:
                return user
        return None

    def add(self, user: User) -> None:
        """Add a player, replacing any previous entry for the same account.

        The same player can be announced twice (e.g. when the room reloads),
        so entries are deduplicated by ``user_id``.

        Args:
            user: The player who entered.
        """
        for index, existing in list(self._by_index.items()):
            if existing.user_id == user.user_id:
                del self._by_index[index]
        self._by_index[user.index] = user

    def remove(self, index: int) -> User | None:
        """Remove a player by room index.

        Args:
            index: Room index of the player who left.

        Returns:
            The removed player, or ``None`` if nobody had that index.
        """
        return self._by_index.pop(index, None)

    def get(self, index: int) -> User | None:
        """Look up a player by room index.

        Args:
            index: Room index from a packet.

        Returns:
            The player, or ``None`` if nobody in the list has that index.
        """
        return self._by_index.get(index)

    def clear(self) -> None:
        """Forget every player (used when the user changes rooms)."""
        self._by_index.clear()

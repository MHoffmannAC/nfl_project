"""NFL constants shared by pages and modules (no Streamlit, no DB)."""

from enum import IntEnum


class GameStatus(IntEnum):
    """ESPN status type id, stored as a string in `games.game_status`."""

    SCHEDULED = 1
    RUNNING = 2
    FINISHED = 3


REGULAR_SEASON_WEEKS = tuple(range(1, 19))

# Postseason week numbers as ESPN stores them; week 4 is the Pro Bowl and is skipped.
POSTSEASON_WEEKS = {"WildCard": 1, "DivRound": 2, "ConfChamp": 3, "SuperBowl": 5}
POSTSEASON_WEEK_NAMES = {number: name for name, number in POSTSEASON_WEEKS.items()}

# Teams rows that are not one of the 32 franchises: the TBD playoff slots (-1, -2)
# and three ESPN placeholder teams (31, 32, 38). Use as a query parameter:
#   "... WHERE team_id <> ALL(:placeholder_ids)", placeholder_ids=PLACEHOLDER_TEAM_IDS
PLACEHOLDER_TEAM_IDS = [-2, -1, 31, 32, 38]
TBD_TEAM_IDS = frozenset({-2, -1})

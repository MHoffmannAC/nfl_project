"""Tie-breaker rules on small made-up leagues and on real seasons 2009-2025."""

import json
from fractions import Fraction
from pathlib import Path

import pandas as pd
import pytest
from sources.standings_rules import Standings, playoff_teams_per_conference

DATA = Path(__file__).parent / "data"

# A small league: AFC with three divisions, NFC with two. "North" exists in both
# conferences, as in the real divisions table.
LAYOUT = {
    **{f"E{i}": ("AFC", "East") for i in range(1, 5)},
    **{f"N{i}": ("AFC", "North") for i in range(1, 4)},
    **{f"W{i}": ("AFC", "West") for i in range(1, 4)},
    **{f"X{i}": ("NFC", "North") for i in range(1, 4)},
    **{f"Y{i}": ("NFC", "South") for i in range(1, 4)},
}
IDS = {name: i for i, name in enumerate(LAYOUT, start=1)}
NAMES = {i: name for name, i in IDS.items()}


def league(*wins: tuple[str, str]) -> Standings:
    """Standings where each (winner, loser) pair is a 20-10 game at the winner."""
    divisions = pd.DataFrame(
        [
            {"team_id": IDS[n], "conference": c, "division": d}
            for n, (c, d) in LAYOUT.items()
        ],
    )
    games = pd.DataFrame(
        [
            {
                "home_team_id": IDS[w],
                "home_team_score": 20,
                "away_team_id": IDS[lo],
                "away_team_score": 10,
            }
            for w, lo in wins
        ],
        columns=["home_team_id", "home_team_score", "away_team_id", "away_team_score"],
    )
    return Standings(games, divisions)


def names(ids: list[int], keep: set[str] | None = None) -> list[str]:
    return [NAMES[i] for i in ids if keep is None or NAMES[i] in keep]


def test_division_games_stay_inside_the_conference() -> None:
    table = league(("N1", "X1")).table()
    assert table.loc[IDS["N1"], "Div"] == "0-0"
    assert table.loc[IDS["N1"], "Conf"] == "0-0"
    assert table.loc[IDS["X1"], "Div"] == "0-0"


def test_strength_of_victory_counts_every_win() -> None:
    s = league(
        ("E1", "E2"),
        ("E1", "E2"),
        ("E1", "E3"),
        ("E2", "Y1"),
        ("E3", "Y1"),
        ("E3", "Y2"),
    )
    # Beaten E2 twice (1-2) and E3 once (2-1): (1 + 1 + 2) / 9.
    assert s.strength_of_victory(IDS["E1"]) == Fraction(4, 9)


def test_ties_count_half() -> None:
    divisions = pd.DataFrame(
        [{"team_id": 1, "conference": "AFC", "division": "East"}],
    )
    games = pd.DataFrame(
        [
            {
                "home_team_id": 1,
                "home_team_score": 17,
                "away_team_id": 2,
                "away_team_score": 17,
            },
        ],
    )
    s = Standings(games, divisions)
    assert s.record(1) == (0, 0, 1)
    assert s.win_pct(1) == Fraction(1, 2)


def test_two_club_division_tie_goes_to_head_to_head() -> None:
    s = league(("N2", "N1"), ("N1", "Y1"), ("N1", "Y2"), ("N2", "Y3"), ("Y1", "N2"))
    # Both 2-1; N2 won the game between them.
    assert names(s.division_order("AFC", "North"))[:2] == ["N2", "N1"]


def test_three_club_division_tie_restarts_with_two_clubs() -> None:
    games = [
        # Circle: E1 swept E2, E2 swept E3, E3 swept E1 (all 2-2 against each other).
        *[("E1", "E2")] * 2,
        *[("E2", "E3")] * 2,
        *[("E3", "E1")] * 2,
        # Against E4: E1 2-0, E3 1-1, E2 0-2, so E1 has the best division record.
        *[("E1", "E4")] * 2,
        ("E3", "E4"),
        ("E4", "E3"),
        *[("E4", "E2")] * 2,
        # Outside the division, to level everyone at 4-4.
        *[("Y1", "E1")] * 2,
        *[("E2", "Y1")] * 2,
        ("E3", "Y1"),
        ("Y1", "E3"),
        ("Y1", "E4"),
    ]
    s = league(*games)
    # E1 wins on division record; then E2 v E3 starts over at head-to-head
    # (E2 swept E3) instead of reusing division record (E3 better).
    assert names(s.division_order("AFC", "East")) == ["E1", "E2", "E3", "E4"]


def test_wild_card_tie_inside_a_division_uses_division_rules() -> None:
    games = [
        ("N1", "N3"),
        ("N1", "N3"),
        ("N1", "N2"),
        ("N2", "N1"),
        ("N2", "N3"),
        ("N3", "N2"),
        # N2 2-2 in the division; N3 1-3 but 4-3 in the conference.
        ("N2", "Y1"),
        ("N2", "Y2"),
        ("Y3", "N2"),
        ("N3", "E2"),
        ("N3", "W2"),
        ("N3", "E3"),
    ]
    s = league(*games)
    order = names(s.conference_order("AFC"), keep={"N2", "N3"})
    assert order == ["N2", "N3"]


def test_wild_card_keeps_best_club_per_division_first() -> None:
    games = [
        ("N2", "N3"),  # N2 ahead of N3 in the division
        ("W2", "N2"),
        ("N3", "W2"),
        ("N1", "Y1"),
        ("N1", "Y2"),
        ("W1", "Y3"),
        ("W1", "X1"),
        ("E1", "X2"),
    ]
    s = league(*games)
    # N3 drops out first, W2 beats N2 head-to-head, then N2 beats N3.
    order = names(s.conference_order("AFC"), keep={"N2", "N3", "W2"})
    assert order == ["W2", "N2", "N3"]


def test_wild_card_three_clubs_need_a_head_to_head_sweep() -> None:
    games = [
        ("E2", "N2"),
        ("E2", "W2"),
        ("E3", "E2"),
        ("E4", "E2"),
        ("N2", "N3"),
        ("N2", "W3"),
        ("Y1", "N2"),
        ("W2", "N3"),
        ("W2", "E3"),
        ("Y2", "W2"),
        ("Y3", "E3"),
        ("N1", "Y3"),
        ("N1", "X1"),
        ("W1", "X2"),
        ("W1", "X3"),
    ]
    s = league(*games)
    # All 2-2. E2 has the worst conference record (2-2 v 2-1) but beat both.
    order = names(s.conference_order("AFC"), keep={"E2", "N2", "W2"})
    assert order[0] == "E2"


def test_division_winners_are_seeded_above_wild_cards() -> None:
    games = [
        ("N1", "N2"),
        ("N1", "Y1"),
        ("N1", "Y2"),
        ("N2", "Y3"),
        ("N2", "X1"),
        ("E1", "X2"),
        ("X3", "E1"),
        ("W1", "X1"),
    ]
    s = league(*games)
    order = names(s.conference_order("AFC"))
    assert order[:4] == ["N1", "W1", "E1", "N2"]


@pytest.mark.parametrize(("season", "teams"), [(2019, 6), (2020, 7), (2025, 7)])
def test_playoff_teams_per_conference(season: int, teams: int) -> None:
    assert playoff_teams_per_conference(season) == teams


def _real_seasons() -> list[tuple[int, str, list[str]]]:
    expected = json.loads((DATA / "expected_seeds.json").read_text())
    return [
        (int(season), conf, order)
        for season, confs in expected.items()
        for conf, order in confs.items()
    ]


@pytest.mark.parametrize(("season", "conference", "expected"), _real_seasons())
def test_real_season_seeds(season: int, conference: str, expected: list[str]) -> None:
    """Seeds 1-16 as ESPN lists them, or only the playoff seeds where ESPN's
    list is wrong (2009, 2011 NFC, 2013) or orders non-playoff clubs by other
    rules (2014 AFC)."""
    games = pd.read_csv(DATA / "games.csv")
    divisions = pd.read_csv(DATA / "divisions.csv")
    abbreviation = divisions.set_index("team_id")["abbreviation"]
    s = Standings(games[games["season"] == season], divisions)
    order = [abbreviation[t] for t in s.conference_order(conference)]
    assert order[: len(expected)] == expected

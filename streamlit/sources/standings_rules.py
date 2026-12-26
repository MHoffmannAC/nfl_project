"""NFL standings with the official tie-breaking procedures (no Streamlit, no DB).

Rules: https://operations.nfl.com/the-rules/nfl-tie-breaking-procedures/

Division ranks and conference seeds are found one club at a time: the best club
of a tied group is picked, then the procedure restarts for the clubs left. Inside
a pick, whenever a step eliminates clubs the procedure restarts at step 1 (in the
two-club format once two clubs are left). Net touchdowns are not stored, so that
step is skipped; the coin toss is replaced by the lower team id.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from typing import TYPE_CHECKING

import pandas as pd

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    Step = Callable[[list[int]], list[int]]

# Seasons before 2020 had six playoff teams per conference, since then seven.
SEVEN_TEAM_PLAYOFF_SINCE = 2020
COMMON_GAMES_MINIMUM_WILD_CARD = 4


def playoff_teams_per_conference(season: int) -> int:
    """Return how many clubs of a conference made the playoffs in a season."""
    return 7 if season >= SEVEN_TEAM_PLAYOFF_SINCE else 6


@dataclass(frozen=True)
class _Result:
    opponent: int
    points_for: int
    points_against: int

    @property
    def score(self) -> Fraction:
        """1 for a win, 1/2 for a tie, 0 for a loss."""
        if self.points_for > self.points_against:
            return Fraction(1)
        if self.points_for < self.points_against:
            return Fraction(0)
        return Fraction(1, 2)


def _pct(results: Iterable[_Result]) -> Fraction | None:
    """Won-lost-tied percentage (ties count half), None without games."""
    scores = [r.score for r in results]
    return sum(scores, Fraction(0)) / len(scores) if scores else None


def _keep_best(
    candidates: list[int],
    value: Callable[[int], object | None],
) -> list[int]:
    """Clubs with the highest value; all of them if any value is missing."""
    values = {team: value(team) for team in candidates}
    if any(v is None for v in values.values()):
        return candidates
    best = max(values.values())
    return [team for team in candidates if values[team] == best]


class Standings:
    """Records, division ranks and conference seeds for one season.

    games: finished regular-season games with home/away team ids and scores.
    divisions: one row per club with team_id, conference and division.
    """

    def __init__(self, games: pd.DataFrame, divisions: pd.DataFrame) -> None:
        self.conference: dict[int, str] = {}
        self.division: dict[int, tuple[str, str]] = {}
        for row in divisions.itertuples(index=False):
            team = int(row.team_id)
            self.conference[team] = row.conference
            self.division[team] = (row.conference, row.division)
        self.teams = sorted(self.division)

        self.results: dict[int, list[_Result]] = {team: [] for team in self.teams}
        for g in games.itertuples(index=False):
            if pd.isna(g.home_team_score) or pd.isna(g.away_team_score):
                continue
            home, away = int(g.home_team_id), int(g.away_team_id)
            home_pts, away_pts = int(g.home_team_score), int(g.away_team_score)
            if home in self.results:
                self.results[home].append(_Result(away, home_pts, away_pts))
            if away in self.results:
                self.results[away].append(_Result(home, away_pts, home_pts))

        self._points_rank_conference = self._points_ranks(by_conference=True)
        self._points_rank_league = self._points_ranks(by_conference=False)
        self._division_rank: dict[int, int] = {}
        for division in sorted(set(self.division.values())):
            for rank, team in enumerate(self.division_order(*division)):
                self._division_rank[team] = rank

    # Records

    def _games(self, team: int, opponents: Iterable[int] | None = None) -> list:
        if opponents is None:
            return self.results[team]
        opponents = set(opponents)
        return [r for r in self.results[team] if r.opponent in opponents]

    def win_pct(self, team: int) -> Fraction:
        """Overall percentage; 0 before the first game."""
        return _pct(self.results[team]) or Fraction(0)

    def record(self, team: int, opponents: Iterable[int] | None = None) -> tuple:
        """(wins, losses, ties) in all games or against some opponents."""
        scores = [r.score for r in self._games(team, opponents)]
        return (
            scores.count(Fraction(1)),
            scores.count(Fraction(0)),
            scores.count(Fraction(1, 2)),
        )

    def _division_mates(self, team: int) -> list[int]:
        return [t for t in self.teams if self.division[t] == self.division[team]]

    def _conference_mates(self, team: int) -> list[int]:
        return [t for t in self.teams if self.conference[t] == self.conference[team]]

    def _strength(self, opponents: list[int]) -> Fraction | None:
        """Combined percentage of a list of opponents, once per game played."""
        results = [r for team in opponents for r in self.results[team]]
        return _pct(results)

    def strength_of_victory(self, team: int) -> Fraction | None:
        """Combined record of the clubs a team beat, counted per win."""
        beaten = [r.opponent for r in self.results[team] if r.score == 1]
        return self._strength(beaten) if beaten else Fraction(0)

    def strength_of_schedule(self, team: int) -> Fraction | None:
        """Combined record of all opponents, counted per game."""
        return self._strength([r.opponent for r in self.results[team]])

    def _points_ranks(self, *, by_conference: bool) -> dict[int, int]:
        """Rank in points scored plus rank in points allowed (lower is better)."""
        ranks: dict[int, int] = {}
        groups = defaultdict(list)
        for team in self.teams:
            groups[self.conference[team] if by_conference else ""].append(team)
        for group in groups.values():
            scored = {t: sum(r.points_for for r in self.results[t]) for t in group}
            allowed = {t: sum(r.points_against for r in self.results[t]) for t in group}
            for team in group:
                scored_rank = 1 + sum(v > scored[team] for v in scored.values())
                allowed_rank = 1 + sum(v < allowed[team] for v in allowed.values())
                ranks[team] = scored_rank + allowed_rank
        return ranks

    def _net_points(self, team: int, opponents: Iterable[int] | None = None) -> int:
        return sum(
            r.points_for - r.points_against for r in self._games(team, opponents)
        )

    def _common_opponents(self, candidates: list[int]) -> set[int]:
        opponents = [{r.opponent for r in self.results[t]} for t in candidates]
        return set.intersection(*opponents)

    # Tie-breaking steps: each returns the clubs that survive it.

    def _head_to_head(self, candidates: list[int]) -> list[int]:
        """Best combined record in games among the tied clubs."""
        return _keep_best(
            candidates,
            lambda t: _pct(self._games(t, set(candidates) - {t})),
        )

    def _head_to_head_sweep(self, candidates: list[int]) -> list[int]:
        """Wild card, 3+ clubs: only a club that beat (or lost to) each other club."""

        def swept(team: int, score: Fraction) -> bool:
            for other in candidates:
                if other == team:
                    continue
                games = self._games(team, [other])
                if not games or any(r.score != score for r in games):
                    return False
            return True

        for team in candidates:
            if swept(team, Fraction(1)):
                return [team]
        losers = [team for team in candidates if swept(team, Fraction(0))]
        return [t for t in candidates if t not in losers] if losers else candidates

    def _division_record(self, candidates: list[int]) -> list[int]:
        return _keep_best(
            candidates,
            lambda t: _pct(self._games(t, self._division_mates(t))),
        )

    def _conference_record(self, candidates: list[int]) -> list[int]:
        return _keep_best(
            candidates,
            lambda t: _pct(self._games(t, self._conference_mates(t))),
        )

    def _common_games(self, candidates: list[int], minimum: int = 0) -> list[int]:
        common = self._common_opponents(candidates)
        games = {t: self._games(t, common) for t in candidates}
        if not common or any(len(g) < max(minimum, 1) for g in games.values()):
            return candidates
        return _keep_best(candidates, lambda t: _pct(games[t]))

    def _common_games_wild_card(self, candidates: list[int]) -> list[int]:
        return self._common_games(candidates, COMMON_GAMES_MINIMUM_WILD_CARD)

    def _strength_of_victory(self, candidates: list[int]) -> list[int]:
        return _keep_best(candidates, self.strength_of_victory)

    def _strength_of_schedule(self, candidates: list[int]) -> list[int]:
        return _keep_best(candidates, self.strength_of_schedule)

    def _points_rank_in_conference(self, candidates: list[int]) -> list[int]:
        return _keep_best(candidates, lambda t: -self._points_rank_conference[t])

    def _points_rank_in_league(self, candidates: list[int]) -> list[int]:
        return _keep_best(candidates, lambda t: -self._points_rank_league[t])

    def _net_points_common_games(self, candidates: list[int]) -> list[int]:
        common = self._common_opponents(candidates)
        if not common:
            return candidates
        return _keep_best(candidates, lambda t: self._net_points(t, common))

    def _net_points_conference_games(self, candidates: list[int]) -> list[int]:
        return _keep_best(
            candidates,
            lambda t: self._net_points(t, self._conference_mates(t)),
        )

    def _net_points_all_games(self, candidates: list[int]) -> list[int]:
        return _keep_best(candidates, self._net_points)

    def _best_per_division(self, candidates: list[int]) -> list[int]:
        """Wild card step 1: keep only the highest-ranked club of each division."""
        best: dict[tuple[str, str], int] = {}
        for team in candidates:
            division = self.division[team]
            if (
                division not in best
                or self._division_rank[team] < self._division_rank[best[division]]
            ):
                best[division] = team
        return [t for t in candidates if t in best.values()]

    # Procedures

    def _division_steps(self) -> list[Step]:
        return [
            self._head_to_head,
            self._division_record,
            self._common_games,
            self._conference_record,
            self._strength_of_victory,
            self._strength_of_schedule,
            self._points_rank_in_conference,
            self._points_rank_in_league,
            self._net_points_common_games,
            self._net_points_all_games,
        ]

    def _wild_card_steps(self, *, two_clubs: bool) -> list[Step]:
        return [
            self._best_per_division,
            self._head_to_head if two_clubs else self._head_to_head_sweep,
            self._conference_record,
            self._common_games_wild_card,
            self._strength_of_victory,
            self._strength_of_schedule,
            self._points_rank_in_conference,
            self._points_rank_in_league,
            self._net_points_conference_games,
            self._net_points_all_games,
        ]

    @staticmethod
    def _pick(candidates: list[int], steps: Callable[[int], list[Step]]) -> int:
        """Best club of a tied group; steps(n) gives the procedure for n clubs."""
        candidates = list(candidates)
        while len(candidates) > 1:
            for step in steps(len(candidates)):
                survivors = step(candidates)
                if len(survivors) < len(candidates):
                    candidates = survivors
                    break  # restart at step 1 with the clubs left
            else:
                return min(candidates)  # coin toss
        return candidates[0]

    def _order(self, teams: list[int], steps: Callable[[int], list[Step]]) -> list[int]:
        """Sort by win percentage, then break each tie one club at a time."""
        ordered: list[int] = []
        for pct in sorted({self.win_pct(t) for t in teams}, reverse=True):
            tied = [t for t in teams if self.win_pct(t) == pct]
            while tied:
                best = self._pick(tied, steps)
                ordered.append(best)
                tied.remove(best)
        return ordered

    def division_order(self, conference: str, division: str) -> list[int]:
        """Clubs of a division from first to last."""
        teams = [t for t in self.teams if self.division[t] == (conference, division)]
        return self._order(teams, lambda _: self._division_steps())

    def conference_order(self, conference: str) -> list[int]:
        """Seeds 1-16: division winners first, then the other clubs."""
        divisions = sorted({d for c, d in self.division.values() if c == conference})
        winners = [self.division_order(conference, d)[0] for d in divisions]
        others = [
            t
            for t in self.teams
            if self.conference[t] == conference and t not in winners
        ]

        def steps(n: int) -> list[Step]:
            return self._wild_card_steps(two_clubs=n == 2)  # noqa: PLR2004

        return self._order(winners, steps) + self._order(others, steps)

    def table(self) -> pd.DataFrame:
        """One row per club with its records, indexed by team_id."""
        rows = []
        for team in self.teams:
            wins, losses, ties = self.record(team)
            div = self.record(team, self._division_mates(team))
            conf = self.record(team, self._conference_mates(team))
            rows.append(
                {
                    "team_id": team,
                    "conference": self.conference[team],
                    "division": self.division[team][1],
                    "Wins": wins,
                    "Losses": losses,
                    "Ties": ties,
                    "Win %": float(self.win_pct(team)),
                    "Div": _format_record(div),
                    "Conf": _format_record(conf),
                    "PF": sum(r.points_for for r in self.results[team]),
                    "PA": sum(r.points_against for r in self.results[team]),
                },
            )
        return pd.DataFrame(rows).set_index("team_id")


def _format_record(record: tuple[int, int, int]) -> str:
    wins, losses, ties = record
    return f"{wins}-{losses}-{ties}" if ties else f"{wins}-{losses}"

import pandas as pd
from sources.constants import GameStatus
from sources.sql import create_sql_engine, get_current_week, query_db
from sources.standings_rules import Standings, playoff_teams_per_conference
from sources.utils import display_table

import streamlit as st

sql_engine = create_sql_engine()
current_week, current_season, current_game_type = get_current_week()
FINISHED = str(int(GameStatus.FINISHED))
COLUMN_WIDTHS = [60, 200, 70, 70, 70, 90]

st.title("NFL Standings", anchor=False)


def load_seasons() -> list[int]:
    """Seasons with at least one finished regular-season game, newest first."""
    rows = query_db(
        sql_engine,
        """
        SELECT DISTINCT season FROM games
        WHERE game_type = 'regular-season' AND game_status = :finished
        ORDER BY season DESC
        """,
        finished=FINISHED,
    )
    return [int(row["season"]) for row in rows or []]


def load_data(season: int) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Finished regular-season games of a season, divisions and team names."""
    games_df = pd.DataFrame(
        query_db(
            sql_engine,
            """
            SELECT home_team_id, home_team_score, away_team_id, away_team_score
            FROM games
            WHERE season = :season AND game_type = 'regular-season'
              AND game_status = :finished
            """,
            season=season,
            finished=FINISHED,
        ),
    )
    divisions_df = pd.DataFrame(
        query_db(sql_engine, "SELECT team_id, conference, division FROM divisions"),
    )
    teams_df = pd.DataFrame(
        query_db(
            sql_engine,
            "SELECT t.team_id, t.name FROM teams t JOIN divisions d ON t.team_id = d.team_id",
        ),
    )
    return games_df, divisions_df, teams_df


def show_table(
    table: pd.DataFrame,
    order: list[int],
    highlight: int,
    highlight2: int | None = None,
) -> None:
    display_df = table.loc[order, ["name", "Wins", "Losses", "Ties", "Win %"]].rename(
        columns={"name": "Team"},
    )
    display_df["Win %"] = display_df["Win %"].map(
        lambda pct: f"{pct:.3f}".removeprefix("0"),
    )
    display_df.index = range(1, len(display_df) + 1)
    display_df.index.name = "Rank"
    display_table(
        display_df,
        highlight=highlight,
        highlight2=highlight2,
        column_widths=COLUMN_WIDTHS,
    )


seasons = load_seasons()
if not seasons:
    st.error("No games were played yet. Let's wait til the season starts.")
    st.stop()

season = st.selectbox(
    "Season",
    seasons,
    index=seasons.index(current_season) if current_season in seasons else 0,
)
games_data, divisions_data, teams_data = load_data(season)
standings = Standings(games_data, divisions_data)
standings_table = standings.table().join(teams_data.set_index("team_id"))

st.markdown(
    "Select an option below to view either the conference or division standings. "
    "Ties are broken with the official NFL tie-breaking procedures.",
)
view_mode = st.radio(
    "Select View Mode",
    ["Division Standings", "Conference Standings"],
)

st.divider()
st.header(view_mode, anchor=False)
st.divider()
cols = st.columns(2)
for col, conf in zip(cols, ["AFC", "NFC"], strict=True):
    with col:
        st.subheader(f"{conf} Conference", anchor=False)
        if view_mode == "Conference Standings":
            # Seeds 1-4 are the division winners, then the wild cards.
            show_table(
                standings_table,
                standings.conference_order(conf),
                highlight=4,
                highlight2=playoff_teams_per_conference(season),
            )
        else:
            divisions = sorted(
                divisions_data.loc[divisions_data["conference"] == conf, "division"]
                .unique()
                .tolist(),
            )
            for division in divisions:
                st.subheader(f"{conf} {division}", anchor=False)
                show_table(
                    standings_table,
                    standings.division_order(conf, division),
                    highlight=1,
                )

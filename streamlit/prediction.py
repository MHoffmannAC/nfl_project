import pickle
import random
from pathlib import Path

import dill
import numpy as np
import pandas as pd
from sources.long_queries import query_plays
from sources.plots import (
    display_tree,
    plot_play_probabilities,
    plot_points,
    plot_win_probabilities,
    prune_duplicate_leaves,
)
from sources.sql import (
    create_sql_engine,
    get_current_week,
    get_existing_ids,
    query_db,
    update_running_game,
    update_week,
)
from sqlalchemy.engine import Engine

import streamlit as st

sql_engine = create_sql_engine()


def create_random_play_data(season: int, sql_engine: Engine) -> None:
    teams = pd.DataFrame(
        query_db(
            sql_engine,
            "SELECT abbreviation, name FROM teams WHERE team_id NOT IN (-2, -1, 31, 32, 38);",
        ),
    )
    home_team = teams.sample(1).iloc[0].to_dict()
    away_team = (
        teams.loc[teams["abbreviation"] != home_team["abbreviation"]]
        .sample(1)
        .iloc[0]
        .to_dict()
    )
    week = random.SystemRandom().randint(1, 18)
    quarter = random.SystemRandom().randint(1, 4)
    clock_seconds = random.SystemRandom().randint(0, 900)
    total_time_left = (4 - quarter) * 900 + clock_seconds

    offense_at_home = random.SystemRandom().choice([0, 1])

    down = random.SystemRandom().randint(1, 4)
    distance = random.SystemRandom().randint(1, 10)
    yards_to_endzone = random.SystemRandom().randint(1, 99)

    # Score
    home_score = random.SystemRandom().randint(0, 35)
    away_score = random.SystemRandom().randint(0, 35)
    score_diff = home_score - away_score

    # Standings generation
    home_wins = random.SystemRandom().randint(0, 17)
    home_losses = week - home_wins - random.SystemRandom().randint(0, 1)
    away_wins = random.SystemRandom().randint(0, 17)
    away_losses = week - away_wins - random.SystemRandom().randint(0, 1)

    home_home_wins = random.SystemRandom().randint(0, home_wins) if home_wins > 0 else 0
    home_road_wins = home_wins - home_home_wins
    home_home_losses = (
        random.SystemRandom().randint(0, home_losses) if home_losses > 0 else 0
    )
    home_road_losses = home_losses - home_home_losses

    away_home_wins = random.SystemRandom().randint(0, away_wins) if away_wins > 0 else 0
    away_road_wins = away_wins - away_home_wins
    away_home_losses = (
        random.SystemRandom().randint(0, away_losses) if away_losses > 0 else 0
    )
    away_road_losses = away_losses - away_home_losses

    standings = {
        "standing_home_overall_win": home_wins,
        "standing_home_home_win": home_home_wins,
        "standing_home_road_win": home_road_wins,
        "standing_home_overall_loss": home_losses,
        "standing_home_home_loss": home_home_losses,
        "standing_home_road_loss": home_road_losses,
        "standing_away_overall_win": away_wins,
        "standing_away_home_win": away_home_wins,
        "standing_away_road_win": away_road_wins,
        "standing_away_overall_loss": away_losses,
        "standing_away_home_loss": away_home_losses,
        "standing_away_road_loss": away_road_losses,
    }

    play_data = {
        "quarter": quarter,
        "clock_seconds": clock_seconds,
        "offenseAtHome": offense_at_home,
        "next_down": down,
        "next_distance": distance,
        "next_yardsToEndzone": yards_to_endzone,
        "possessionChange": 0,
        "season": season,
        "game_type": "regular-season",
        "week": week,
        "homeScore": home_score,
        "awayScore": away_score,
        "scoreDiff": score_diff,
        **standings,
        "homeAbr": home_team["abbreviation"],
        "awayAbr": away_team["abbreviation"],
        "homeName": home_team["name"],
        "awayName": away_team["name"],
        "totalTimeLeft": total_time_left,
        "completionRate": round(random.SystemRandom().uniform(0.5, 0.75), 2),
        "passToRushRatio": round(random.SystemRandom().uniform(0.8, 1.5), 2),
    }

    st.session_state["play_data"] = play_data
    st.rerun()


st.markdown(
    """
    <style>
        .custom-code {
            color: #ffffff !important;  /* White text */
            background-color: #800020;  /* Dark background */
            padding: 3px 6px !important;
            border-radius: 5px !important;
            font-family: 'Courier New', Courier, monospace !important;
        }
        .st-emotion-cache-1jyaehf {
            color: #ffffff !important;  /* White text */
            background-color: #800020;  /* Dark background */
            padding: 3px 6px !important;
            border-radius: 5px !important;
            font-family: 'Courier New', Courier, monospace !important;
        }
        .st-emotion-cache-mka0c2 {
            color: #ffffff !important;  /* White text */
        }
    </style>
""",
    unsafe_allow_html=True,
)

week, season, game_type = get_current_week()


@st.cache_resource(show_spinner=False)
def update_week_cached(
    week: int,
    season: int,
    game_type: str,
    _sql_engine: Engine,
) -> None:
    update_week(week, season, game_type, sql_engine)


def display_buttons(position: str) -> None:
    if st.button("Update latest play", key=f"restart{position}"):
        with st.spinner("Updating latest play..."):
            update_running_game(play_data["game_id"], sql_engine)
        st.rerun()
    st.write(
        "Updating the latest play relies on the update of the ESPN database. In case they are falling behind, feel free to modify the game situation manually.",
    )
    if st.button("Modify manually", key=f"manual{position}"):
        st.session_state["choice"] = "User Input (Full)"
        st.rerun()


# Main Page
st.title("NFL Predictor", anchor=False)

if ("game" in st.query_params) and (st.query_params["game"] != "None"):
    raw_game = st.query_params.get("game")
    try:
        game_id = int(raw_game)
    except (TypeError, ValueError):
        st.error("Invalid game id in query params.")
    else:
        selected_rows = query_db(
            sql_engine,
            "SELECT name FROM games WHERE game_id = :game_id",
            game_id=game_id,
        )
        if selected_rows:
            selected_game = selected_rows[0]["name"]
            st.session_state["choice"] = "Live Game"
            st.session_state["game_name_selected"] = selected_game
            st.query_params.game = "None"


if "choice" not in st.session_state:
    st.session_state["choice"] = None
# Main st.session_state["choice"] buttons
choice = st.segmented_control(
    "Choose an option:",
    ["Live Game", "User Input (Full)", "User Input (Tree)"],
    default=st.session_state["choice"],
    selection_mode="single",
)

if choice != st.session_state["choice"]:
    st.session_state["choice"] = choice
    if choice != "Live Game":
        if "game_name_selected" in st.session_state:
            del st.session_state["game_name_selected"]
        if "play_data" in st.session_state:
            del st.session_state["play_data"]
    st.rerun()

if st.session_state["choice"] == "Live Game":
    # Live Game Page

    play_data = {"next_down": 0}  # dummy

    with st.spinner("Updating Database"):
        update_week_cached(week, season, game_type, sql_engine)
        running_games = query_db(
            sql_engine, "SELECT * FROM games WHERE game_status = '2';"
        )

    st.subheader("Live Game", anchor=False)
    game_mapping = {game["name"]: game for game in running_games}
    game_mapping[None] = None
    if "game_name_selected" not in st.session_state:
        st.session_state["game_name_selected"] = None
    st.session_state["game_name_selected"] = st.selectbox(
        "Games",
        options=[i["name"] for i in running_games],
        index=None
        if st.session_state["game_name_selected"] is None
        else [i["name"] for i in running_games].index(
            st.session_state["game_name_selected"],
        ),
        placeholder="Please select a game",
    )
    game_selected = game_mapping[st.session_state["game_name_selected"]]
    if len(running_games) == 0:
        st.error(
            "There isn't any game running right now. Please check back when the next one begins.",
        )
        if st.button("Refresh"):
            st.rerun()
    if game_selected:
        query = query_plays(game_selected["game_id"])
        plays = query_db(sql_engine, query)
        plays_df = pd.DataFrame(plays)
        plays_df["completionRate"] = plays_df["completionRate"].fillna(0.7)
        plays_df["passToRushRatio"] = plays_df["passToRushRatio"].fillna(1)
        plays_df = plays_df.loc[plays_df["next_down"] > 0]
        play_data = plays_df.iloc[-1]
        st.session_state["play_data"] = play_data
        if play_data["next_down"] < 1:
            col1, _, col3 = st.columns(3)
            with col1:
                st.write("Next play is a PAT or 2PT attempt. No model for this yet!")
            with col3:
                display_buttons("PAT")

elif st.session_state["choice"] == "User Input (Full)":
    if "play_data" in st.session_state:
        play_data = st.session_state["play_data"]
    else:
        play_data = {
            "quarter": 1,
            "clock_seconds": 900,
            "offenseAtHome": 1,
            "possessionChange": 0,
            "down": 1,
            "next_down": 1,
            "distance": 10,
            "next_distance": 10,
            "yardsToEndzone": 70,
            "next_yardsToEndzone": 70,
            "season": season,
            "game_type": "regular-season",
            "week": week,
            "homeScore": 0,
            "awayScore": 0,
            "scoreDiff": 0,
            "standing_home_overall_win": 0,
            "standing_home_home_win": 0,
            "standing_home_road_win": 0,
            "standing_home_overall_loss": 0,
            "standing_home_home_loss": 0,
            "standing_home_road_loss": 0,
            "standing_away_overall_win": 0,
            "standing_away_home_win": 0,
            "standing_away_road_win": 0,
            "standing_away_overall_loss": 0,
            "standing_away_home_loss": 0,
            "standing_away_road_loss": 0,
            "homeAbr": "ATL",
            "awayAbr": "BUF",
            "homeName": "Atlanta Falcons",
            "awayName": "Buffalo Bills",
            "totalTimeLeft": 3600,
            "completionRate": 0.7,
            "passToRushRatio": 1,
        }

if (st.session_state["choice"] == "User Input (Full)") or (
    (st.session_state["choice"] == "Live Game") and (play_data["next_down"] > 0)
):
    # Reset to default function
    clock_seconds = play_data["clock_seconds"]
    minutes = clock_seconds // 60
    seconds = clock_seconds % 60
    input_time = f"{int(minutes):02}:{int(seconds):02}"

    # Use columns to ensure inputs are half-width
    col1, col2, col3 = st.columns(3)

    with col1:
        game_type = st.radio(
            "Game Type",
            ["Regular", "Postseason"],
            index=0 if play_data["game_type"] == "regular-season" else 1,
            disabled=(st.session_state["choice"] == "Live Game"),
        )
    with col2:
        season = st.selectbox(
            "Season",
            options=range(2009, play_data["season"] + 1),
            index=list(range(2009, play_data["season"] + 1)).index(play_data["season"]),
            disabled=(st.session_state["choice"] == "Live Game"),
        )
        week_options = (
            list(range(1, 19))
            if game_type == "Regular"
            else ["SuperBowl", "ConfChamp", "DivRound", "WildCard"]
        )
        try:
            week = st.selectbox(
                "Week",
                options=week_options,
                index=week_options.index(play_data["week"]),
                disabled=(st.session_state["choice"] == "Live Game"),
            )
        except:
            week = st.selectbox(
                "Week",
                options=week_options,
                disabled=(st.session_state["choice"] == "Live Game"),
            )
        if isinstance(week, str):
            week_mapping = {
                "SuperBowl": 5,
                "ConfChamp": 3,
                "DivRound": 2,
                "WildCard": 1,
            }
            week = week_mapping[week]

    if st.session_state["choice"] == "Live Game":
        with col3:
            display_buttons("top")

    st.divider()

    col1, col2, _ = st.columns(3)

    all_teams = list(get_existing_ids(sql_engine, "teams", "name"))
    team_to_abr = {
        i["name"]: i["abbreviation"]
        for i in query_db(sql_engine, "SELECT abbreviation, name FROM teams;")
    }
    team_to_color = {
        i["name"]: i["color"]
        for i in query_db(sql_engine, "SELECT color, name FROM teams;")
    }

    with col1:
        home_team = st.selectbox(
            "Select Home Team",
            options=all_teams,
            index=all_teams.index(play_data["homeName"]),
            disabled=(st.session_state["choice"] == "Live Game"),
        )
        home_score = st.number_input(
            "Home Team Score",
            min_value=0,
            step=1,
            value=play_data["homeScore"],
            disabled=(st.session_state["choice"] == "Live Game"),
        )

    with col2:
        away_team = st.selectbox(
            "Select Away Team",
            options=all_teams,
            index=all_teams.index(play_data["awayName"]),
            disabled=(st.session_state["choice"] == "Live Game"),
        )
        away_score = st.number_input(
            "Away Team Score",
            min_value=0,
            step=1,
            value=play_data["awayScore"],
            disabled=(st.session_state["choice"] == "Live Game"),
        )

    st.divider()

    col1, col2, _ = st.columns(3)
    with col1:
        quarter = st.slider(
            "Quarter",
            min_value=1,
            max_value=4,
            step=1,
            value=play_data["quarter"],
            disabled=(st.session_state["choice"] == "Live Game"),
        )
    with col2:
        time = st.text_input(
            "Time (format mm:ss)",
            value=input_time,
            disabled=(st.session_state["choice"] == "Live Game"),
        )
        try:
            minutes_str, seconds_str = time.split(":")
            minutes = int(minutes_str)
            seconds = int(seconds_str)
            clock_seconds = minutes * 60 + seconds
        except ValueError:
            st.error("Invalid time format. Please enter in mm:ss format.")

    st.divider()

    col1, col2, _ = st.columns(3)
    with col1:
        team_possession = st.radio(
            "Team in Possession",
            options=[home_team, away_team],
            index=1
            if (play_data["offenseAtHome"] == play_data["possessionChange"])
            else 0,
            disabled=(st.session_state["choice"] == "Live Game"),
        )
        yards_to_endzone = st.slider(
            "Yards to Endzone",
            min_value=1,
            max_value=100,
            step=1,
            value=play_data["next_yardsToEndzone"],
            disabled=(st.session_state["choice"] == "Live Game"),
        )
    with col2:
        down = st.slider(
            "Down",
            min_value=1,
            max_value=4,
            step=1,
            value=play_data["next_down"],
            disabled=(st.session_state["choice"] == "Live Game"),
        )
        yards_for_first = st.number_input(
            "Yards for 1st",
            min_value=1,
            step=1,
            value=play_data["next_distance"],
            disabled=(st.session_state["choice"] == "Live Game"),
        )

    st.divider()

    if "display_standings" not in st.session_state:
        st.session_state["display_standings"] = False

    if st.session_state["choice"] != "Live Game":
        col1, _, _ = st.columns(3)
        with col1:
            if st.session_state["display_standings"]:
                toggle_text = "Toggle to hide standings"
            else:
                toggle_text = "Toggle to display standings"

            standings_toggled = st.toggle(
                toggle_text,
                value=st.session_state["display_standings"],
            )

        if standings_toggled != st.session_state["display_standings"]:
            st.session_state["display_standings"] = standings_toggled
            st.rerun()

    if st.session_state["display_standings"]:
        col1, col2, _ = st.columns(3)

        with col1:
            standing_home_overall_win = st.number_input(
                "Home Team Overall Wins",
                min_value=0,
                step=1,
                value=play_data["standing_home_overall_win"],
                disabled=(st.session_state["choice"] == "Live Game"),
            )
            standing_home_overall_loss = st.number_input(
                "Home Team Overall Losses",
                min_value=0,
                step=1,
                value=play_data["standing_home_overall_loss"],
                disabled=(st.session_state["choice"] == "Live Game"),
            )
            standing_home_home_win = st.number_input(
                "Home Team Wins at Home",
                min_value=0,
                step=1,
                value=play_data["standing_home_home_win"],
                disabled=(st.session_state["choice"] == "Live Game"),
            )
            standing_home_home_loss = st.number_input(
                "Home Team Losses at Home",
                min_value=0,
                step=1,
                value=play_data["standing_home_home_loss"],
                disabled=(st.session_state["choice"] == "Live Game"),
            )
            standing_home_road_win = st.number_input(
                "Home Team Wins on Road",
                min_value=0,
                step=1,
                value=play_data["standing_home_road_win"],
                disabled=(st.session_state["choice"] == "Live Game"),
            )
            standing_home_road_loss = st.number_input(
                "Home Team Losses on Road",
                min_value=0,
                step=1,
                value=play_data["standing_home_road_loss"],
                disabled=(st.session_state["choice"] == "Live Game"),
            )

        with col2:
            # Away Team Standings (depending on offenseAtHome)
            standing_away_overall_win = st.number_input(
                "Away Team Overall Wins",
                min_value=0,
                step=1,
                value=play_data["standing_away_overall_win"],
                disabled=(st.session_state["choice"] == "Live Game"),
            )
            standing_away_overall_loss = st.number_input(
                "Away Team Overall Losses",
                min_value=0,
                step=1,
                value=play_data["standing_away_overall_loss"],
                disabled=(st.session_state["choice"] == "Live Game"),
            )
            standing_away_home_win = st.number_input(
                "Away Team Wins at Home",
                min_value=0,
                step=1,
                value=play_data["standing_away_home_win"],
                disabled=(st.session_state["choice"] == "Live Game"),
            )
            standing_away_home_loss = st.number_input(
                "Away Team Losses at Home",
                min_value=0,
                step=1,
                value=play_data["standing_away_home_loss"],
                disabled=(st.session_state["choice"] == "Live Game"),
            )
            standing_away_road_win = st.number_input(
                "Away Team Wins on Road",
                min_value=0,
                step=1,
                value=play_data["standing_away_road_win"],
                disabled=(st.session_state["choice"] == "Live Game"),
            )
            standing_away_road_loss = st.number_input(
                "Away Team Losses on Road",
                min_value=0,
                step=1,
                value=play_data["standing_away_road_loss"],
                disabled=(st.session_state["choice"] == "Live Game"),
            )
    else:
        standing_home_overall_win = play_data["standing_home_overall_win"]
        standing_home_home_win = play_data["standing_home_home_win"]
        standing_home_road_win = play_data["standing_home_road_win"]
        standing_home_overall_loss = play_data["standing_home_overall_loss"]
        standing_home_home_loss = play_data["standing_home_home_loss"]
        standing_home_road_loss = play_data["standing_home_road_loss"]
        standing_away_overall_win = play_data["standing_away_overall_win"]
        standing_away_home_win = play_data["standing_away_home_win"]
        standing_away_road_win = play_data["standing_away_road_win"]
        standing_away_overall_loss = play_data["standing_away_overall_loss"]
        standing_away_home_loss = play_data["standing_away_home_loss"]
        standing_away_road_loss = play_data["standing_away_road_loss"]

    st.divider()

    prediction_data = {
        "quarter": quarter,
        "clock_seconds": clock_seconds,
        "offenseAtHome": 1 if team_possession == home_team else 0,
        "down": down,
        "distance": yards_for_first,
        "yardsToEndzone": yards_to_endzone,
        "season": season,
        "game_type": "regular-season" if game_type == "Regular" else "post-season",
        "week": week,
        "homeScore": home_score,
        "awayScore": away_score,
        "offenseScore": home_score if team_possession == home_team else away_score,
        "defenseScore": away_score if team_possession == home_team else home_score,
        "scoreDiff": home_score - away_score,
        "standing_offense_overall_win": standing_home_overall_win
        if team_possession == home_team
        else standing_away_overall_win,
        "standing_offense_home_win": standing_home_home_win
        if team_possession == home_team
        else standing_away_home_win,
        "standing_offense_road_win": standing_home_road_win
        if team_possession == home_team
        else standing_away_road_win,
        "standing_offense_overall_loss": standing_home_overall_loss
        if team_possession == home_team
        else standing_away_overall_loss,
        "standing_offense_home_loss": standing_home_home_loss
        if team_possession == home_team
        else standing_away_home_loss,
        "standing_offense_road_loss": standing_home_road_loss
        if team_possession == home_team
        else standing_away_road_loss,
        "standing_defense_overall_win": standing_away_overall_win
        if team_possession == home_team
        else standing_home_overall_win,
        "standing_defense_home_win": standing_away_home_win
        if team_possession == home_team
        else standing_home_home_win,
        "standing_defense_road_win": standing_away_road_win
        if team_possession == home_team
        else standing_home_road_win,
        "standing_defense_overall_loss": standing_away_overall_loss
        if team_possession == home_team
        else standing_home_overall_loss,
        "standing_defense_home_loss": standing_away_home_loss
        if team_possession == home_team
        else standing_home_home_loss,
        "standing_defense_road_loss": standing_away_road_loss
        if team_possession == home_team
        else standing_home_road_loss,
        "standing_home_overall_win": standing_home_overall_win,
        "standing_home_home_win": standing_home_home_win,
        "standing_home_road_win": standing_home_road_win,
        "standing_home_overall_loss": standing_home_overall_loss,
        "standing_home_home_loss": standing_home_home_loss,
        "standing_home_road_loss": standing_home_road_loss,
        "standing_away_overall_win": standing_away_overall_win,
        "standing_away_home_win": standing_away_home_win,
        "standing_away_road_win": standing_away_road_win,
        "standing_away_overall_loss": standing_away_overall_loss,
        "standing_away_home_loss": standing_away_home_loss,
        "standing_away_road_loss": standing_away_road_loss,
        "homeAbr": team_to_abr[home_team],
        "awayAbr": team_to_abr[away_team],
        "offenseAbr": team_to_abr[home_team]
        if team_possession == home_team
        else team_to_abr[away_team],
        "defenseAbr": team_to_abr[away_team]
        if team_possession == home_team
        else team_to_abr[home_team],
        "totalTimeLeft": (clock_seconds + (4 - quarter) * 15 * 60),
        "completionRate": play_data["completionRate"],
        "passToRushRatio": play_data["passToRushRatio"],
    }

    pkl_path = Path("streamlit/sources/nn_classifier.pkl")
    with pkl_path.open("rb") as f:
        nn_classifier = dill.load(f)  # TODO: replace with joblib # noqa: S301
    pkl_path = Path("streamlit/sources/nn_encoder.pkl")
    with pkl_path.open("rb") as f:
        nn_encoder = dill.load(f)  # TODO: replace with joblib # noqa: S301

    try:
        class_probabilities = nn_classifier.predict_proba(
            pd.DataFrame.from_dict(prediction_data, orient="index").T,
        )
    except:
        st.rerun()

    (
        col1,
        col2,
    ) = st.columns(2, vertical_alignment="top", gap="large")
    with col1:
        st.subheader("Play probabilities:", anchor=False)
        plot_play_probabilities(nn_encoder.categories_[0], class_probabilities)

    pkl_path = Path("streamlit/sources/nn_regressor.pkl")
    with pkl_path.open("rb") as f:
        nn_regressor = dill.load(f)  # TODO: replace with joblib # noqa: S301
    st.divider()
    if st.session_state["choice"] == "Live Game":
        with col2:
            display_buttons("bottom")
        col1, col2 = st.columns(2)
        with col1:
            st.subheader("Win probabilities:", anchor=False)
            win_probabilities = nn_regressor.predict(plays_df)
            plot_win_probabilities(
                plays_df["totalTimeLeft"],
                win_probabilities[:, 0],
                plays_df["homeColor"].to_numpy()[0],
                plays_df["awayColor"].to_numpy()[0],
                plays_df["homeName"].to_numpy()[0],
                plays_df["awayName"].to_numpy()[0],
            )
        with col2:
            st.subheader("Scores:", anchor=False)
            plot_points(
                plays_df["totalTimeLeft"],
                plays_df["homeScore"],
                plays_df["awayScore"],
                plays_df["homeColor"].to_numpy()[0],
                plays_df["awayColor"].to_numpy()[0],
                plays_df["homeName"].to_numpy()[0],
                plays_df["awayName"].to_numpy()[0],
            )
    else:
        with col2:
            if st.button("Create Random Situation"):
                create_random_play_data(season, sql_engine)
        st.subheader("Win probabilities:", anchor=False)
        probabilities = nn_regressor.predict(
            pd.DataFrame.from_dict(prediction_data, orient="index").T,
        )

        home_prob = probabilities[0][0] * 100
        away_prob = probabilities[0][1] * 100
        tie_prob = probabilities[0][2] * 100

        def render_side(
            prob: float,
            color: str,
            left_text: str = "",
            right_text: str = "",
            *,
            show_text: bool | None = None,
        ) -> str:
            if show_text is None:
                show_text = True
            if not show_text:
                return f'<div style="flex:{prob}; background-color:{color}; overflow:hidden;"></div>'
            return (
                f'<div style="flex:{prob}; background-color:{color}; display:flex; '
                f"justify-content:space-between; align-items:center; padding:0 8px; "
                f'color:white; font-weight:bold;">'
                f'<span style="text-align:left;">{left_text}</span>'
                f'<span style="text-align:right;">{right_text}</span>'
                f"</div>"
            )

        home_html = render_side(
            prob=home_prob,
            color=f"#{team_to_color[home_team]}",
            left_text=team_to_abr[home_team],
            right_text=f"{home_prob:.0f}%",
            show_text=home_prob > 10,  # noqa: PLR2004
        )

        tie_html = render_side(prob=tie_prob, color="#444444", show_text=False)

        away_html = render_side(
            prob=away_prob,
            color=f"#{team_to_color[away_team]}",
            left_text=f"{away_prob:.0f}%",
            right_text=team_to_abr[away_team],
            show_text=away_prob > 10,  # noqa: PLR2004
        )

        bar_html = f'<div style="display:flex; height:40px; width:50%; border-radius:8px; overflow:hidden; border:1px solid #ccc; gap:1px; background-color:white;">{home_html}{away_html}</div>'

        st.markdown(bar_html, unsafe_allow_html=True)


if st.session_state["choice"] == "User Input (Tree)":
    with st.spinner("Planting Tree..."):
        pkl_path = Path("streamlit/sources/decision_tree_model.pkl")
        with pkl_path.open("rb") as f:
            clf = pickle.load(f)  # TODO: replace with joblib # noqa: S301
            prune_duplicate_leaves(clf.named_steps["classifier"])

    st.header("Interactive Decision Tree Classifier", anchor=False)

    if "current_node" not in st.session_state:
        st.session_state.current_node = 0  # Start at root
        st.session_state.path = []  # Store path decisions

    tree = clf.named_steps["classifier"].tree_
    current_node = st.session_state.current_node

    class_probabilities = (
        tree.value[current_node].flatten() / tree.value[current_node].sum()
    )
    predicted_class = np.argmax(class_probabilities)

    col1, col2 = st.columns(2, vertical_alignment="center")
    with col1:
        # Check if the current node is a leaf
        if (
            tree.children_left[current_node] == -1
            and tree.children_right[current_node] == -1
        ):
            st.success(
                f"The most likely next play is a &nbsp;&nbsp;&nbsp; **{clf.classes_[predicted_class]}** &nbsp;&nbsp;&nbsp; with a probability of &nbsp;&nbsp;&nbsp; **{round(class_probabilities[predicted_class] * 100)}%**",
            )

            if st.button("Restart"):
                st.session_state.current_node = 0
                st.session_state.path = []
                st.rerun()

        else:
            feature = tree.feature[current_node]
            threshold = tree.threshold[current_node]
            feature_name = (
                clf.named_steps["preprocessing"]
                .get_feature_names_out()[feature]
                .replace("num_pipe__", "")
                .replace("cat_pipe__", "")
            )

            # Display the decision
            st.markdown(
                f"Is&nbsp;&nbsp; <span class='custom-code'>{feature_name}</span> &nbsp; <= &nbsp; {threshold}?",
                unsafe_allow_html=True,
            )

            # Checkbox for each decision
            if st.checkbox(
                f"Yes:&nbsp;  {feature_name}  <=&nbsp; {threshold}",
                key=f"left_{current_node}",
            ):
                next_node = tree.children_left[current_node]
                st.session_state.path.append(
                    [feature_name, threshold, True, current_node],
                )
                st.session_state.current_node = next_node
                st.rerun()

            if st.checkbox(
                f"No:&nbsp;&nbsp;  {feature_name}  >&nbsp; {threshold}",
                key=f"right_{current_node}",
            ):
                next_node = tree.children_right[current_node]
                st.session_state.path.append(
                    [feature_name, threshold, False, current_node],
                )
                st.session_state.current_node = next_node
                st.rerun()

    with col2:
        plot_play_probabilities(clf.classes_, class_probabilities)

    if "show_tree" not in st.session_state:
        st.session_state["show_tree"] = False

    if st.session_state["show_tree"]:
        toggle_text = "Toggle to hide Tree Visualization"
    else:
        toggle_text = "Toggle to show Tree Visualization"

    toggled = st.toggle(
        toggle_text,
        value=st.session_state["show_tree"],
    )

    if toggled != st.session_state["show_tree"]:
        st.session_state["show_tree"] = toggled
        st.rerun()
    elif toggled:
        dtree = clf.named_steps["classifier"]
        feature_names = clf.named_steps["preprocessing"].get_feature_names_out()
        display_tree(
            dtree,
            feature_names,
            highlight=[i[3] for i in st.session_state.path] + [current_node],
        )
    else:
        st.write("Path through the tree:")
        for step in st.session_state.path:
            st.markdown(
                f"{step[0]}&nbsp;&nbsp;&nbsp;<=&nbsp;&nbsp;&nbsp;{step[1]}&nbsp;?&nbsp;&nbsp; {':green-badge[:material/check: True]' if step[2] else ':red-badge[:material/close_small: False]'}",
            )

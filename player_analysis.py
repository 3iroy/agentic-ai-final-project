"""Player comparison using actual box scores and the existing Fantasy Agent formulas."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from nba_fantasy.espn import ToolError, build_rankings, fetch_projections, normalize_name, validate_weights
from nba_fantasy.gamelog import classify, compare, fetch_game_log, parse_games, rounded, summarize, today_et

TeamFocus = Literal["spacing", "playmaking", "rebounding", "efficiency"]
TEAM_FOCUS = {
    "spacing": ("Space the floor", "3PA", "3-point attempts/game",
                "Watch where the player moves after passing and when they relocate before the catch.",
                "We want to improve catch-and-shoot spacing and relocation after passes."),
    "playmaking": ("Create shots for teammates", "AST", "Assists/game",
                   "Watch how the ball handler draws help and where the outlet shows before the pass.",
                   "We want better outlet passing and decision-making when a ball handler gets trapped."),
    "rebounding": ("Finish defensive possessions", "REB", "Total rebounds/game",
                   "Watch who makes first contact on a shot and how teammates cover long rebounds. Total rebounds include both ends.",
                   "We give up second chances. Build a practice around boxing out and securing defensive rebounds."),
    "efficiency": ("Improve shooting choices", "effective_fg_percentage", "Effective field goal %",
                   "Watch which attempts came from an advantage. Effective FG% credits threes but does not include free throws or shot difficulty.",
                   "We want to practice choosing between an open shot and an extra pass."),
}
DEFAULT_WEIGHTS = {
    "PTS": 1, "REB": 1, "AST": 2, "STL": 4, "BLK": 4, "TO": -2,
    "FGM": 2, "FGA": -1, "FTM": 1, "FTA": -1, "3PM": 1,
}
ALIASES = {
    "stephcurry": "stephencurry",
    "\u5e93\u91cc": "stephencurry",
    "\u8a79\u59c6\u65af": "lebronjames",
    "\u7ea6\u57fa\u5947": "nikolajokic",
    "\u4e1c\u5951\u5947": "lukadoncic",
}


class PlayerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    players: list[str] = Field(min_length=1, max_length=2)
    season: int = Field(ge=2020, le=2035)
    as_of: date | None = None
    team_focus: TeamFocus = "spacing"
    my_style: str = Field(default="", max_length=650)
    weights: dict[str, float] = Field(default_factory=lambda: DEFAULT_WEIGHTS.copy(), max_length=15)

    @field_validator("weights", mode="before")
    @classmethod
    def numeric_scoring_only(cls, weights):
        if not isinstance(weights, dict) or any(type(value) not in (int, float) for value in weights.values()):
            raise ValueError("Use numeric scoring weights.")
        return weights

    @field_validator("players")
    @classmethod
    def check_names(cls, names):
        if any(not 2 <= len(name.strip()) <= 100 for name in names):
            raise ValueError("Provide up to two NBA player names.")
        return [name.strip() for name in names]


class StyleLesson(BaseModel):
    player: str = Field(max_length=100)
    comparison: str = Field(min_length=1, max_length=380)
    technique: str = Field(min_length=1, max_length=240)
    practice_tip: str = Field(min_length=1, max_length=350)
    source_id: str | None
    evidence_quote: str | None = Field(max_length=190)


def resolve_players(pool, names):
    players = [row.get("player", row) for row in pool]
    players = [player for player in players if isinstance(player, dict) and
               isinstance(player.get("fullName"), str) and type(player.get("id")) is int]
    resolved = []
    for query in names:
        key = normalize_name(query)
        key = ALIASES.get(key, key)
        matches = {player["id"]: player for player in players if normalize_name(player["fullName"]) == key}
        if len(matches) != 1:
            raise ToolError("PLAYER_NOT_FOUND", f"Could not find one ESPN player named {query}.",
                            "Check the spelling and use the full name shown by ESPN.")
        player, = matches.values()
        if player["id"] in {row["id"] for row in resolved}:
            raise ToolError("DUPLICATE_PLAYER", "Choose two different players to compare.", "Remove the duplicate name.")
        resolved.append(player)
    return resolved


def summarize_box(games, weights):
    summary = summarize(games, weights)
    stats = summary["stats_per_game"]
    summary["effective_fg_percentage"] = ((stats["FGM"] + .5 * stats["3PM"]) / stats["FGA"] * 100
                                          if stats["FGA"] else None)
    return summary


def player_box(player, season, cutoff, weights, projections):
    player_id = player["id"]
    data, fetched_at, _ = fetch_game_log(player_id, season)
    games, _ = parse_games(data, season, cutoff, weights)
    if not games:
        raise ToolError("NO_GAMES_BEFORE_CUTOFF",
                        f"No played regular-season games for {player['fullName']} through {cutoff}.",
                        "Pick a later cutoff or another season.")
    season_box = summarize_box(games, weights)
    recent = summarize_box(games[-10:], weights)
    trend = None
    if len(games) >= 20:
        baseline = summarize_box(games[:-10], weights)
        changes = compare(recent, baseline)
        signal, reason = classify(changes)
        trend = {"signal": signal, "reason": reason, "baseline": baseline,
                 "fantasy_points_change_percent": changes["fantasy_points_percent"]}
    projection = projections.get(player_id)
    projection = ({key: projection[key] for key in (
        "rank", "projected_games", "projected_fantasy_points_per_game",
    )} if projection is not None else None)
    return {
        "name": player["fullName"],
        "season_stats": season_box,
        "recent_stats": recent,
        "recent_four": summarize_box(games[-4:], weights),
        "trend": trend,
        "projection": projection,
        "source": {
            "url": f"https://www.espn.com/nba/player/gamelog/_/id/{player_id}?season={season}",
            "fetched_at_utc": fetched_at,
        },
    }


def coaching_reference(focus: TeamFocus, players: list[dict]) -> dict:
    title, key, label, watch, prompt = TEAM_FOCUS[focus]
    references = []
    for player in players:
        season_box = player["season_stats"]
        value = season_box.get(key) if key == "effective_fg_percentage" else season_box["stats_per_game"].get(key)
        references.append({"player": player["name"], "value": value, "games": season_box["games"]})
    return {"focus": title, "stat": label, "references": references, "watch": watch, "practice_prompt": prompt}


def analyze_players(request: PlayerRequest) -> dict:
    weights = validate_weights(request.weights)
    today = today_et()
    start, end = date(request.season - 1, 7, 1), date(request.season, 6, 30)
    cutoff = request.as_of or min(today, end)
    if not start <= cutoff <= min(today, end):
        raise ToolError("INVALID_CUTOFF", "The cutoff must be a past or current date in the selected season.",
                        "Choose a date between July 1 and June 30 for that season.")
    pool, projection_fetched_at, _ = fetch_projections(request.season)
    selected = resolve_players(pool, request.players)
    # Historical as-of reports use the pool only for identity. Current projections
    # are displayed separately to avoid leaking future knowledge into a historical report.
    rankings, _ = build_rankings(pool, request.season, weights) if cutoff == today else ([], 0)
    projections = {row["player_id"]: row for row in rankings}
    with ThreadPoolExecutor(max_workers=len(selected)) as executor:
        jobs = [executor.submit(player_box, player, request.season, cutoff, weights, projections) for player in selected]
        results = [job.result() for job in jobs]
    return rounded({
        "season": request.season,
        "as_of": cutoff.isoformat(),
        "weights": weights,
        "players": results,
        "team_reference": coaching_reference(request.team_focus, results),
        "projection_source": {"url": "https://fantasy.espn.com/basketball/players/projections",
                              "fetched_at_utc": projection_fetched_at} if projections else None,
    })

"""Rank a coach-supplied Fantasy waiver shortlist and expose injury context separately."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from statistics import mean
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from nba_fantasy.espn import POSITIONS, SLOTS, ToolError, build_rankings, fetch_projections, validate_weights
from nba_fantasy.gamelog import fetch_game_log, parse_games, rounded, today_et
from nba_fantasy.team import team_roster
from player_analysis import DEFAULT_WEIGHTS, resolve_players


Position = Literal["PG", "SG", "SF", "PF", "C"]
OUT_STATUSES = {"out", "injured reserve", "suspension", "suspended"}
INJURED_STATUSES = OUT_STATUSES - {"suspension", "suspended"}
UNCERTAIN_STATUSES = {"day-to-day", "questionable", "doubtful", "probable", "game-time decision"}


class WaiverCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=100)
    playable_games: int | None = Field(default=None, ge=0, le=7, strict=True)


class WaiverRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    season: int = Field(ge=2020, le=2035)
    mode: Literal["week", "long_term"]
    candidates: list[WaiverCandidate] = Field(min_length=1, max_length=8)
    position: Position | None = None
    weights: dict[str, float] = Field(default_factory=lambda: DEFAULT_WEIGHTS.copy(), max_length=15)

    @field_validator("weights", mode="before")
    @classmethod
    def numeric_weights(cls, value):
        if not isinstance(value, dict) or any(type(weight) not in (int, float) for weight in value.values()):
            raise ValueError("Use numeric scoring weights.")
        return value

    @model_validator(mode="after")
    def require_playable_games(self):
        if self.mode == "week" and any(row.playable_games is None for row in self.candidates):
            raise ValueError("Enter each candidate's usable games for the rest of your scoring period.")
        return self


def positions(player):
    primary = POSITIONS.get(player.get("defaultPositionId"))
    extras = {SLOTS[slot] for slot in player.get("eligibleSlots", []) if slot in SLOTS}
    return extras | ({primary} if primary else set())


def injury_status(athlete: dict) -> dict | None:
    injuries = [injury for injury in athlete.get("injuries", []) or [] if isinstance(injury, dict)]
    dated = sorted(injuries, key=lambda item: str(item.get("date") or ""), reverse=True)
    if not dated:
        return None
    item = dated[0]
    status = str(item.get("status") or "").strip()
    if status.casefold() not in OUT_STATUSES | UNCERTAIN_STATUSES:
        return None
    return {"status": status, "date": item.get("date")}


def same_team_games(raw, games, team_id):
    events = raw.get("events", {})
    return [game for game in games if
            str(events.get(game["event_id"], {}).get("team", {}).get("id")) == str(team_id)]


def opportunity_split(candidate_games, teammate_games):
    teammate_events = {game["event_id"] for game in teammate_games}
    if teammate_games:
        first_same_team_appearance = min(game["date"] for game in teammate_games)
        candidate_games = [game for game in candidate_games if game["date"] >= first_same_team_appearance]
    with_teammate = [game for game in candidate_games if game["event_id"] in teammate_events]
    without_teammate = [game for game in candidate_games if game["event_id"] not in teammate_events]
    split = {"with_games": len(with_teammate), "without_games": len(without_teammate)}
    if min(split.values()) < 3:
        return split
    for label, values in (("with", with_teammate), ("without", without_teammate)):
        split[f"{label}_minutes"] = mean(game["stats"]["MIN"] for game in values)
        split[f"{label}_fga"] = mean(game["stats"]["FGA"] for game in values)
        split[f"{label}_fantasy"] = mean(game["fantasy_points"] for game in values)
    split["opportunity_up"] = (
        split["without_minutes"] - split["with_minutes"] >= 3
        or split["without_fga"] - split["with_fga"] >= 2
    )
    return split


def fetch_optional_roster(team_id):
    try:
        return team_roster(team_id)
    except ToolError:
        return None


def candidate_snapshot(player, season, cutoff, weights):
    raw, _, _ = fetch_game_log(player["id"], season)
    games, _ = parse_games(raw, season, cutoff, weights)
    return raw, games


def injury_context(player, season, cutoff, weights, raw, games, roster_info, pool_by_id):
    team_id = player.get("proTeamId")
    if roster_info is None:
        return {"availability": "unverified", "teammates": []}
    roster, fetched = roster_info
    athletes = {str(row.get("id")): row for row in roster["athletes"] if isinstance(row, dict)}
    source_url = f"https://www.espn.com/nba/team/injuries/_/name/{roster.get('team', {}).get('abbreviation', '').lower()}"
    if roster.get("season", {}).get("year") != season or str(player["id"]) not in athletes:
        return {"availability": "roster mismatch", "teammates": []}
    candidate_status = injury_status(athletes[str(player["id"])])
    current = {
        "availability": candidate_status["status"] if candidate_status else "no status listed",
        "fetched_at_utc": fetched,
        "source_url": source_url,
        "teammates": [],
    }
    # Use position overlap as the first screen. It does not establish depth-chart order.
    relevant = []
    for player_id, athlete in athletes.items():
        teammate = pool_by_id.get(player_id)
        status = injury_status(athlete)
        if (player_id == str(player["id"]) or teammate is None or not status
                or status["status"].casefold() not in INJURED_STATUSES
                or not positions(teammate) & positions(player)):
            continue
        relevant.append((teammate, status))
    candidate_games = same_team_games(raw, games, team_id)
    for teammate, status in relevant[:2]:
        record = {**status, "name": teammate["fullName"], "comparison": None}
        try:
            peer_raw, peer_games = candidate_snapshot(teammate, season, cutoff, weights)
            peer_team_games = same_team_games(peer_raw, peer_games, team_id)
            # A game log without verified team IDs cannot establish absence on this team.
            if candidate_games and peer_team_games:
                record["comparison"] = opportunity_split(candidate_games, peer_team_games)
        except ToolError:
            pass
        current["teammates"].append(record)
    return current


def analyze_waivers(request: WaiverRequest):
    today = today_et()
    current_season = today.year + (today.month >= 7)
    if request.season > current_season or (request.mode == "week" and request.season != current_season):
        raise ToolError("INVALID_WAIVER_SEASON", "This-week recommendations need the current NBA season.",
                        "Use the current season, or choose long-term to review a past season.")
    cutoff = min(today, date(request.season, 6, 30))
    weights = validate_weights(request.weights)
    pool, _, _ = fetch_projections(request.season)
    ranked, _ = build_rankings(pool, request.season, weights) if request.season == current_season else ([], 0)
    projections = {row["player_id"]: row["projected_fantasy_points_per_game"] for row in ranked}
    pool_players = [row.get("player", row) for row in pool]
    pool_by_id = {str(row["id"]): row for row in pool_players if isinstance(row, dict) and "id" in row}
    seen = set()
    eligible = []
    skipped = []
    for entry in request.candidates:
        try:
            player, = resolve_players(pool, [entry.name])
        except ToolError as exc:
            skipped.append({"name": entry.name, "reason": exc.result["message"]})
            continue
        if player["id"] in seen:
            skipped.append({"name": entry.name, "reason": "Already listed."})
            continue
        seen.add(player["id"])
        if request.position and request.position not in positions(player):
            skipped.append({"name": player["fullName"], "reason": f"ESPN does not list {request.position} eligibility."})
            continue
        eligible.append((entry, player))

    with ThreadPoolExecutor(max_workers=6) as executor:
        teams = {player.get("proTeamId") for _, player in eligible
                 if request.season == current_season and type(player.get("proTeamId")) is int and player["proTeamId"] > 0}
        rosters = {team: executor.submit(fetch_optional_roster, team) for team in teams}

        def evaluate(entry, player):
            roster = rosters.get(player.get("proTeamId"))
            snapshot = roster.result() if roster else None
            raw, games = candidate_snapshot(player, request.season, cutoff, weights)
            injury = (injury_context(player, request.season, cutoff, weights, raw, games, snapshot, pool_by_id)
                      if request.season == current_season else {"availability": "historical season", "teammates": []})
            season_average = mean(game["fantasy_points"] for game in games) if games else None
            recent = games[-10:]
            recent_average = mean(game["fantasy_points"] for game in recent) if len(recent) >= 3 else None
            available_games = entry.playable_games if request.mode == "week" else None
            estimate = recent_average * available_games if available_games is not None and recent_average is not None else None
            if injury["availability"].casefold() in OUT_STATUSES:
                estimate = None
            for teammate in injury["teammates"]:
                split = teammate["comparison"] or {}
                if estimate is not None and split.get("opportunity_up"):
                    teammate["if_still_out_estimated_points"] = split["without_fantasy"] * available_games
            return {
                "name": player["fullName"], "positions": sorted(positions(player)),
                "games_used": len(games), "recent_games": len(recent), "playable_games": available_games,
                "season_points_per_game": season_average, "recent_points_per_game": recent_average,
                "projected_points_per_game": projections.get(player["id"]), "estimated_week_points": estimate,
                "injury": injury,
                "source_url": f"https://www.espn.com/nba/player/gamelog/_/id/{player['id']}?season={request.season}",
            }

        futures = [(player, executor.submit(evaluate, entry, player)) for entry, player in eligible]
        rows = []
        for player, future in futures:
            try:
                rows.append(future.result())
            except ToolError as exc:
                skipped.append({"name": player["fullName"], "reason": exc.result["message"]})

    if request.mode == "week":
        metric, basis = "estimated_week_points", "Recent fantasy points per game × your usable games"
    elif rows and all(row["projected_points_per_game"] is not None for row in rows):
        metric, basis = "projected_points_per_game", "ESPN projected fantasy points per game"
    else:
        metric, basis = "season_points_per_game", "Actual season fantasy points per game"
    rows.sort(key=lambda row: (
        row[metric] is None,
        -(row[metric] or 0),
        row["name"].casefold(),
    ))
    recommended = next((row["name"] for row in rows if row[metric] is not None
                        and (request.mode != "week" or row["playable_games"] > 0)), None)
    return rounded({
        "mode": request.mode, "season": request.season, "as_of": cutoff.isoformat(),
        "basis": basis, "metric": metric, "recommended": recommended, "candidates": rows, "skipped": skipped,
    })

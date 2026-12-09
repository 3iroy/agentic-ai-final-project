from datetime import date, timedelta

from fastapi.testclient import TestClient
import pytest

import app
import player_analysis


client = TestClient(app.app)


def fixture_log(start, games):
    ids = [str(index) for index in range(len(games))]
    return {
        "labels": ["MIN", "FG", "3PT", "FT", "PTS", "REB", "AST", "STL", "BLK", "TO"],
        "events": {key: {"gameDate": f"{start+timedelta(days=int(key))}T20:00:00Z"} for key in ids},
        "seasonTypes": [{"displayName": "2025-26 Regular Season",
                         "categories": [{"events": [{"eventId": key, "stats": stats}
                                                    for key, stats in zip(ids, games)]}]}],
    }


def test_historical_player_reports_use_coach_focus_and_custom_fantasy_scoring(monkeypatch):
    regular = ["30", "5-10", "2-5", "0-0", "12", "4", "8", "1", "0", "2"]
    late = ["20", "2-10", "0-4", "0-0", "4", "4", "2", "1", "0", "3"]
    pool = [{"id": 1, "fullName": "Stephen Curry"}, {"id": 2, "fullName": "Nikola Jokić"}]
    feed = {1: [regular] * 12 + [late] * 10, 2: [regular] * 22}
    monkeypatch.setattr(player_analysis, "fetch_projections", lambda season: (pool, "fixture", False))
    monkeypatch.setattr(player_analysis, "fetch_game_log",
                        lambda player, season: (fixture_log(date(2025, 10, 22), feed[player]), "fixture", False))

    result = client.post("/player-analysis", json={
        "players": ["Steph Curry", "Nikola Jokic"], "season": 2026, "as_of": "2025-11-11",
        "team_focus": "playmaking", "weights": {"AST": 3, "TO": -1},
    })
    assert result.status_code == 200
    data = result.json()
    curry, jokic = data["players"]
    assert curry["season_stats"]["games"] == 21  # The final game falls after the cutoff.
    assert curry["recent_four"]["fantasy_points_per_game"] == 3.0
    assert jokic["recent_stats"]["fantasy_points_per_game"] == 22.0
    assert curry["projection"] is None and data["projection_source"] is None
    assert data["team_reference"]["stat"] == "Assists/game"
    assert all(ref["value"] is not None for ref in data["team_reference"]["references"])
    assert curry["source"]["url"].endswith("/1?season=2026")


@pytest.mark.parametrize("weights", [{"AST": True}, {"PTS": 0}, {"PERCENT": 1}])
def test_invalid_scoring_is_rejected_without_fetching_players(monkeypatch, weights):
    def no_fetch(season):
        pytest.fail("Invalid scoring must not call ESPN.")

    monkeypatch.setattr(player_analysis, "fetch_projections", no_fetch)
    response = client.post("/player-analysis", json={
        "players": ["Stephen Curry"], "season": 2026, "weights": weights,
    })
    assert response.status_code in (400, 422)

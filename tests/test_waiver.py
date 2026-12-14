from datetime import date
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

import app
import research
import waiver

client = TestClient(app.app)


def fake_player(id_, name):
    return {"id": id_, "fullName": name, "proTeamId": 12, "defaultPositionId": 1, "eligibleSlots": [0]}


def team_game(id_, minutes, attempts, fp):
    return {"event_id": str(id_), "date": date(2026, 12, id_+1).isoformat(),
            "stats": {"MIN": minutes, "FGA": attempts}, "fantasy_points": fp}


@pytest.mark.parametrize("review", ["approved", "small sample", "rejected", "timeout"])
def test_weekly_waiver_ranking_includes_injury_opportunity_without_changing_baseline(monkeypatch, review):
    players = [fake_player(1, "Candidate A"), fake_player(2, "Candidate B"), fake_player(3, "Injured Teammate")]
    seen = [
        {"id": 1}, {"id": 2},
        {"id": 3, "injuries": [{"status": "Out", "date": "2026-12-08T12:00:00Z"}]},
    ]
    games = {
        1: [team_game(i, 21 if i <= 3 else 32, 8 if i <= 3 else 13, 24 if i <= 3 else 36) for i in range(1, 7)],
        2: [team_game(i, 24, 7, 24) for i in range(1, 7)],
        3: [team_game(i, 30, 18, 35) for i in range(1, 3 if review == "small sample" else 4)],
    }
    agents = []

    async def run_agent(agent, prompt, *, max_turns):
        agents.append(agent.name)
        inputs = json.loads(prompt)
        if agent is research.waiver_recommender:
            assert inputs["top_pick"]["name"] == "Candidate B"
            alternative, = inputs["alternatives"]
            injury = next(row for row in inputs["injury_evidence"] if row["candidate"] == "Candidate A")
            output = research.WaiverRecommendation(comparison_id=alternative["id"], injury_evidence_id=injury["id"])
        else:
            assert agent is research.waiver_reviewer
            assert "Candidate B leads" in inputs["display"]["why"]
            if review == "timeout":
                raise TimeoutError
            output = research.WaiverReview(approved=review != "rejected")
        return SimpleNamespace(final_output_as=lambda *args, **kwargs: output)

    monkeypatch.setattr(research.Runner, "run", run_agent)
    def snapshot(player, season, cutoff, weights):
        assert season == 2027 and weights == {"PTS": 1.0}
        return {"events": {str(i): {"team": {"id": "12"}} for i in range(1, 7)}}, games[player["id"]]

    monkeypatch.setattr(waiver, "today_et", lambda: date(2026, 12, 9))
    monkeypatch.setattr(waiver, "fetch_projections", lambda season: (players, "fixture", False))
    monkeypatch.setattr(waiver, "team_roster", lambda team: (
        {"athletes": seen, "season": {"year": 2027}, "team": {"abbreviation": "LAC"}}, "fixture"
    ))
    monkeypatch.setattr(waiver, "candidate_snapshot", snapshot)
    response = client.post("/waiver-selection", json={
        "season": 2027, "mode": "week", "position": "PG", "weights": {"PTS": 1},
        "candidates": [
            {"name": "Candidate A", "playable_games": 2},
            {"name": "Candidate B", "playable_games": 4},
            {"name": "Injured Teammate", "playable_games": 4},
        ],
    })
    assert response.status_code == 200
    result = response.json()
    assert result["recommended"] == "Candidate B"
    assert agents == ["Waiver recommender", "Waiver evidence reviewer"]
    b, a, injured = result["candidates"]
    assert (b["estimated_week_points"], a["estimated_week_points"], injured["estimated_week_points"]) == (96, 60, None)
    comparison = a["injury"]["teammates"][0]
    explanation = result["agent_explanation"]
    if review == "small sample":
        assert comparison["comparison"] == {"with_games": 2, "without_games": 4}
        assert "too few comparable appearances" in explanation["injury_evidence"]
    else:
        assert comparison["comparison"]["with_minutes"] == 21
        assert comparison["comparison"]["without_minutes"] == 32
        assert comparison["comparison"]["opportunity_up"] is True
        assert comparison["if_still_out_estimated_points"] == 72
        if review == "approved":
            assert "96.0 estimated fantasy points across 4 usable games" in explanation["why"]
            assert "32.0 minutes" in explanation["injury_evidence"]
        else:
            assert explanation is None


def test_short_samples_do_not_claim_injury_opportunity():
    candidate = [team_game(i, 30, 10, 32) for i in range(3)]
    teammate = [team_game(0, 20, 7, 22)]
    assert waiver.opportunity_split(candidate, teammate) == {"with_games": 1, "without_games": 2}

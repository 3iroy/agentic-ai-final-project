from fastapi.testclient import TestClient

import app
from gameplan import OpponentProfile

client = TestClient(app.app)
ROSTER = """Jordan | PG | steady ball handler
Sam | SG | outside shooter
Casey | SF | perimeter defender
Riley | PF | strong rebounder
Avery | C | rim protector and rebounder
Morgan | PG/SG | second ball handler and shooter
Taylor | SF/PF | wing defender"""


def test_game_plan_uses_configured_format_and_balances_player_minutes(monkeypatch):
    async def profile(opponent):
        assert "press" in opponent
        return OpponentProfile(signals=["press", "size"])

    monkeypatch.setattr(app, "profile_opponent", profile)
    response = client.post("/game-plan", json={
        "roster": ROSTER, "opponent": "They press and have size.",
        "on_court": 3, "periods": 2, "period_minutes": 13, "shift_minutes": 5,
        "priority": "balanced",
    })
    assert response.status_code == 200
    plan = response.json()
    assert [item["matchup"] for item in plan["tactics"]] == ["Full-court pressure", "Size and rebounding"]
    assert len(plan["rotation"]) == 6
    assert plan["starters"] == plan["rotation"][0]["lineup"]
    assert "Jordan" in plan["starters"] and "Morgan" in plan["starters"]
    minutes = {player.split(" | ")[0]: 0 for player in ROSTER.splitlines()}
    last = None
    for shift in plan["rotation"]:
        lineup = set(shift["lineup"])
        assert len(lineup) == 3
        assert 0 <= shift["from_minute"] < shift["to_minute"] <= 13
        for player in lineup:
            minutes[player] += shift["to_minute"] - shift["from_minute"]
        if last is not None:
            assert set(shift["in"]) == lineup - last
            assert set(shift["out"]) == last - lineup
        last = lineup
    assert {row["player"]: row["minutes"] for row in plan["minutes"]} == minutes
    assert sum(minutes.values()) == 3 * 2 * 13
    assert all(minutes.values())


def test_game_plan_reports_insufficient_players_before_scouting(monkeypatch):
    async def no_scouting(opponent):
        raise AssertionError("An invalid roster must not reach the model.")

    monkeypatch.setattr(app, "profile_opponent", no_scouting)
    response = client.post("/game-plan", json={
        "roster": "\n".join(ROSTER.splitlines()[:4]), "opponent": "They have quick guards.",
        "on_court": 5,
    })
    assert response.status_code == 400
    assert response.json()["error"] == "Provide 5 to 14 unique available players for this format."


def test_smaller_defender_prompts_conditional_mismatch_with_actual_players(monkeypatch):
    async def profile(opponent):
        assert opponent == "They have one noticeably smaller player."
        return OpponentProfile(signals=["small_defender"])

    monkeypatch.setattr(app, "profile_opponent", profile)
    roster = ROSTER.replace("Riley | PF | strong rebounder", "Riley | PF | low-post scorer and strong rebounder")
    result = client.post("/game-plan", json={
        "roster": roster, "opponent": "They have one noticeably smaller player.",
    }).json()
    tactic = result["tactics"][0]
    assert tactic["matchup"] == "Potential size mismatch"
    assert "Riley" in tactic["offense"] and "Jordan" in tactic["offense"]
    assert "If they switch" in tactic["offense"] and "If they stay" in tactic["offense"]

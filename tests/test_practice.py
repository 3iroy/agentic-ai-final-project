import pytest
from fastapi.testclient import TestClient

import app
from practice import Block, GoalMatch, PracticeRequest, Schedule, WebAdaptation, WebDrill, WebDrills, check, publish, web_schedule


client = TestClient(app.app)
LIMITS = {"goal": "beat_trap", "players": 6, "court": "half", "minutes": 25}


def test_invalid_agent_draft_is_replaced_and_never_published(monkeypatch):
    received = []

    async def invalid_draft(request):
        received.append(request.previous_plan)
        return Schedule(blocks=[
            Block(drill_id="trap_four", minutes=13),
            Block(drill_id="trap_full", minutes=14),
        ])

    monkeypatch.setattr(app, "propose_practice", invalid_draft)
    response = client.post("/practice-plan", json={**LIMITS, "previous_plan": "Last time we played 4-on-4."})
    assert response.status_code == 200
    assert received == ["Last time we played 4-on-4."]
    result = response.json()
    assert result["status"] == "checked" and result["source"] == "catalog"
    assert any("27 minutes" in error for error in result["rejected_conflicts"])
    assert any("needs 8 players" in error for error in result["rejected_conflicts"])
    assert any("needs a full court" in error for error in result["rejected_conflicts"])
    assert {block["drill_id"] for block in result["blocks"]} == {"trap_read", "trap_three"}
    assert result["used_minutes"] == 11


def test_no_feasible_plan_is_blocked_when_agent_unavailable(monkeypatch):
    async def unavailable(request):
        raise RuntimeError("Offline")

    monkeypatch.setattr(app, "propose_practice", unavailable)
    response = client.post("/practice-plan", json={**LIMITS, "players": 2, "minutes": 3})
    assert response.status_code == 200
    assert response.json()["status"] == "blocked"
    assert response.json()["blocks"] == []


def test_checked_agent_plan_respects_exact_limits(monkeypatch):
    async def valid_draft(request):
        return Schedule(blocks=[Block(drill_id="trap_three", minutes=25)])

    async def no_web_call(*args, **kwargs):
        pytest.fail("A fitting local plan must not trigger web search.")

    monkeypatch.setattr(app, "propose_practice", valid_draft)
    monkeypatch.setattr(app, "try_web_practice", no_web_call)
    result = client.post("/practice-plan", json=LIMITS).json()
    assert result["status"] == "checked" and result["source"] == "agent"
    assert result["used_minutes"] == 25 and result["rejected_conflicts"] == []


def test_catalog_controls_drill_identity_goal_and_minimum_duration():
    request = PracticeRequest(**LIMITS)
    draft = Schedule(blocks=[
        Block(drill_id="invented", minutes=5),
        Block(drill_id="zone_read", minutes=1),
    ])
    assert check(draft, request) == [
        "Unknown drill: invented.",
        "High-post passing reads does not train the selected goal.",
        "High-post passing reads needs at least 5 minutes.",
    ]


def test_free_text_classification_limits_the_drill_catalog(monkeypatch):
    situation = "We close out too fast, and shooters get past us with a shot fake."

    async def classify(prompt):
        assert prompt.description == situation and prompt.players == 6
        return GoalMatch(goal="close_out", status="matched", message="")

    async def wrong_drill(request, *, description):
        assert request.goal == "close_out" and description == situation
        return Schedule(blocks=[Block(drill_id="trap_three", minutes=10)])

    monkeypatch.setattr(app, "classify_practice_goal", classify)
    monkeypatch.setattr(app, "propose_practice", wrong_drill)
    response = client.post("/practice-plan", json={
        "description": situation, "players": 6, "court": "half", "minutes": 25,
    })
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "checked"
    assert {block["drill_id"] for block in result["blocks"]} == {"closeout_angle", "closeout_live"}
    assert result["rejected_conflicts"] == ["3-on-3 outlet and reversal does not train the selected goal."]


@pytest.mark.parametrize("status", ["clarify", "unsupported"])
def test_uncertain_or_unsupported_requests_do_not_schedule_drills(monkeypatch, status):
    async def classify(prompt):
        return GoalMatch(goal=None, status=status, message="Please describe the situation in more detail.")

    async def should_not_run(*args, **kwargs):
        pytest.fail("Unmatched descriptions must not reach the scheduling model.")

    monkeypatch.setattr(app, "classify_practice_goal", classify)
    monkeypatch.setattr(app, "propose_practice", should_not_run)
    monkeypatch.setattr(app, "search_available", lambda: False)
    result = client.post("/practice-plan", json={
        "description": "Help us improve.", "players": 6, "court": "half", "minutes": 25,
    }).json()
    assert result["status"] == status and "blocks" not in result
    assert ("web_notice" in result) == (status == "unsupported")


def test_transition_defense_checks_court_and_excludes_offense_drills():
    request = PracticeRequest(goal="defend_transition", players=6, court="half", minutes=25)
    draft = Schedule(blocks=[
        Block(drill_id="transition_lanes", minutes=6),
        Block(drill_id="retreat_outnumbered", minutes=10),
    ])
    result = publish(request, draft)
    assert result["status"] == "checked"
    assert {block["drill_id"] for block in result["blocks"]} == {"retreat_pairs", "retreat_turnover"}
    assert any("does not train the selected goal" in error for error in result["rejected_conflicts"])
    assert any("needs a full court" in error for error in result["rejected_conflicts"])


def test_unsupported_goal_uses_public_search_and_returns_cited_drill(monkeypatch):
    source = {
        "source_id": "web-ft", "title": "Free throw exercise",
        "url": "https://example.org/free-throws",
        "text": "Use half court with two players. One shoots and one rebounds. Run this drill for 8 minutes.",
    }

    async def classify(prompt):
        return GoalMatch(goal=None, status="unsupported", message="", search_terms="free throw routine")

    async def search(query, *, analysis):
        assert query == "basketball coaching drill free throw routine players court setup"
        assert analysis
        return {"passages": [source]}

    async def extract(limits, topic, sources):
        assert limits.players == 6 and topic == "free throw routine"
        assert sources == {"web-ft": source}
        return WebDrills(drills=[WebDrill(
            source_id="web-ft", name="Partner routine", steps="One player shoots and the other rebounds.",
            setup_quote="Use half court with two players.", players=2, court="half",
            minutes=8, timing_quote="Run this drill for 8 minutes.",
        )])

    monkeypatch.setattr(app, "classify_practice_goal", classify)
    monkeypatch.setattr(app, "search_available", lambda: True)
    monkeypatch.setattr(app, "search_web", search)
    monkeypatch.setattr(app, "extract_web_drills", extract)
    response = client.post("/practice-plan", json={
        "description": "My team wants a reliable pre-shot routine.", "players": 6,
        "court": "half", "minutes": 25, "previous_plan": "Private notes",
    })
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "checked" and result["source"] == "web"
    assert result["used_minutes"] == 8
    assert result["blocks"][0]["source"] == {"title": source["title"], "url": source["url"]}
    assert result["blocks"][0]["estimated_minutes"] is False


def test_web_drills_reject_invented_setup_duration_and_resource_conflicts():
    source = {
        "title": "Read the defense", "url": "https://example.org/reads",
        "text": "Play 3-on-3 on a half court. Run the first drill for 7 minutes. Practice 4-on-4 on a full court.",
    }
    draft = WebDrill(
        source_id="web-1", name="Live reads", steps="Read the defender.", players=6,
        court="half", minutes=7, setup_quote="Play 3-on-3 on a half court.",
        timing_quote="Run the first drill for 7 minutes.",
    )
    drafts = [
        draft.model_copy(update={"setup_quote": "Play 2-on-2 on a half court.", "players": 4}),
        draft.model_copy(update={"name": "False duration", "minutes": 4}),
        draft.model_copy(update={
            "name": "Full court", "setup_quote": "Practice 4-on-4 on a full court.",
            "court": "full", "players": 8,
        }),
        draft,
        draft.model_copy(update={"name": "Over budget"}),
    ]
    limits = PracticeRequest(**{**LIMITS, "minutes": 10})
    rows = web_schedule(limits, WebDrills(drills=drafts), {"web-1": source})
    assert [row["name"] for row in rows] == ["Live reads"]


def test_web_adaptation_stays_separate_from_checked_schedule(monkeypatch):
    quote = "Take three dribbles, breathe, and use the same motion before every free throw."
    source = {"source_id": "web-routine", "title": "Practice a consistent routine",
              "url": "https://example.org/routine", "text": quote}
    idea = WebAdaptation(
        source_id="web-routine", name="Partner routine reps", drill_quote=quote,
        source_idea="Repeat the same sequence before every free throw.",
        setup="Have one pair alternate shooting and rebounding at one basket.",
        players=2, court="half", minutes=8,
    )

    async def classify(prompt):
        return GoalMatch(goal=None, status="unsupported", message="", search_terms="free throw routine")

    async def search(query, **kwargs):
        return {"passages": [source]}

    async def extract(limits, topic, sources):
        return WebDrills(drills=[], adaptations=[
            idea.model_copy(update={"name": "Fabricated source", "drill_quote": "Not stated anywhere in the source."}),
            idea.model_copy(update={"name": "Too many players", "players": 7}),
            idea,
        ])

    monkeypatch.setattr(app, "classify_practice_goal", classify)
    monkeypatch.setattr(app, "search_available", lambda: True)
    monkeypatch.setattr(app, "search_web", search)
    monkeypatch.setattr(app, "extract_web_drills", extract)
    result = client.post("/practice-plan", json={
        "description": "Free throws", "players": 6, "court": "half", "minutes": 25,
    }).json()
    assert result["status"] == "review" and "blocks" not in result
    assert [row["name"] for row in result["review_candidates"]] == ["Partner routine reps"]
    candidate, = result["review_candidates"]
    assert candidate["source"]["url"] == source["url"] and candidate["players"] == 2


def test_chat_approval_waits_for_current_resources_and_reuses_unchanged_blocks(monkeypatch):
    async def no_research(*args, **kwargs):
        pytest.fail("Repeating a checked catalog plan must not use general tactical research.")

    monkeypatch.setattr(app, "deep_research", no_research)
    schedule = {
        "goal": "beat_trap", "players": 8, "court": "half", "minutes": 25,
        "blocks": [{"drill_id": "trap_read", "minutes": 10}, {"drill_id": "trap_four", "minutes": 15}],
    }
    first = client.post("/chat", json={
        "message": "Repeat the last practice plan. We only have 4 players today.",
        "practice_memory": {"saved_schedule": schedule},
    }).json()
    session = first["session_id"]
    assert first["research"]["practice"]["missing_resources"] == ["court", "minutes"]

    def followup(text):
        return client.post("/chat", json={"message": text, "session_id": session}).json()["research"]["practice"]

    conflict = followup("same as last time")
    assert conflict["status"] == "needs_replacement_approval" and not conflict["blocks"]
    assert followup("2 players, half court, 25 min")["status"] == "needs_replacement_approval"
    assert followup("4 players")["status"] == "needs_replacement_approval"
    revised = followup("Approve replacements")
    assert revised["status"] == "checked" and revised["resources"]["players"] == 4
    assert [(block["drill_id"], block["minutes"]) for block in revised["blocks"]] == [
        ("trap_read", 10), ("trap_read", 15),
    ]
    assert schedule["blocks"][1]["drill_id"] == "trap_four"


def test_form_approval_is_bound_to_exact_resources_and_can_repeat_last_drill():
    saved = {
        "goal": "beat_trap", "players": 8, "court": "half", "minutes": 25,
        "blocks": [{"drill_id": "trap_read", "minutes": 10}, {"drill_id": "trap_four", "minutes": 15}],
    }
    payload = {
        "description": "Repeat the last drill.", "players": 4, "court": "half",
        "minutes": 25, "saved_schedule": saved,
    }
    pending = client.post("/practice-plan", json=payload).json()
    assert pending["status"] == "needs_replacement_approval"
    wrong = client.post("/practice-plan", json={
        **payload, "minutes": 20, "replacement_approval": pending["approval_token"],
    }).json()
    assert wrong["status"] == "needs_replacement_approval" and not wrong["blocks"]
    fit = client.post("/practice-plan", json={**payload, "players": 8}).json()
    assert [(row["drill_id"], row["minutes"]) for row in fit["blocks"]] == [("trap_four", 15)]

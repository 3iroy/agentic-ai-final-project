"""Build and validate sequential practice plans against a server-owned drill catalog."""
import re
from dataclasses import asdict, dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Goal = Literal[
    "beat_trap",
    "attack_zone",
    "relocate_shooting",
    "break_press",
    "beat_denial",
    "run_transition",
    "defend_transition",
    "defend_drop",
    "close_out",
    "box_out",
]
Court = Literal["half", "full"]

GOAL_LABELS: dict[Goal, str] = {
    "beat_trap": "Escape a sideline trap with an outlet",
    "attack_zone": "Attack a 2–3 zone through the high post",
    "relocate_shooting": "Relocate after passing for catch-and-shoot spacing",
    "break_press": "Break full-court pressure from a baseline inbound",
    "beat_denial": "Use backdoor cuts against denied wing passes",
    "run_transition": "Run a fast break off a rebound",
    "defend_transition": "Get back and stop the opponent’s fast break",
    "defend_drop": "Defend a pick-and-roll in drop coverage",
    "close_out": "Close out on shooters and contain the drive",
    "box_out": "Box out and secure defensive rebounds",
}



@dataclass(frozen=True)
class Drill:
    name: str
    goal: Goal
    players: int
    court: Court
    min_minutes: int
    steps: str


DRILLS = {
    "trap_read": Drill("2-on-2 trap reads", "beat_trap", 4, "half", 5,
                       "Trap the ball near a sideline. The outlet player shows early and the handler passes before the gap closes. Rotate roles."),
    "trap_three": Drill("3-on-3 outlet and reversal", "beat_trap", 6, "half", 6,
                        "Send a second defender to the ball. The offense finds the outlet and reverses the ball; reset after each repetition."),
    "trap_four": Drill("4-on-4 live trap escape", "beat_trap", 8, "half", 8,
                       "On a coach's signal, the defense traps. The offense uses two outlets and plays out the possession."),
    "trap_full": Drill("Full-court press escape", "beat_trap", 8, "full", 8,
                       "Start from a baseline inbound. Trap the first sideline catch and let the offense advance through an outlet."),
    "zone_read": Drill("High-post passing reads", "attack_zone", 3, "half", 5,
                       "Rotate among wing passer, high-post receiver and defender. Read the defender before passing or pivoting."),
    "zone_three": Drill("3-on-3 zone overload", "attack_zone", 6, "half", 6,
                        "Shift three defenders as a unit. Reverse the ball and alternate between high-post and baseline catches."),
    "zone_four": Drill("4-on-4 zone attack", "attack_zone", 8, "half", 8,
                       "Overload one side, then reverse the ball. Score a point for a clean high-post or baseline catch."),
    "relocation_pairs": Drill("Partner pass, relocate and shoot", "relocate_shooting", 2, "half", 5,
                              "Start with a shooter on the wing and a passer at the top. The shooter passes up, relocates to open space, catches the return pass and shoots. Rebound and switch roles."),
    "relocation_live": Drill("3-on-3 pass, move and read the closeout", "relocate_shooting", 6, "half", 7,
                             "Use one basket. After passing, move to an open window. The receiver shoots when open, attacks a hard closeout or makes one more pass. Rotate possession after each stop."),
    "press_inbound": Drill("3-on-2 inbound and middle outlet", "break_press", 5, "half", 5,
                           "Use an inbounder, two receivers and two defenders. One receiver flashes to the middle as the other draws pressure. Score a clean inbound and middle catch, then rotate."),
    "press_live": Drill("4-on-4 full-court press break", "break_press", 8, "full", 8,
                        "Start from the baseline after a made basket. Keep one receiver behind the ball and one in the middle. The offense scores by crossing half court under control."),
    "denial_read": Drill("2-on-1 wing denial read", "beat_denial", 3, "half", 5,
                         "Use a passer, wing and defender. The wing steps toward the passer, then cuts behind the defender when the passing lane is denied. Rotate after each catch."),
    "denial_live": Drill("3-on-3 backdoor reads", "beat_denial", 6, "half", 7,
                         "Start with a denied wing entry. The wing chooses a backdoor cut or clears through if the lane is occupied. Play live after the first catch and rotate defenders."),
    "transition_lanes": Drill("Three-player outlet and wide lanes", "run_transition", 3, "half", 5,
                              "Start with a rebound near midcourt. The ball handler calls for an outlet while the third player fills a wide lane. Finish at the basket, then rotate roles."),
    "transition_advantage": Drill("3-on-2 full-court advantage break", "run_transition", 5, "full", 7,
                                  "Start with an outlet after a rebound. Two defenders protect the rim and then stop the ball. The offense reads whether to finish, pass to a lane runner or slow down."),
    "retreat_pairs": Drill("2-on-2 sprint back and stop the ball", "defend_transition", 4, "half", 5,
                           "Start the ball handler and a wide runner at midcourt, with two defenders a step behind. On the whistle, the first defender back protects the rim and calls out; the second stops the ball. Play to one shot, then switch roles."),
    "retreat_turnover": Drill("3-on-3 turnover and match up", "defend_transition", 6, "half", 7,
                              "Start around midcourt. On a coach's turnover cue, the new offense attacks. The nearest defender slows the ball, the deepest defender protects the rim, and the third locates the wide runner. Play to a shot or a stop, then rotate."),
    "retreat_outnumbered": Drill("3-on-2 full-court recovery", "defend_transition", 6, "full", 8,
                                 "Five players start on the break and a trailing sixth defender enters on the coach's signal. The first two defenders protect the rim and delay the ball. The trailing defender calls out, takes the open runner, and helps the defense match up."),
    "drop_read": Drill("2-on-2 drop coverage reads", "defend_drop", 4, "half", 5,
                       "Set a high ball screen. The on-ball defender goes over the screen; the big stays between the ball and the rim while tracking the roller. Repeat on both sides."),
    "drop_help": Drill("3-on-3 drop with weak-side help", "defend_drop", 6, "half", 7,
                       "Add a weak-side shooter and helper. The helper briefly covers the roller while the big contains the ball, then recovers to the shooter. Play the possession out."),
    "closeout_angle": Drill("2-on-1 closeout and contain", "close_out", 3, "half", 5,
                            "Use a passer, a shooter and a defender. On the pass, the defender approaches under control with a hand up. The receiver shoots or drives; rotate after each rep."),
    "closeout_live": Drill("3-on-3 drive, kick and recover", "close_out", 6, "half", 7,
                           "Start with a drive and kick to the wing. The closest defender closes out under control while teammates recover to help positions. Finish live and rotate."),
    "boxout_contact": Drill("Partner box-out and secure", "box_out", 2, "half", 5,
                             "One partner tosses the ball off the backboard and pursues it. The defender finds the partner, establishes position, then pursues and secures the rebound. Swap roles."),
    "boxout_live": Drill("3-on-3 box-out to outlet", "box_out", 6, "half", 7,
                          "A player takes a shot on cue. Each defender finds an opponent before going to the ball. The defense scores only after securing the rebound and making an outlet pass."),
}


class PracticeLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    players: int = Field(ge=1, le=30)
    court: Court
    minutes: int = Field(ge=1, le=180)
    previous_plan: str = Field(default="", max_length=4500)


class PracticeRequest(PracticeLimits):
    goal: Goal


class PracticePrompt(PracticeLimits):
    description: str = Field(min_length=2, max_length=600)
    saved_schedule: "SavedSchedule | None" = None
    replacement_approval: str | None = Field(default=None, max_length=96)


class GoalMatch(BaseModel):
    goal: Goal | None
    status: Literal["matched", "clarify", "unsupported"]
    message: str = Field(max_length=300)
    search_terms: str = Field(default="", max_length=100)


class Block(BaseModel):
    drill_id: str = Field(max_length=40)
    minutes: int = Field(ge=1, le=180)


class Schedule(BaseModel):
    blocks: list[Block] = Field(max_length=8)



class SavedSchedule(PracticeRequest):
    blocks: list[Block] = Field(min_length=1, max_length=8)


RESOURCE_LABELS = {"players": "player count", "court": "half or full court", "minutes": "available minutes"}
CONFIRM_SAVED_RESOURCES = {"yes", "same", "same as last time", "same as last session",
                           "yes, same as last time", "一样", "和上次一样", "还是一样", "是的", "对"}
APPROVE_REPLACEMENTS = {"approve replacements", "approve replacement", "replace it", "同意替换", "同意更换"}
CANCEL_REPEAT = {"cancel", "cancel repeat", "keep old plan", "取消", "不换", "不用换"}
REPEAT_REQUEST = re.compile(
    r"(?:重复|重做|复用|继续|沿用|照).{0,20}(?:上次|上一场|之前).{0,12}"
    r"|(?:上次|之前).{0,12}(?:一样|继续|再练|再做)"
    r"|\b(?:repeat|redo|reuse|run|use|continue|same).{0,28}\b(?:last|previous)\b.{0,24}\b(?:plan|practice|drills?|workout|session)\b"
    r"|\b(?:same|repeat).{0,20}\b(?:plan|practice|drills?|workout).{0,20}\b(?:again|as last)\b",
    re.I,
)


def reuse_requested(text: str) -> bool:
    text = text.strip().rstrip(".。!！?？")
    return bool(REPEAT_REQUEST.search(text) or re.fullmatch(
        r"(?:repeat|reuse) (?:the )?saved (?:plan|practice)|(?:same|repeat) (?:the )?practice as last time",
        text, re.I,
    ))


def requested_schedule(saved: SavedSchedule, text: str) -> SavedSchedule:
    if re.search(r"\b(?:last|final) drill\b|最后(?:一个|一项|一道)?练习", text, re.I):
        return saved.model_copy(update={"blocks": saved.blocks[-1:]})
    return saved


def resources_in(text: str) -> dict:
    result = {}
    for field, pattern, upper in (
        ("players", r"(?<![-\d])(\d{1,3})\s*(?:players?\b|人)", 30),
        ("minutes", r"(?<![-\d])(\d{1,3})\s*(?:minutes?\b|mins?\b|分钟|分(?:鐘|钟)?)", 180),
    ):
        values = re.findall(pattern, text, re.I)
        if values and 1 <= int(values[-1]) <= upper:
            result[field] = int(values[-1])
    courts = re.findall(r"半场|半場|全场|全場|\b(?:half|full)[ -]court\b", text, re.I)
    if courts:
        result["court"] = "half" if courts[-1].startswith("半") or courts[-1].lower().startswith("half") else "full"
    return result


def approved_replacements(schedule: Schedule, request: PracticeRequest) -> Schedule:
    """Reserve working blocks before assigning minutes to any replacements."""
    keep = {}
    remaining = request.minutes
    for index, block in enumerate(schedule.blocks):
        if not check(Schedule(blocks=[block]), request) and block.minutes <= remaining:
            keep[index] = block
            remaining -= block.minutes

    used_ids = {block.drill_id for block in keep.values()}
    available = [drill_id for drill_id, drill in DRILLS.items() if drill.goal == request.goal]
    blocks = []
    for index, original in enumerate(schedule.blocks):
        if index in keep:
            blocks.append(keep[index])
            continue
        minutes = min(remaining, original.minutes)
        if not minutes:
            continue
        candidates = list(dict.fromkeys([
            original.drill_id, *(key for key in available if key not in used_ids), *available,
        ]))
        for drill_id in candidates:
            candidate = Block(drill_id=drill_id, minutes=minutes)
            if not check(Schedule(blocks=[candidate]), request):
                blocks.append(candidate)
                used_ids.add(drill_id)
                remaining -= minutes
                break
    return Schedule(blocks=blocks)

def check(plan: Schedule, request: PracticeRequest) -> list[str]:
    conflicts = []
    if not plan.blocks:
        conflicts.append("The schedule has no drills.")
    total = sum(block.minutes for block in plan.blocks)
    if total > request.minutes:
        conflicts.append(f"The schedule uses {total} minutes; only {request.minutes} are available.")
    for block in plan.blocks:
        drill = DRILLS.get(block.drill_id)
        if drill is None:
            conflicts.append(f"Unknown drill: {block.drill_id}.")
            continue
        if drill.goal != request.goal:
            conflicts.append(f"{drill.name} does not train the selected goal.")
        if drill.players > request.players:
            conflicts.append(f"{drill.name} needs {drill.players} players; only {request.players} are available.")
        if drill.court == "full" and request.court == "half":
            conflicts.append(f"{drill.name} needs a full court.")
        if block.minutes < drill.min_minutes:
            conflicts.append(f"{drill.name} needs at least {drill.min_minutes} minutes.")
    return conflicts


def fallback(request: PracticeRequest) -> Schedule:
    blocks = []
    remaining = request.minutes
    for drill_id, drill in DRILLS.items():
        block = Block(drill_id=drill_id, minutes=drill.min_minutes)
        if drill.min_minutes <= remaining and not check(Schedule(blocks=[block]), request):
            blocks.append(block)
            remaining -= drill.min_minutes
    return Schedule(blocks=blocks)


def publish(request: PracticeRequest, proposal: Schedule | None) -> dict:
    rejected = check(proposal, request) if proposal is not None else []
    plan = fallback(request) if proposal is None or rejected else proposal
    unresolved = check(plan, request)
    rows = []
    if not unresolved:
        for block in plan.blocks:
            rows.append({**asdict(DRILLS[block.drill_id]), **block.model_dump()})
    return {
        "status": "blocked" if unresolved else "checked",
        "source": "catalog" if proposal is None or rejected else "agent",
        "blocks": rows,
        "used_minutes": sum(row["minutes"] for row in rows),
        "rejected_conflicts": rejected,
        "unresolved_conflicts": unresolved,
    }


class WebDrill(BaseModel):
    source_id: str = Field(max_length=80)
    name: str = Field(min_length=1, max_length=100)
    steps: str = Field(min_length=1, max_length=550)
    setup_quote: str = Field(min_length=8, max_length=400)
    players: int = Field(ge=1, le=30)
    court: Court
    minutes: int = Field(ge=1, le=180)
    timing_quote: str | None


class WebAdaptation(BaseModel):
    source_id: str = Field(max_length=80)
    name: str = Field(min_length=1, max_length=100)
    drill_quote: str = Field(min_length=30, max_length=400)
    source_idea: str = Field(min_length=1, max_length=220)
    setup: str = Field(min_length=1, max_length=500)
    players: int = Field(ge=1, le=30)
    court: Court
    minutes: int = Field(ge=1, le=180)


class WebDrills(BaseModel):
    drills: list[WebDrill] = Field(max_length=5)
    adaptations: list[WebAdaptation] = Field(default_factory=list, max_length=3)


COUNT_WORDS = dict(zip(
    "one two three four five six seven eight nine ten eleven twelve".split(),
    range(1, 13),
))
NUMBER = r"\d+|" + "|".join(COUNT_WORDS)


def public_drill_query(terms: str) -> str:
    """Use only the short basketball topic, never the whole practice or saved notes."""
    terms = " ".join(terms.strip().split())
    if not re.fullmatch(r"[a-zA-Z0-9 –-]{3,100}", terms):
        return ""
    return f"basketball coaching drill {terms} players court setup"


def words(text: str) -> str:
    return " ".join(text.casefold().replace("–", "-").replace("—", "-").split())


def setup_supports(drill: WebDrill) -> bool:
    setup = words(drill.setup_quote)
    courts = set(re.findall(r"\b(half|full)[ -]*(?:of the )?court\b", setup))
    if courts != {drill.court}:
        return False
    counts = {
        COUNT_WORDS.get(value, int(value) if value.isdigit() else 0)
        for value in re.findall(rf"\b({NUMBER})[ -]+players?\b", setup)
    }
    counts.update(
        int(left) + int(right)
        for left, right in re.findall(r"\b(\d{1,2})[ -]*(?:on|v(?:s)?)\.?[ -]*(\d{1,2})\b", setup)
    )
    if re.search(r"\bsolo\b", setup):
        counts.add(1)
    return counts == {drill.players}


def web_schedule(limits: PracticeLimits, suggestions: WebDrills, sources: dict) -> list[dict]:
    """Admit only source-linked setups that fit the coach's available resources."""
    rows = []
    remaining = limits.minutes
    accepted = set()
    for drill in suggestions.drills:
        source = sources.get(drill.source_id)
        if not source or (drill.source_id, words(drill.name)) in accepted:
            continue
        excerpt = words(source["text"])
        if words(drill.setup_quote) not in excerpt or not setup_supports(drill):
            continue
        if drill.players > limits.players or (drill.court == "full" and limits.court == "half"):
            continue
        if drill.timing_quote is not None:
            timing = words(drill.timing_quote)
            durations = set(re.findall(r"\b(\d{1,3})[ -]*(?:minutes?|mins?)\b", timing))
            if timing not in excerpt or durations != {str(drill.minutes)}:
                continue
        elif drill.minutes < 5:
            continue
        if drill.minutes > remaining:
            continue
        rows.append({
            "name": drill.name.strip(), "steps": drill.steps.strip(),
            "minutes": drill.minutes, "players": drill.players, "court": drill.court,
            "estimated_minutes": drill.timing_quote is None,
            "source": {"title": source["title"], "url": source["url"]},
        })
        accepted.add((drill.source_id, words(drill.name)))
        remaining -= drill.minutes
        if len(rows) == 3:
            break
    return rows


def web_review_candidates(limits: PracticeLimits, suggestions: WebDrills, sources: dict) -> list[dict]:
    """Keep proposed setups separate from the checked plan."""
    rows = []
    seen = set()
    for draft in suggestions.adaptations:
        source = sources.get(draft.source_id)
        if not source:
            continue
        quote = words(draft.drill_quote)
        if (draft.source_id, quote) in seen or quote not in words(source["text"]):
            continue
        if draft.players > limits.players or draft.minutes > limits.minutes:
            continue
        if draft.court == "full" and limits.court == "half":
            continue
        if draft.court == "half" and re.search(r"\bfull[ -]*court\b", quote):
            continue
        rows.append({
            **draft.model_dump(exclude={"source_id", "drill_quote"}),
            "source": {"title": source["title"], "url": source["url"]},
        })
        seen.add((draft.source_id, quote))
        if len(rows) == 2:
            break
    return rows

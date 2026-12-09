"""Pregame lineup and substitution planning for a coach-specified game format."""
from dataclasses import dataclass
from itertools import combinations
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


Matchup = Literal["press", "zone", "size", "shooters", "pace", "small_defender"]
MATCHUPS = {
    "press": (
        "Full-court pressure",
        "Keep two outlets available. Use a middle flash and a safety behind the ball.",
        "After a turnover, send the deepest player back to protect the rim.",
        "If the primary handler is tired or picking up the dribble early, bring in another handler at the next legal stoppage.",
    ),
    "zone": (
        "Zone defense",
        "Put a reliable passer in the high post. Reverse the ball and look for the baseline when the low defenders shift.",
        "Designate a player to get back when an outside shot goes up.",
        "If the zone stops the high-post catch, add a shooter or a second passer and recheck the outlet spacing.",
    ),
    "size": (
        "Size and rebounding",
        "Space the floor and use quick decisions on the catch to make larger defenders move.",
        "Find a body before chasing the rebound. Have a guard check for long rebounds.",
        "If the opponent is getting repeated second chances, bring in a rebounder while keeping a ball handler on the floor.",
    ),
    "shooters": (
        "Perimeter shooting",
        "Attack an out-of-control closeout through the middle and keep a weak-side outlet.",
        "Close out under control. Keep help short and recover to shooters after the pass.",
        "If shooters keep getting clean catches, give a fresh perimeter defender the matchup at the next stoppage.",
    ),
    "pace": (
        "Fast pace and transition attack",
        "Keep a safety above the ball when attacking the rim. Take the break only when the advantage is clear.",
        "On the change of possession, protect the rim first, stop the ball, then identify wide runners.",
        "If your team is late getting back, use a fresh defender who can call out matchups.",
    ),
}
BASELINE = (
    "Use a primary handler, space around the ball and give the handler a clear outlet.",
    "Talk through matchups, protect the rim, and finish possessions with a box-out.",
    "Recheck the plan at a legal stoppage if fatigue, fouls, or the matchup changes.",
)


class GameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    roster: str = Field(min_length=1, max_length=3600)
    opponent: str = Field(min_length=1, max_length=1200)
    on_court: int = Field(default=5, ge=2, le=5)
    periods: int = Field(default=4, ge=1, le=4)
    period_minutes: int = Field(default=10, ge=3, le=30)
    shift_minutes: int = Field(default=5, ge=2, le=12)
    priority: Literal["balanced", "matchup"] = "balanced"


class OpponentProfile(BaseModel):
    signals: list[Matchup] = Field(max_length=3)


@dataclass(frozen=True)
class Player:
    name: str
    positions: frozenset[str]
    roles: frozenset[str]


POSITIONS = {
    "G": "G", "GUARD": "G", "PG": "G", "SG": "G", "1": "G", "2": "G",
    "后卫": "G", "控卫": "G", "得分后卫": "G",
    "F": "F", "FORWARD": "F", "SF": "F", "PF": "F", "3": "F", "4": "F",
    "前锋": "F", "小前锋": "F", "大前锋": "F",
    "C": "C", "CENTER": "C", "CENTRE": "C", "5": "C", "中锋": "C",
}
ROLE_TERMS = {
    "post": r"\b(?:low[- ]post|post[- ]up|post scorer|inside scorer|seal(?:s|ing)?)\b|低位|背打|背身|坐打|内线得分",
    "handler": r"\b(?:ball[- ]handler|handler|playmaker|point guard|ball security|handle|creator)\b|控球|持球|组织|主控",
    "shooting": r"\b(?:shoot\w*|spacing|spacer|3pt|sniper)\b|投射|射手|三分|外线准",
    "rebounding": r"\b(?:rebound\w*|box[ -]out|rim protector)\b|篮板|卡位|护筐",
    "defense": r"\b(?:defen[ds]\w*|lockdown|stopper|rim protector)\b|防守|协防|护筐",
}


def parse_roster(text: str, minimum: int) -> list[Player]:
    players = []
    names = set()
    for row in text.splitlines():
        if not row.strip():
            continue
        fields = [part.strip() for part in row.replace("｜", "|").split("|", 2)]
        if len(fields) != 3 or not all(fields):
            raise ValueError("Enter one player per line: name | position | playing style.")
        name, position, style = fields
        if len(name) > 60 or name.casefold() in names:
            raise ValueError("Use a short, unique name for each player.")
        tokens = re.split(r"[\s/,、]+", position.upper())
        spots = frozenset(POSITIONS[token] for token in tokens if token in POSITIONS)
        if not spots:
            raise ValueError(f"Set a position for {name}: G, F, C, PG, SG, SF, PF or a combination.")
        roles = {role for role, terms in ROLE_TERMS.items() if re.search(terms, style, re.I)}
        if "PG" in tokens or "控卫" in tokens:
            roles.add("handler")
        players.append(Player(name, spots, frozenset(roles)))
        names.add(name.casefold())
    if not minimum <= len(players) <= 14:
        raise ValueError(f"Provide {minimum} to 14 unique available players for this format.")
    return players


def lineup_fit(group: tuple[int, ...], players: list[Player], signals: list[Matchup]) -> int:
    selected = [players[index] for index in group]
    roles = [role for player in selected for role in player.roles]
    guarding = any("G" in player.positions for player in selected)
    paint = any("C" in player.positions or "rebounding" in player.roles for player in selected)
    score = 3 * ("handler" in roles or guarding) + 2 * paint + 2 * ("shooting" in roles)
    if "press" in signals:
        score += min(2, roles.count("handler")) * 2
    if "zone" in signals:
        score += min(2, roles.count("shooting")) * 2
    if "size" in signals:
        score += min(2, roles.count("rebounding")) * 2
    if "small_defender" in signals and "post" in roles:
        score += 3 + ("handler" in roles)
    if "shooters" in signals or "pace" in signals:
        score += min(2, roles.count("defense")) * 2
    return score


def starter_assignments(lineup: tuple[int, ...], players: list[Player]) -> list[dict]:
    selected = [players[index] for index in lineup]
    handler = next((player for player in selected if "handler" in player.roles), None)
    handler = handler or next((player for player in selected if "G" in player.positions), None)
    roles = []
    for player in selected:
        assignments = []
        if player == handler:
            assignments.append("Primary ball handler")
        elif "handler" in player.roles:
            assignments.append("Second outlet and backup handler")
        if "shooting" in player.roles:
            assignments.append("Space the floor")
        if "rebounding" in player.roles or "C" in player.positions:
            assignments.append("Protect the paint and finish possessions with a rebound")
        elif "defense" in player.roles:
            assignments.append("Take a priority perimeter matchup")
        if not assignments:
            assignments.append("Fill open space and communicate on switches")
        roles.append({"player": player.name, "assignments": assignments})
    return roles


def mismatch_tactic(starters: list[Player], players: list[Player], zone: bool) -> dict:
    post = next((player for player in starters if "post" in player.roles), None)
    post = post or next((player for player in players if "post" in player.roles), None)
    handler = next((player for player in starters if "handler" in player.roles and player != post), None)
    handler = handler or next((player for player in players if "handler" in player.roles and player != post), None)
    finisher = post.name if post else "a player who can seal and finish inside"
    ball_handler = handler.name if handler else "your primary ball handler"
    if zone:
        offense = (
            "Against the zone, move the ball through the high post and test the smaller defender's area. "
            f"Use {finisher} to seal near the rim after the zone shifts. "
            "If the opponent switches to man, use a screen to test for the size mismatch."
        )
    else:
        offense = (
            f"Have {finisher} screen for {ball_handler} if the smaller defender is guarding the ball. "
            "If they switch and your screener has a size edge, seal near the rim for an early entry. "
            "If they stay with their matchup, use the roll or swing the ball. If help comes, kick out."
        )
    if post and post not in starters:
        substitution = f"Consider bringing {post.name} in with a ball handler when you see the opponent switch."
    elif post:
        substitution = f"Stagger {post.name} with a ball handler so you can revisit the matchup on later shifts."
    else:
        substitution = "Look for a clear size and finishing advantage in the available lineup before building possessions around this."
    return {
        "matchup": "Potential size mismatch",
        "offense": offense,
        "defense": "Use the observed matchup, speed, and shooting to pick a defender. Keep a safety behind the play if you send a player inside.",
        "substitution": substitution,
    }


def build_game_plan(request: GameRequest, players: list[Player], signals: list[Matchup]) -> dict:
    signals = list(dict.fromkeys(signals))
    groups = [(group, lineup_fit(group, players, signals))
              for group in combinations(range(len(players)), request.on_court)]
    minutes = [0] * len(players)
    shifts = []
    previous = ()
    first_lineup = ()
    fit_weight = 3 if request.priority == "matchup" else 1
    for period in range(1, request.periods + 1):
        for start in range(0, request.period_minutes, request.shift_minutes):
            stop = min(request.period_minutes, start + request.shift_minutes)
            duration = stop - start
            lineup, _ = max(groups, key=lambda pair: (
                fit_weight * pair[1] - 2 * sum(minutes[index] for index in pair[0]),
                -sum(minutes[index] for index in pair[0]),
            ))
            if not first_lineup:
                first_lineup = lineup
            names = [players[index].name for index in lineup]
            shifts.append({
                "period": period, "from_minute": start, "to_minute": stop, "lineup": names,
                "in": [players[index].name for index in lineup if previous and index not in previous],
                "out": [players[index].name for index in previous if index not in lineup],
            })
            for index in lineup:
                minutes[index] += duration
            previous = lineup
    starters = [players[index] for index in first_lineup]
    tactics = []
    for key in signals:
        if key == "small_defender":
            tactics.append(mismatch_tactic(starters, players, "zone" in signals))
        else:
            label, offense, defense, substitution = MATCHUPS[key]
            tactics.append({"matchup": label, "offense": offense, "defense": defense, "substitution": substitution})
    return {
        "starters": shifts[0]["lineup"],
        "starter_assignments": starter_assignments(first_lineup, players),
        "rotation": shifts,
        "minutes": [{"player": player.name, "minutes": minutes[index]} for index, player in enumerate(players)],
        "tactics": tactics or [{"matchup": "General starting plan", "offense": BASELINE[0],
                                "defense": BASELINE[1], "substitution": BASELINE[2]}],
        "notes": "Use the listed shifts as checkpoints and make changes at the next legal stoppage.",
    }

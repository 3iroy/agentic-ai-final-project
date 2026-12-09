"""Read current public ESPN team rosters for waiver injury context."""
from datetime import datetime, timezone
from functools import lru_cache
import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .espn import ToolError

BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/"


@lru_cache(maxsize=40)
def _team_roster(team_id: int, time_bucket: int):
    del time_bucket
    url = f"{BASE}teams/{team_id}/roster"
    try:
        with urlopen(Request(url, headers={"Accept": "application/json"}), timeout=9) as response:
            data = json.load(response)
    except (HTTPError, URLError, TimeoutError, ValueError) as exc:
        raise ToolError("ROSTER_UNAVAILABLE", "Current ESPN team injury data is unavailable.",
                        "Check the team's current injury report.", True) from exc
    if not isinstance(data, dict) or not isinstance(data.get("athletes"), list):
        raise ToolError("ROSTER_UNAVAILABLE", "ESPN did not return a current roster.",
                        "Check the team's current injury report.")
    return data, datetime.now(timezone.utc).isoformat()


def team_roster(team_id: int):
    return _team_roster(team_id, int(time.monotonic() // 600))

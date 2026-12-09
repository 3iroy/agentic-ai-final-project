"""Public ESPN player feed and scoring functions from Your Fantasy Agent."""
import json
import math
import time
import unicodedata
from datetime import datetime, timezone
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

STAT_IDS = {
    'PTS': '0', 'REB': '6', 'AST': '3', 'STL': '2', 'BLK': '1',
    'TO': '11', 'FGM': '13', 'FGA': '14', 'FTM': '15', 'FTA': '16',
    '3PM': '17', '3PA': '18', 'FGMI': '23', 'FTMI': '24', '3PMI': '25',
}
POSITIONS = {1: 'PG', 2: 'SG', 3: 'SF', 4: 'PF', 5: 'C'}
SLOTS = {0: 'PG', 1: 'SG', 2: 'SF', 3: 'PF', 4: 'C'}
CACHE_TTL = 900
_cache = {}
_cache_lock = Lock()


class ToolError(Exception):
    def __init__(self, code, message, next_step, retryable=False):
        super().__init__(message)
        self.result = {'ok': False, 'error': code, 'message': message,
                       'next_step': next_step, 'retryable': retryable}


def validate_weights(weights):
    if not isinstance(weights, dict) or not weights:
        raise ToolError('MISSING_SCORING', 'No scoring rules were provided.',
                        'Ask the user for points per statistic or explicit permission to use ESPN defaults.')
    unsupported = set(weights) - set(STAT_IDS)
    if unsupported:
        raise ToolError('UNSUPPORTED_METRICS', f'Unsupported metrics: {", ".join(sorted(unsupported))}.',
                        f'Use only {", ".join(STAT_IDS)}. Percentage scoring and double/triple-double bonuses are not supported yet; do not silently omit them.')
    if any(isinstance(value, bool) or not isinstance(value, (int, float))
           or not math.isfinite(value) or abs(value) > 100 for value in weights.values()):
        raise ToolError('INVALID_WEIGHTS', 'Each scoring weight must be a finite number between -100 and 100.',
                        'Ask for numeric scoring weights; a turnover penalty should be negative.')
    if not any(weights.values()):
        raise ToolError('ZERO_SCORING', 'All scoring weights are zero.',
                        'Ask the user for at least one nonzero scoring weight.')
    return {key: float(value) for key, value in weights.items() if value != 0}


def fetch_projections(season):
    """Fetch the entire player pool; ESPN's unfiltered response only has 50 rows."""
    with _cache_lock:
        cached = _cache.get(season)
        if cached and time.monotonic() - cached['cached_at'] < CACHE_TTL:
            return cached['players'], cached['fetched_at'], True
        endpoint = f'https://lm-api-reads.fantasy.espn.com/apis/v3/games/fba/seasons/{season}/players'
        filters = {'players': {'limit': 5000, 'filterStatsForTopScoringPeriodIds': {
            'value': 1, 'additionalValue': [f'10{season}']}}}
        req = Request(endpoint + '?view=kona_player_info', headers={
            'x-fantasy-filter': json.dumps(filters), 'Accept': 'application/json',
        })
        try:
            with urlopen(req, timeout=20) as response:
                data = json.load(response)
        except HTTPError as exc:
            if exc.code in (401, 403):
                raise ToolError('ESPN_ACCESS_DENIED', 'ESPN denied access to its public projection feed.',
                                'Tell the user projections are unavailable. Do not ask for account cookies or invent rankings.') from exc
            if exc.code == 404:
                raise ToolError('SEASON_UNAVAILABLE', f'ESPN has no accessible feed for season {season}.',
                                'Ask the user to select a season with published projections.') from exc
            if exc.code == 429:
                raise ToolError('ESPN_RATE_LIMIT', 'ESPN is limiting requests.',
                                'Ask the user to wait before retrying.', True) from exc
            raise ToolError('ESPN_SERVICE_ERROR', f'ESPN returned HTTP {exc.code}.',
                            'Tell the user the data source is temporarily unavailable and suggest retrying later.', True) from exc
        except (TimeoutError, URLError) as exc:
            raise ToolError('ESPN_CONNECTION_ERROR', 'The ESPN projection request timed out or could not connect.',
                            'Tell the user to retry later; do not use fabricated projections.', True) from exc
        except (ValueError, UnicodeError) as exc:
            raise ToolError('ESPN_INVALID_RESPONSE', 'ESPN did not return valid JSON.',
                            'Tell the user the feed format needs checking before rankings can be produced.') from exc
        players = data if isinstance(data, list) else data.get('players') if isinstance(data, dict) else None
        if not isinstance(players, list) or not players or any(not isinstance(row, dict) for row in players):
            raise ToolError('ESPN_FORMAT_CHANGED', 'ESPN returned an unexpected player-data format.',
                            'Report that the feed parser needs updating; do not invent player data.')
        if len(players) >= 5000:
            raise ToolError('INCOMPLETE_PLAYER_POOL', 'The ESPN response reached the requested player limit.',
                            'The developer must add pagination before claiming a complete ranking.')
        fetched_at = datetime.now(timezone.utc).isoformat()
        # Bounded cache: no persisted data or credentials are written to the repo.
        if len(_cache) >= 3:
            _cache.pop(next(iter(_cache)))
        _cache[season] = {'players': players, 'fetched_at': fetched_at, 'cached_at': time.monotonic()}
        return players, fetched_at, False


def normalize_name(name):
    return ''.join(char for char in unicodedata.normalize('NFKD', name).casefold()
                   if char.isalnum())


def build_rankings(players, season, weights):
    ranked, skipped = [], 0
    seen = set()
    for row in players:
        player = row.get('player', row)
        if not isinstance(player, dict) or not isinstance(player.get('fullName'), str):
            skipped += 1
            continue
        stats = player.get('stats', [])
        if not isinstance(stats, list):
            skipped += 1
            continue
        block = next((item for item in stats if isinstance(item, dict)
                      and item.get('seasonId') == season and item.get('statSourceId') == 1
                      and item.get('statSplitTypeId') == 0), None)
        if not block or not isinstance(block.get('stats'), dict):
            skipped += 1
            continue
        totals = block['stats']
        gp = totals.get('42')
        needed = {key: totals.get(STAT_IDS[key]) for key in weights}
        numbers = [gp, *needed.values()]
        if any(isinstance(value, bool) or not isinstance(value, (int, float))
               or not math.isfinite(value) or value < 0 for value in numbers) or not 0 < gp <= 82:
            skipped += 1
            continue
        player_id = player.get('id')
        if player_id in seen:
            continue
        seen.add(player_id)
        contributions = {key: value / gp * weights[key] for key, value in needed.items()}
        total = sum(value * weights[key] for key, value in needed.items())
        ranked.append({
            'player_id': player_id, 'name': player['fullName'],
            'position': POSITIONS.get(player.get('defaultPositionId'), 'Unknown'),
            'eligible_positions': [SLOTS[slot] for slot in player.get('eligibleSlots', []) if slot in SLOTS],
            'projected_games': gp,
            'projected_fantasy_points_per_game': total / gp,
            'projected_fantasy_points_total': round(total, 3),
            'projected_stats_per_game': {key: round(value / gp, 3) for key, value in needed.items()},
            'fantasy_points_contributions_per_game': {key: round(value, 3) for key, value in contributions.items()},
        })
    # Sort on unrounded scores. Names provide a stable tie breaker.
    ranked.sort(key=lambda player: (-player['projected_fantasy_points_per_game'], player['name']))
    for rank, player in enumerate(ranked, 1):
        player['rank'] = rank
        player['projected_fantasy_points_per_game'] = round(player['projected_fantasy_points_per_game'], 3)
    return ranked, skipped

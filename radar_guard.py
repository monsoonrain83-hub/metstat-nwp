"""Pure decision for a backup RRQPE scheduler; never dispatches itself."""
from datetime import datetime, timezone, timedelta
from typing import Any

ACTIVE = frozenset(('requested', 'queued', 'pending', 'waiting', 'in_progress'))
TERMINAL = frozenset(('completed', 'cancelled'))
MIN_INTERVAL = timedelta(minutes=10)

def check_due(runs: list[dict[str, Any]] | None, now: datetime,
              last_attempt: datetime | None = None) -> tuple[bool, str]:
    """Fail closed on unavailable or malformed run inventory; never infer data freshness."""
    if now.tzinfo is None or runs is None or not isinstance(runs,list):
        return False, 'inventory-unverified'
    if last_attempt is not None:
        if last_attempt.tzinfo is None or now - last_attempt < MIN_INTERVAL:
            return False,'local-attempt-throttle'
    stamps = []
    for row in runs:
        try:
            if not isinstance(row,dict): raise ValueError('row')
            status = row['status']
            stamp = datetime.fromisoformat(row['created_at'].replace('Z','+00:00'))
            if stamp.tzinfo is None or stamp > now: raise ValueError('date')
            if status not in ACTIVE | TERMINAL: raise ValueError('status')
        except (KeyError, ValueError, TypeError, AttributeError):
            return False,'inventory-unverified'
        if status in ACTIVE: return False,'publisher-active'
        stamps.append(stamp)
    if stamps and now-max(stamps)<MIN_INTERVAL: return False,'recent-run'
    return True,'backup-due-no-active-run'

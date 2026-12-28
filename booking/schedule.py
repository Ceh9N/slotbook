"""Turns opening hours in a site's local time into slots in UTC. Plain Python, no database.

Opening hours are wall-clock times, because that is how a site publishes them. Slots are
stored as instants. Daylight saving time makes the two disagree twice a year, so these
rules decide (all assumptions, see docs/RULES.md):

- Slot starts follow the wall clock: opens, opens + length, opens + 2 x length, ...
- A start that does not exist, because the clock jumps forward, is skipped.
- A start that happens twice, because the clock goes back, gives two slots.
- Each slot lasts its length in real time.
- A slot that would overlap the one before it is dropped, and so is one that ends after
  closing time.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo


@dataclass(frozen=True, order=True)
class Period:
    """A stretch of time with timezone-aware UTC ends, end excluded."""

    starts_at: datetime
    ends_at: datetime


def exists(local: datetime) -> bool:
    """Whether a wall-clock time happens at all in its time zone."""
    back = local.astimezone(UTC).astimezone(local.tzinfo)
    return back.replace(tzinfo=None, fold=0) == local.replace(tzinfo=None, fold=0)


def instants(zone: ZoneInfo, day: date, wall: time) -> list[datetime]:
    """Every UTC instant at which the clock in ``zone`` shows ``wall`` on ``day``.

    Usually one; none in a jump forward; two when the clock goes back.
    """
    found = []
    for fold in (0, 1):
        local = datetime.combine(day, wall, tzinfo=zone).replace(fold=fold)
        if exists(local):
            at = local.astimezone(UTC)
            if at not in found:
                found.append(at)
    return found


def closing(zone: ZoneInfo, day: date, wall: time) -> datetime:
    """The instant a site closes. The later one if the time happens twice. If it does not
    happen at all, the moment the clock jumps, so no slot runs past closing."""
    found = instants(zone, day, wall)
    if found:
        return max(found)
    # fold=1 reads a missing time with the offset from before the jump: the earlier instant.
    return datetime.combine(day, wall, tzinfo=zone).replace(fold=1).astimezone(UTC)


def day_slots(zone: ZoneInfo, day: date, opens: time, closes: time, minutes: int) -> list[Period]:
    """Slots for one stretch of opening hours on one local day, in time order."""
    if minutes <= 0:
        raise ValueError('Slot length must be at least one minute.')
    if opens >= closes:
        raise ValueError('Opening hours must end after they start on the same day.')

    length = timedelta(minutes=minutes)
    close = closing(zone, day, closes)
    starts: list[datetime] = []
    wall = datetime.combine(day, opens)
    while wall.time() < closes and wall.date() == day:
        starts.extend(instants(zone, day, wall.time()))
        wall += length

    return without_overlaps(
        Period(start, start + length) for start in sorted(starts) if start + length <= close
    )


def without_overlaps(periods) -> list[Period]:
    """Keeps periods in time order, dropping any that overlap one kept before it."""
    kept: list[Period] = []
    for period in sorted(periods):
        if kept and period.starts_at < kept[-1].ends_at:
            continue
        kept.append(period)
    return kept

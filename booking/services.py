"""Business rules that touch the database."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from django.db import transaction

from . import schedule
from .models import Site, Slot

MAX_DAYS = 366


@dataclass(frozen=True)
class Generated:
    created: int
    existing: int


def slot_periods(site: Site, day: date) -> list[schedule.Period]:
    """The slots one dock at ``site`` has on a local day, from the site's opening hours."""
    periods = []
    for hours in site.opening_hours.filter(weekday=day.weekday()):
        periods += schedule.day_slots(site.zone, day, hours.opens, hours.closes, hours.slot_minutes)
    return schedule.without_overlaps(periods)


@transaction.atomic
def generate_slots(site: Site, first_day: date, days: int) -> Generated:
    """Creates the slots of every active dock at ``site`` for ``days`` local days.

    Running it again creates only what is missing. A slot that overlaps one already there,
    for example after the opening hours changed, is left out; the database refuses it.
    """
    if not 1 <= days <= MAX_DAYS:
        raise ValueError(f'Generate 1 to {MAX_DAYS} days at a time.')

    periods = [p for offset in range(days) for p in slot_periods(site, first_day + timedelta(days=offset))]
    docks = list(site.docks.filter(is_active=True))
    if not periods or not docks:
        return Generated(created=0, existing=0)

    start, _ = site.day_bounds(first_day)
    _, end = site.day_bounds(first_day + timedelta(days=days - 1))
    in_range = Slot.objects.filter(dock__in=docks, starts_at__gte=start, starts_at__lt=end)
    before = in_range.count()
    # ON CONFLICT DO NOTHING also covers the overlap exclusion constraint.
    Slot.objects.bulk_create(
        [Slot(dock=dock, starts_at=p.starts_at, ends_at=p.ends_at) for dock in docks for p in periods],
        ignore_conflicts=True,
    )
    created = in_range.count() - before
    return Generated(created=created, existing=len(docks) * len(periods) - created)

"""How times and dates read on the screens: always on the site's clock, with its zone."""

from __future__ import annotations

from datetime import date, datetime

from booking.models import Site, Slot


def clock(instant: datetime, site: Site) -> str:
    return site.local(instant).strftime('%H:%M')


def zone(instant: datetime, site: Site) -> str:
    """The zone's short name at that moment, such as CET or CEST."""
    return site.local(instant).tzname() or ''


def offset(instant: datetime, site: Site) -> str:
    """The UTC offset at that moment, such as UTC+1."""
    seconds = int(site.local(instant).utcoffset().total_seconds())
    sign = '+' if seconds >= 0 else '-'
    hours, rest = divmod(abs(seconds), 3600)
    return f'UTC{sign}{hours}' + (f':{rest // 60:02d}' if rest else '')


def day(value: date) -> str:
    return f'{value:%a} {value.day} {value:%b %Y}'


def short_day(value: date) -> str:
    return f'{value:%a} {value.day} {value:%b}'


def span(start: datetime, end: datetime, site: Site) -> str:
    """06:00–06:30 CET, or 02:30 CEST–02:00 CET when the clocks change in between."""
    start_zone, end_zone = zone(start, site), zone(end, site)
    if start_zone == end_zone:
        return f'{clock(start, site)}–{clock(end, site)} {end_zone}'
    return f'{clock(start, site)} {start_zone}–{clock(end, site)} {end_zone}'


def when(slot: Slot) -> str:
    """Wed 30 Dec 2026, 06:00–06:30 CET"""
    site = slot.dock.site
    return f'{day(site.local(slot.starts_at).date())}, {span(slot.starts_at, slot.ends_at, site)}'


def stamp(instant: datetime | None, site: Site) -> str:
    if instant is None:
        return ''
    local = site.local(instant)
    return f'{short_day(local.date())}, {local:%H:%M} {local.tzname()}'

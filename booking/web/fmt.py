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


def when(slot: Slot) -> str:
    """Wed 30 Dec 2026, 06:00–06:30 CET"""
    site = slot.dock.site
    local = site.local(slot.starts_at)
    return f'{day(local.date())}, {clock(slot.starts_at, site)}–{clock(slot.ends_at, site)} {zone(slot.starts_at, site)}'


def stamp(instant: datetime | None, site: Site) -> str:
    if instant is None:
        return ''
    local = site.local(instant)
    return f'{short_day(local.date())}, {local:%H:%M} {local.tzname()}'

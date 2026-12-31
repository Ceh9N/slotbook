"""Made-up demo data: three sites in three time zones, four carriers and their bookings.

Every code, name and reference here is invented. Bookings are flagged ``is_simulated``.
Loading is safe to repeat: what exists is left as it is, and a day that already has demo
bookings at a site gets no more.
"""

import random
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.utils import timezone
from rest_framework.authtoken.models import Token

from booking.models import Booking, Carrier, CarrierMember, Dock, OpeningHours, Site, SitePlanner, Slot
from booking.services import generate_slots


@dataclass(frozen=True)
class DemoSite:
    code: str
    name: str
    time_zone: str
    docks: int
    weekdays: range
    opens: time
    closes: time
    slot_minutes: int


SITES = [
    DemoSite('DC-HARBOUR', 'Harbour depot', 'Europe/Amsterdam', 3, range(6), time(6), time(14), 60),
    DemoSite('DC-BRIDGE', 'Bridge depot', 'Europe/London', 2, range(5), time(7), time(14, 30), 90),
    DemoSite('DC-LAKE', 'Lake depot', 'Europe/Helsinki', 2, range(5), time(8), time(16), 120),
]

# Carrier code and the prefix of its delivery references.
CARRIERS = {'CARRIER-7': 'PO', 'CARRIER-8': 'TR', 'CARRIER-12': 'DL', 'CARRIER-21': 'LS'}


@dataclass(frozen=True)
class DemoUser:
    username: str
    carrier: str | None = None
    sites: tuple[str, ...] = ()

    @property
    def role(self) -> str:
        return f'books for {self.carrier}' if self.carrier else f"plans {', '.join(self.sites)}"


USERS = [
    DemoUser('demo-carrier-7', carrier='CARRIER-7'),
    DemoUser('demo-carrier-8', carrier='CARRIER-8'),
    DemoUser('demo-planner', sites=tuple(sorted(site.code for site in SITES))),
]

DAYS_BEFORE = 7       # past days with bookings, for the "Past and cancelled" list
DAYS_FROM_TODAY = 14  # today and the next 13 days
BOOKED = 0.45         # share of slots with a confirmed booking
CANCELLED = 0.08      # share of slots with a cancelled booking, and free again

LOCK = 7_2026_1230    # PostgreSQL advisory lock: two loads at once run one after the other


class DemoDisabled(Exception):
    pass


@dataclass(frozen=True)
class Key:
    username: str
    role: str
    key: str


@dataclass(frozen=True)
class Loaded:
    sites_created: int
    slots_created: int
    bookings_created: int
    keys: list[Key]


@transaction.atomic
def load_demo(now: datetime | None = None) -> Loaded:
    if not settings.SLOTBOOK['DEMO']:
        raise DemoDisabled('The demo is off. Set SLOTBOOK_DEMO=1, and never on a database with real data.')
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_advisory_xact_lock(%s)', [LOCK])

    now = now or timezone.now()
    carriers = [Carrier.objects.get_or_create(code=code, defaults={'name': f'Carrier {code[8:]}'})[0]
                for code in CARRIERS]
    sites, sites_created, slots_created, bookings_created = [], 0, 0, 0
    for spec in SITES:
        site, created = site_for(spec)
        sites.append(site)
        sites_created += created
        first = site.local(now).date() - timedelta(days=DAYS_BEFORE)
        slots_created += generate_slots(site, first, DAYS_BEFORE + DAYS_FROM_TODAY).created
        bookings_created += sum(book_day(site, first + timedelta(days=n), carriers, now)
                                for n in range(DAYS_BEFORE + DAYS_FROM_TODAY))
    return Loaded(sites_created, slots_created, bookings_created, [key_for(user, sites) for user in USERS])


def site_for(spec: DemoSite) -> tuple[Site, bool]:
    """The demo site, made with its docks and hours if it is new. An existing one is not changed."""
    site, created = Site.objects.get_or_create(
        code=spec.code, defaults={'name': spec.name, 'time_zone': spec.time_zone})
    if created:
        Dock.objects.bulk_create(Dock(site=site, code=f'D{n}', name=f'Dock {n}') for n in range(1, spec.docks + 1))
        OpeningHours.objects.bulk_create(
            OpeningHours(site=site, weekday=weekday, opens=spec.opens, closes=spec.closes,
                         slot_minutes=spec.slot_minutes)
            for weekday in spec.weekdays)
    return site, created


def book_day(site: Site, day: date, carriers: list[Carrier], now: datetime) -> int:
    """Books some free slots of one local day: the same ones and the same references in any database."""
    start, end = site.day_bounds(day)
    slots = Slot.objects.filter(dock__site=site, starts_at__gte=start, starts_at__lt=end)
    if Booking.objects.filter(slot__in=slots, is_simulated=True).exists():
        return 0
    taken = set(Booking.objects.filter(status=Booking.Status.CONFIRMED).values_list('carrier_id', 'reference'))
    most = settings.SLOTBOOK['MAX_PALLETS']
    rng = random.Random(f'{site.code} {day.isoformat()}')
    bookings = []
    for slot in slots.exclude(bookings__status=Booking.Status.CONFIRMED).order_by('starts_at', 'dock__code'):
        roll = rng.random()
        if roll >= BOOKED + CANCELLED:
            continue
        carrier = rng.choice(carriers)
        reference = f'{CARRIERS[carrier.code]}-{rng.randint(10000, 99999)}'
        while (carrier.pk, reference) in taken:
            reference = f'{CARRIERS[carrier.code]}-{rng.randint(10000, 99999)}'
        taken.add((carrier.pk, reference))
        created_at = min(slot.starts_at - timedelta(hours=rng.randint(18, 96)),
                         now - timedelta(minutes=rng.randint(5, 600)))
        booking = Booking(slot=slot, carrier=carrier, reference=reference, pallets=rng.randint(min(4, most), most),
                          created_at=created_at, is_simulated=True)
        if roll >= BOOKED:
            booking.status = Booking.Status.CANCELLED
            booking.cancelled_at = created_at + (min(now, slot.starts_at) - created_at) * rng.uniform(.2, .8)
        bookings.append(booking)
    Booking.objects.bulk_create(bookings)
    return len(bookings)


def key_for(spec: DemoUser, sites: list[Site]) -> Key:
    """The demo user's access key. A user that exists keeps its carrier and sites."""
    user, created = get_user_model().objects.get_or_create(username=spec.username)
    if created:
        user.set_unusable_password()
        user.save(update_fields=['password'])
    if spec.carrier:
        CarrierMember.objects.get_or_create(user=user, defaults={'carrier': Carrier.objects.get(code=spec.carrier)})
    for site in sites:
        if site.code in spec.sites:
            SitePlanner.objects.get_or_create(user=user, site=site)
    token, _ = Token.objects.get_or_create(user=user)
    return Key(spec.username, spec.role, token.key)

"""Business rules that touch the database."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q
from django.utils import timezone

from . import schedule
from .errors import ConflictError, DomainError, NotAllowed
from .models import Booking, Carrier, CarrierMember, Site, SitePlanner, Slot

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


# Bookings ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Actor:
    """Who is asking: the carrier they book for and the sites they plan, if any."""

    user_id: int
    carrier: Carrier | None
    site_ids: frozenset[int]

    @classmethod
    def of(cls, user) -> Actor:
        member = CarrierMember.objects.filter(user=user).select_related('carrier').first()
        sites = frozenset(SitePlanner.objects.filter(user=user).values_list('site_id', flat=True))
        return cls(user_id=user.pk, carrier=member.carrier if member else None, site_ids=sites)

    def plans(self, site_id: int) -> bool:
        return site_id in self.site_ids


def cutoff() -> timedelta:
    return timedelta(minutes=settings.SLOTBOOK['BOOKING_CUTOFF_MINUTES'])


def visible_bookings(actor: Actor):
    """A carrier sees its own bookings; a planner sees every booking at the sites they plan."""
    rule = Q(pk__in=[])
    if actor.carrier:
        rule |= Q(carrier=actor.carrier)
    if actor.site_ids:
        rule |= Q(slot__dock__site_id__in=actor.site_ids)
    return (Booking.objects.filter(rule)
            .select_related('carrier', 'slot__dock__site')
            .order_by('slot__starts_at', 'id'))


def visible_sites(actor: Actor):
    """Carriers can book at every site; a planner who is not a carrier sees their own sites."""
    if actor.carrier:
        return Site.objects.all()
    return Site.objects.filter(pk__in=actor.site_ids)


def day_slots(site: Site, day: date):
    """The slots of a site's active docks on one local day, with their confirmed booking."""
    start, end = site.day_bounds(day)
    confirmed = Booking.objects.filter(status=Booking.Status.CONFIRMED).select_related('carrier')
    return (Slot.objects.filter(dock__site=site, dock__is_active=True, starts_at__gte=start, starts_at__lt=end)
            .select_related('dock')
            .prefetch_related(Prefetch('bookings', queryset=confirmed, to_attr='confirmed'))
            .order_by('starts_at', 'dock__code'))


def bookable(slot: Slot, now: datetime) -> bool:
    return not slot.confirmed and now < slot.starts_at - cutoff()


def slot_taken(slot: Slot) -> bool:
    return slot.bookings.filter(status=Booking.Status.CONFIRMED).exists()


# Which conflict a unique constraint stands for, when a race gets past the checks.
CONSTRAINT_CONFLICTS = {
    'booking_one_confirmed_per_slot': ('slot_taken', 'slot'),
    'booking_reference_confirmed_once': ('reference_already_booked', 'reference'),
}


def conflict_from(error: IntegrityError) -> ConflictError | None:
    name = getattr(getattr(error.__cause__, 'diag', None), 'constraint_name', None)
    if name not in CONSTRAINT_CONFLICTS:
        return None
    code, field = CONSTRAINT_CONFLICTS[name]
    detail = ('This slot is already booked.' if code == 'slot_taken'
              else 'This reference is already booked in another slot.')
    return ConflictError(code, detail, field=field)


@transaction.atomic
def book(actor: Actor, slot_id: int, reference: str, pallets: int) -> Booking:
    """Books a free slot for the actor's carrier.

    Two requests for one slot queue on a row lock of the slot, so the second one sees the
    first booking and gets slot_taken. Partial unique constraints in the database stop
    anything that gets past the checks, such as one delivery booked in two slots at once.
    """
    if actor.carrier is None:
        raise NotAllowed('carriers_only', 'Only carriers book slots.')
    slot = (Slot.objects.select_for_update(of=('self',)).select_related('dock__site')
            .filter(pk=slot_id).first())
    if slot is None:
        raise DomainError('unknown_slot', f'There is no slot {slot_id}.', field='slot')
    if not slot.dock.is_active:
        raise ConflictError('dock_closed', 'This dock takes no deliveries now.', field='slot')
    now = timezone.now()
    if now >= slot.starts_at - cutoff():
        raise ConflictError('too_late', f'Slots can be booked until {minutes(cutoff())} minutes before they start.',
                            field='slot')
    if slot_taken(slot):
        raise ConflictError('slot_taken', 'This slot is already booked.', field='slot')
    if Booking.objects.filter(carrier=actor.carrier, reference=reference, status=Booking.Status.CONFIRMED).exists():
        raise ConflictError('reference_already_booked', f'{reference} is already booked in another slot.',
                            field='reference')
    try:
        with transaction.atomic():
            return Booking.objects.create(slot=slot, carrier=actor.carrier, reference=reference, pallets=pallets)
    except IntegrityError as error:
        conflict = conflict_from(error)
        if conflict is None:
            raise
        raise conflict from None


@transaction.atomic
def cancel(actor: Actor, booking: Booking) -> Booking:
    """Cancels a booking. Carriers can until the cut-off, planners until the slot ends.

    The booking row is locked first, so two cancels at once give one 200 and one 409.
    """
    booking = (Booking.objects.select_for_update(of=('self',)).select_related('carrier', 'slot__dock__site')
               .get(pk=booking.pk))
    now = timezone.now()
    if problem := cancel_problem(actor, booking, now):
        raise problem
    booking.status = Booking.Status.CANCELLED
    booking.cancelled_at = now
    booking.save(update_fields=['status', 'cancelled_at'])
    return booking


def cancel_problem(actor: Actor, booking: Booking, now: datetime) -> ConflictError | None:
    """Why the actor cannot cancel this booking now, or None if they can."""
    if booking.status == Booking.Status.CANCELLED:
        return ConflictError('already_cancelled', 'This booking is already cancelled.')
    slot = booking.slot
    if actor.plans(slot.dock.site_id):
        if now >= slot.ends_at:
            return ConflictError('slot_over', 'This slot is over, so its booking cannot be cancelled.')
        return None
    if now >= slot.starts_at - cutoff():
        return ConflictError('too_late', f'Bookings can be cancelled until {minutes(cutoff())} minutes before '
                                         'the slot starts. Ask the site to cancel it.')
    return None


def minutes(span: timedelta) -> int:
    return int(span.total_seconds() // 60)

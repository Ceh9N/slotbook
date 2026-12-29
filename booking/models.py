"""Sites, docks, opening hours, slots and bookings.

Every instant is stored in UTC. A site's time zone is used to show times and to turn its
opening hours into slots.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from functools import cache
from zoneinfo import ZoneInfo, available_timezones

from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateTimeRangeField, RangeBoundary, RangeOperators
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import F, Func, Q
from django.utils import timezone

code_validator = RegexValidator(
    r'^[A-Z0-9][A-Z0-9-]{1,19}$',
    'Use 2 to 20 capital letters, digits or dashes, starting with a letter or digit.',
)


@cache
def time_zones() -> frozenset[str]:
    return frozenset(available_timezones())


def validate_time_zone(name: str) -> None:
    if name not in time_zones():
        raise ValidationError('Unknown time zone %(name)s. Use an IANA name such as Europe/Amsterdam.',
                              params={'name': name})


class TsTzRange(Func):
    """PostgreSQL's tstzrange(start, end, '[)'), for the slot overlap constraint."""

    function = 'TSTZRANGE'
    output_field = DateTimeRangeField()


class Site(models.Model):
    """A warehouse or depot with docks. Its opening hours are in its own time zone."""

    code = models.CharField(max_length=20, unique=True, validators=[code_validator])
    name = models.CharField(max_length=80)
    time_zone = models.CharField(max_length=64, validators=[validate_time_zone])

    class Meta:
        ordering = ['code']

    def __str__(self) -> str:
        return self.code

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.time_zone)

    def local(self, instant: datetime) -> datetime:
        """An instant as the site's clock shows it."""
        return instant.astimezone(self.zone)

    def today(self) -> date:
        return self.local(timezone.now()).date()

    def day_bounds(self, day: date) -> tuple[datetime, datetime]:
        """The UTC instants at which a local day starts and the next one starts."""
        def midnight(d: date) -> datetime:
            return datetime.combine(d, time(0), tzinfo=self.zone).astimezone(UTC)
        return midnight(day), midnight(date.fromordinal(day.toordinal() + 1))


class Dock(models.Model):
    """One loading dock at a site. A dock takes one truck at a time."""

    site = models.ForeignKey(Site, on_delete=models.PROTECT, related_name='docks')
    code = models.CharField(max_length=20, validators=[code_validator])
    name = models.CharField(max_length=80)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['site__code', 'code']
        constraints = [
            models.UniqueConstraint(fields=['site', 'code'], name='dock_code_unique_per_site'),
        ]

    def __str__(self) -> str:
        return f'{self.site.code}/{self.code}'


class OpeningHours(models.Model):
    """When a site takes deliveries on one weekday, in its local time, and how long a slot is.

    A weekday can have more than one stretch, such as a morning and an afternoon. Hours do
    not cross midnight.
    """

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name='opening_hours')
    weekday = models.PositiveSmallIntegerField(help_text='0 is Monday, 6 is Sunday.')
    opens = models.TimeField()
    closes = models.TimeField()
    slot_minutes = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ['site__code', 'weekday', 'opens']
        verbose_name_plural = 'opening hours'
        constraints = [
            models.CheckConstraint(condition=Q(weekday__lte=6), name='hours_weekday_0_to_6'),
            models.CheckConstraint(condition=Q(opens__lt=F('closes')), name='hours_close_after_open'),
            models.CheckConstraint(condition=Q(slot_minutes__gte=5, slot_minutes__lte=720),
                                   name='hours_slot_5_to_720_minutes'),
            models.UniqueConstraint(fields=['site', 'weekday', 'opens'], name='hours_unique_start'),
        ]


class Slot(models.Model):
    """A stretch of time at one dock that one booking can take. Ends are UTC, end excluded."""

    dock = models.ForeignKey(Dock, on_delete=models.PROTECT, related_name='slots')
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()

    class Meta:
        ordering = ['starts_at', 'dock_id']
        indexes = [models.Index(fields=['starts_at'], name='slot_starts_at')]
        constraints = [
            models.CheckConstraint(condition=Q(ends_at__gt=F('starts_at')), name='slot_ends_after_start'),
            # Two slots at one dock never overlap. Touching ends are fine: [09:00, 09:30)
            # and [09:30, 10:00).
            ExclusionConstraint(
                name='slot_no_overlap_per_dock',
                expressions=[
                    (TsTzRange('starts_at', 'ends_at', RangeBoundary()), RangeOperators.OVERLAPS),
                    ('dock', RangeOperators.EQUAL),
                ],
            ),
        ]

    def __str__(self) -> str:
        return f'{self.dock} {self.starts_at:%Y-%m-%d %H:%M}Z'


class Carrier(models.Model):
    """A haulage company that books slots. Known by a code; people are not stored."""

    code = models.CharField(max_length=20, unique=True, validators=[code_validator])
    name = models.CharField(max_length=80)

    class Meta:
        ordering = ['code']

    def __str__(self) -> str:
        return self.code


class CarrierMember(models.Model):
    """An API user who books for one carrier."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='carrier_member')
    carrier = models.ForeignKey(Carrier, on_delete=models.PROTECT, related_name='members')

    def __str__(self) -> str:
        return f'{self.user} @ {self.carrier}'


class SitePlanner(models.Model):
    """An API user who plans one site: sees and cancels every booking there."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='planned_sites')
    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name='planners')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'site'], name='planner_once_per_site')]

    def __str__(self) -> str:
        return f'{self.user} @ {self.site}'


class Booking(models.Model):
    """A carrier's delivery booked into a slot.

    The reference is a delivery or order number. No names, phone numbers or other details
    about people are stored.
    """

    class Status(models.TextChoices):
        CONFIRMED = 'confirmed'
        CANCELLED = 'cancelled'

    slot = models.ForeignKey(Slot, on_delete=models.PROTECT, related_name='bookings')
    carrier = models.ForeignKey(Carrier, on_delete=models.PROTECT, related_name='bookings')
    reference = models.CharField(max_length=20, validators=[code_validator])
    pallets = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=10, choices=Status, default=Status.CONFIRMED)
    created_at = models.DateTimeField(default=timezone.now)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    is_simulated = models.BooleanField(default=False, help_text='Made-up demo data.')

    class Meta:
        ordering = ['created_at', 'id']
        constraints = [
            models.CheckConstraint(condition=Q(pallets__gte=1), name='booking_at_least_one_pallet'),
            models.CheckConstraint(condition=Q(status__in=['confirmed', 'cancelled']),
                                   name='booking_status_known'),
            models.CheckConstraint(
                condition=Q(status='cancelled', cancelled_at__isnull=False)
                | Q(status='confirmed', cancelled_at__isnull=True),
                name='booking_cancelled_at_matches_status',
            ),
            # A slot takes one confirmed booking. The last line of defence against two
            # requests that book the same slot at the same moment.
            models.UniqueConstraint(fields=['slot'], condition=Q(status='confirmed'),
                                    name='booking_one_confirmed_per_slot'),
            # One delivery is booked once: a reference can be confirmed in one slot at a time.
            models.UniqueConstraint(fields=['carrier', 'reference'], condition=Q(status='confirmed'),
                                    name='booking_reference_confirmed_once'),
        ]

    def __str__(self) -> str:
        return f'{self.carrier_id} {self.reference}'

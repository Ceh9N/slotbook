from datetime import UTC, date, datetime, time, timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from booking.models import Booking, Carrier, Dock, OpeningHours, Site, Slot


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


class Fixtures:
    @classmethod
    def setUpTestData(cls):
        cls.site = Site.objects.create(code='DC-NORTH', name='North depot', time_zone='Europe/Amsterdam')
        cls.dock = Dock.objects.create(site=cls.site, code='D1', name='Dock 1')
        cls.other = Dock.objects.create(site=cls.site, code='D2', name='Dock 2')

    def slot(self, start: str, end: str, dock: Dock | None = None) -> Slot:
        return Slot.objects.create(dock=dock or self.dock, starts_at=utc(start), ends_at=utc(end))


class SiteTest(Fixtures, TestCase):

    def test_time_zone_must_be_an_iana_name(self):
        for bad in ['CET+1', 'Amsterdam', 'europe/amsterdam', '']:
            with self.subTest(bad), self.assertRaises(ValidationError):
                Site(code='X1', name='X', time_zone=bad).full_clean()
        Site(code='X1', name='X', time_zone='America/New_York').full_clean()

    def test_codes_are_capitals_digits_and_dashes(self):
        for bad in ['dc-north', '-DC', 'D', 'DC NORTH', 'A' * 21]:
            with self.subTest(bad), self.assertRaises(ValidationError):
                Site(code=bad, name='X', time_zone='UTC').full_clean()

    def test_shows_an_instant_on_the_site_clock(self):
        local = self.site.local(utc('2027-07-05T07:00'))
        self.assertEqual(local.strftime('%Y-%m-%d %H:%M %Z'), '2027-07-05 09:00 CEST')

    def test_a_local_day_is_23_hours_in_spring_and_25_in_autumn(self):
        for day, hours in [(date(2027, 1, 5), 24), (date(2027, 3, 28), 23), (date(2027, 10, 31), 25)]:
            start, end = self.site.day_bounds(day)
            with self.subTest(day):
                self.assertEqual(end - start, timedelta(hours=hours))
        self.assertEqual(self.site.day_bounds(date(2027, 1, 5))[0], utc('2027-01-04T23:00'))


class DockTest(Fixtures, TestCase):

    def test_a_code_is_unique_within_a_site_only(self):
        elsewhere = Site.objects.create(code='DC-SOUTH', name='South', time_zone='Europe/Amsterdam')
        Dock.objects.create(site=elsewhere, code='D1', name='Dock 1')
        with self.assertRaises(IntegrityError):
            Dock.objects.create(site=self.site, code='D1', name='Again')


class OpeningHoursTest(Fixtures, TestCase):

    def hours(self, **fields):
        values = dict(site=self.site, weekday=0, opens=time(6), closes=time(14), slot_minutes=30)
        return OpeningHours.objects.create(**(values | fields))

    def test_the_database_refuses_hours_that_make_no_sense(self):
        for bad in [dict(weekday=7), dict(opens=time(14), closes=time(6)), dict(closes=time(6)),
                    dict(slot_minutes=0), dict(slot_minutes=721)]:
            with self.subTest(bad), self.assertRaises(IntegrityError), transaction.atomic():
                self.hours(**bad)

    def test_a_weekday_can_have_two_stretches(self):
        self.hours(opens=time(6), closes=time(10))
        self.hours(opens=time(12), closes=time(16))
        self.assertEqual(self.site.opening_hours.count(), 2)


class SlotTest(Fixtures, TestCase):

    def test_slots_at_one_dock_cannot_overlap(self):
        self.slot('2027-01-05T08:00', '2027-01-05T08:30')
        for start, end in [('2027-01-05T08:00', '2027-01-05T08:30'),
                           ('2027-01-05T08:15', '2027-01-05T08:45'),
                           ('2027-01-05T07:45', '2027-01-05T09:00')]:
            with self.subTest(start), self.assertRaises(IntegrityError), transaction.atomic():
                self.slot(start, end)

    def test_touching_slots_and_other_docks_are_fine(self):
        self.slot('2027-01-05T08:00', '2027-01-05T08:30')
        self.slot('2027-01-05T08:30', '2027-01-05T09:00')
        self.slot('2027-01-05T08:00', '2027-01-05T08:30', dock=self.other)
        self.assertEqual(Slot.objects.count(), 3)

    def test_a_slot_ends_after_it_starts(self):
        for end in ['2027-01-05T08:00', '2027-01-05T07:00']:
            with self.subTest(end), self.assertRaises(IntegrityError), transaction.atomic():
                self.slot('2027-01-05T08:00', end)

    def test_instants_are_compared_not_wall_clocks(self):
        # 09:00 in Amsterdam in winter is 08:00 UTC: the same instant, so they overlap.
        self.slot('2027-01-05T08:00', '2027-01-05T08:30')
        amsterdam = datetime(2027, 1, 5, 9, tzinfo=self.site.zone)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Slot.objects.create(dock=self.dock, starts_at=amsterdam, ends_at=amsterdam + timedelta(minutes=30))

    def test_values_come_back_in_utc(self):
        local = datetime(2027, 7, 5, 9, tzinfo=self.site.zone)
        created = Slot.objects.create(dock=self.dock, starts_at=local, ends_at=local + timedelta(minutes=30))
        stored = Slot.objects.get(pk=created.pk)
        self.assertEqual(stored.starts_at, utc('2027-07-05T07:00'))
        self.assertEqual(stored.starts_at.utcoffset(), timedelta(0))

    def test_a_dock_with_slots_cannot_be_deleted(self):
        self.slot('2027-01-05T08:00', '2027-01-05T08:30')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Dock.objects.filter(pk=self.dock.pk).delete()


class BookingTest(Fixtures, TestCase):

    def setUp(self):
        self.at = self.slot('2027-01-05T08:00', '2027-01-05T08:30')
        self.carrier = Carrier.objects.create(code='CARRIER-7', name='Carrier 7')

    def book(self, **fields):
        values = dict(slot=self.at, carrier=self.carrier, reference='PO-1001', pallets=6)
        return Booking.objects.create(**(values | fields))

    def test_a_new_booking_is_confirmed(self):
        booking = self.book()
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.assertIsNone(booking.cancelled_at)
        self.assertFalse(booking.is_simulated)

    def test_the_database_refuses_impossible_bookings(self):
        now = utc('2027-01-04T12:00')
        for bad in [dict(pallets=0), dict(status='lost'), dict(status='cancelled'),
                    dict(status='confirmed', cancelled_at=now)]:
            with self.subTest(bad), self.assertRaises(IntegrityError), transaction.atomic():
                self.book(**bad)
        self.book(status='cancelled', cancelled_at=now)

    def test_codes_are_checked_before_saving(self):
        for bad in [dict(reference='po 1001'), dict(reference='Fast Freight BV')]:
            values = dict(slot=self.at, carrier=self.carrier, reference='R1', pallets=1) | bad
            with self.subTest(bad), self.assertRaises(ValidationError):
                Booking(**values).full_clean()

    def test_a_reference_is_confirmed_in_one_slot_at_a_time(self):
        self.book()
        later = self.slot('2027-01-05T09:00', '2027-01-05T09:30')
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.book(slot=later)
        self.book(slot=later, status='cancelled', cancelled_at=utc('2027-01-04T12:00'))
        other = Carrier.objects.create(code='CARRIER-8', name='Carrier 8')
        self.book(slot=later, carrier=other)

    def test_a_booked_slot_cannot_be_deleted(self):
        self.book()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Slot.objects.filter(pk=self.at.pk).delete()

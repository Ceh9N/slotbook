from datetime import UTC, date, datetime, time
from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase

from booking.models import Dock, OpeningHours, Site, Slot
from booking.services import generate_slots

MONDAY = date(2027, 1, 4)


class GenerateSlotsTest(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.site = Site.objects.create(code='DC-NORTH', name='North depot', time_zone='Europe/Amsterdam')
        cls.d1 = Dock.objects.create(site=cls.site, code='D1', name='Dock 1')
        cls.d2 = Dock.objects.create(site=cls.site, code='D2', name='Dock 2')
        Dock.objects.create(site=cls.site, code='D3', name='Closed dock', is_active=False)
        # Monday to Friday 06:00-10:00 in 60-minute slots; Saturday morning in 30-minute slots.
        for weekday in range(5):
            OpeningHours.objects.create(site=cls.site, weekday=weekday, opens=time(6), closes=time(10),
                                        slot_minutes=60)
        OpeningHours.objects.create(site=cls.site, weekday=5, opens=time(8), closes=time(9), slot_minutes=30)

    def test_creates_slots_for_every_active_dock_on_open_days(self):
        result = generate_slots(self.site, MONDAY, 7)
        # 5 weekdays x 4 slots + Saturday 2 slots, at 2 active docks. Sunday is closed.
        self.assertEqual(result.created, (5 * 4 + 2) * 2)
        self.assertEqual(result.existing, 0)
        self.assertFalse(Slot.objects.filter(dock__code='D3').exists())

    def test_slots_follow_the_site_clock(self):
        generate_slots(self.site, MONDAY, 1)
        first = Slot.objects.filter(dock=self.d1).first()
        self.assertEqual(first.starts_at, datetime(2027, 1, 4, 5, tzinfo=UTC))
        self.assertEqual(self.site.local(first.starts_at).hour, 6)

    def test_running_again_creates_only_what_is_missing(self):
        generate_slots(self.site, MONDAY, 2)
        result = generate_slots(self.site, MONDAY, 3)
        self.assertEqual((result.created, result.existing), (8, 16))
        self.assertEqual(Slot.objects.count(), 24)

    def test_overlapping_slots_already_there_are_left_alone(self):
        odd = Slot.objects.create(dock=self.d1, starts_at=datetime(2027, 1, 4, 5, 30, tzinfo=UTC),
                                  ends_at=datetime(2027, 1, 4, 6, 30, tzinfo=UTC))
        result = generate_slots(self.site, MONDAY, 1)
        self.assertEqual(result.created, 4 + 2)
        self.assertTrue(Slot.objects.filter(pk=odd.pk).exists())

    def test_the_summer_time_change_keeps_local_hours(self):
        friday_before, monday_after = date(2027, 3, 26), date(2027, 3, 29)
        generate_slots(self.site, friday_before, 4)
        before = Slot.objects.filter(dock=self.d1, starts_at__date=friday_before).first()
        after = Slot.objects.filter(dock=self.d1, starts_at__date=monday_after).first()
        self.assertEqual(before.starts_at.hour, 5)
        self.assertEqual(after.starts_at.hour, 4)
        self.assertEqual(self.site.local(before.starts_at).hour, self.site.local(after.starts_at).hour)

    def test_days_are_limited(self):
        for days in [0, 367]:
            with self.subTest(days), self.assertRaises(ValueError):
                generate_slots(self.site, MONDAY, days)


class GenerateSlotsCommandTest(TestCase):

    @classmethod
    def setUpTestData(cls):
        site = Site.objects.create(code='DC-WEST', name='West', time_zone='America/New_York')
        Dock.objects.create(site=site, code='D1', name='Dock 1')
        OpeningHours.objects.create(site=site, weekday=0, opens=time(7), closes=time(9), slot_minutes=60)

    def run_command(self, *args):
        out = StringIO()
        call_command('generate_slots', *args, stdout=out)
        return out.getvalue()

    def test_reports_what_it_created(self):
        self.assertIn('DC-WEST: created 2 slots for 7 days from 2027-01-04, 0 were there already.',
                      self.run_command('DC-WEST', '--from', '2027-01-04', '--days', '7'))

    def test_starts_on_the_sites_today(self):
        # 02:00 UTC on Tuesday is still Monday evening in New York.
        tuesday_utc = datetime(2027, 1, 5, 2, tzinfo=UTC)
        with mock.patch('django.utils.timezone.now', return_value=tuesday_utc):
            self.assertIn('from 2027-01-04', self.run_command('DC-WEST', '--days', '1'))
        self.assertEqual(Slot.objects.count(), 2)

    def test_refuses_unknown_sites_and_bad_ranges(self):
        with self.assertRaisesMessage(CommandError, 'No site with code NOPE.'):
            self.run_command('NOPE')
        with self.assertRaisesMessage(CommandError, 'Generate 1 to 366 days'):
            self.run_command('DC-WEST', '--days', '400')


class HealthTest(TestCase):

    def test_liveness_and_readiness(self):
        for path in ['/healthz', '/readyz']:
            with self.subTest(path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.content, b'ok')

    def test_readiness_fails_without_the_database(self):
        with mock.patch('booking.views.connection.cursor', side_effect=OSError('down')):
            self.assertEqual(self.client.get('/readyz').status_code, 503)


class MigrationsTest(TestCase):

    def test_models_and_migrations_agree(self):
        call_command('makemigrations', '--check', '--dry-run', stdout=StringIO())

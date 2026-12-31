from datetime import UTC, datetime, time, timedelta
from io import StringIO

from django.conf import settings
from django.core.management import CommandError, call_command
from django.test import Client, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from booking.demo import DAYS_BEFORE, DAYS_FROM_TODAY, load_demo
from booking.models import Booking, Carrier, Dock, OpeningHours, Site, Slot, code_validator

NOW = datetime(2027, 1, 13, 9, 30, tzinfo=UTC)
DEMO_ON = {**settings.SLOTBOOK, 'DEMO': True}


class DemoTest(TestCase):

    def load(self, now=NOW):
        with self.settings(SLOTBOOK=DEMO_ON):
            return load_demo(now)

    def test_is_off_unless_switched_on(self):
        with self.settings(SLOTBOOK={**settings.SLOTBOOK, 'DEMO': False}):
            with self.assertRaisesMessage(CommandError, 'The demo is off. Set SLOTBOOK_DEMO=1'):
                call_command('load_demo', stdout=StringIO())
        self.assertFalse(Site.objects.exists())

    def test_three_sites_on_three_clocks(self):
        loaded = self.load()
        sites = {site.code: site for site in Site.objects.all()}
        self.assertEqual({code: site.time_zone for code, site in sites.items()}, {
            'DC-HARBOUR': 'Europe/Amsterdam', 'DC-BRIDGE': 'Europe/London', 'DC-LAKE': 'Europe/Helsinki'})
        self.assertEqual(loaded.sites_created, 3)
        self.assertEqual(Dock.objects.filter(site=sites['DC-HARBOUR']).count(), 3)
        self.assertFalse(OpeningHours.objects.filter(site=sites['DC-BRIDGE'], weekday__gte=5).exists())
        # Any 21 days hold each weekday three times: (6 x 8 x 3) + (5 x 5 x 2) + (5 x 4 x 2) slots a week.
        self.assertEqual(loaded.slots_created, 3 * (144 + 50 + 40))
        lake_first = Slot.objects.filter(dock__site=sites['DC-LAKE']).earliest('starts_at')
        self.assertEqual(sites['DC-LAKE'].local(lake_first.starts_at).time(), time(8))
        first_day = sites['DC-HARBOUR'].local(Slot.objects.earliest('starts_at').starts_at).date()
        self.assertEqual(first_day, NOW.date() - timedelta(days=DAYS_BEFORE))
        self.assertEqual(sites['DC-HARBOUR'].local(Slot.objects.latest('starts_at').starts_at).date(),
                         NOW.date() + timedelta(days=DAYS_FROM_TODAY - 1))

    def test_bookings_are_made_up_and_varied(self):
        loaded = self.load()
        bookings = Booking.objects.select_related('slot', 'carrier')
        self.assertEqual(loaded.bookings_created, bookings.count())
        self.assertTrue(all(b.is_simulated for b in bookings))
        confirmed = bookings.filter(status='confirmed')
        cancelled = bookings.filter(status='cancelled')
        self.assertTrue(.3 < confirmed.count() / Slot.objects.count() < .6, confirmed.count())
        self.assertTrue(cancelled.exists())
        self.assertTrue(confirmed.filter(slot__starts_at__lt=NOW).exists())
        self.assertTrue(confirmed.filter(slot__starts_at__gt=NOW).exists())
        self.assertEqual(set(bookings.values_list('carrier__code', flat=True)),
                         {'CARRIER-7', 'CARRIER-8', 'CARRIER-12', 'CARRIER-21'})
        for booking in bookings:
            code_validator(booking.reference)
            self.assertTrue(1 <= booking.pallets <= settings.SLOTBOOK['MAX_PALLETS'])
            self.assertLessEqual(booking.created_at, NOW)
            self.assertLess(booking.created_at, booking.slot.starts_at)
            if booking.cancelled_at:
                self.assertTrue(booking.created_at < booking.cancelled_at <= min(NOW, booking.slot.starts_at))

    def test_loading_again_adds_nothing_and_gives_the_same_keys(self):
        first = self.load()
        again = self.load()
        self.assertEqual((again.sites_created, again.slots_created, again.bookings_created), (0, 0, 0))
        self.assertEqual(first.keys, again.keys)

    def test_the_same_slots_are_booked_in_any_database(self):
        def seen():
            return sorted(Booking.objects.values_list('slot__starts_at', 'slot__dock__code', 'slot__dock__site__code',
                                                      'carrier__code', 'reference', 'pallets', 'status'))
        self.load()
        before = seen()
        Booking.objects.all().delete()
        self.load()
        self.assertEqual(seen(), before)

    def test_a_week_later_only_new_days_get_bookings(self):
        self.load()
        days = list(Booking.objects.dates('slot__starts_at', 'day'))
        later = self.load(NOW + timedelta(days=7))
        self.assertGreater(later.slots_created, 0)
        self.assertGreater(later.bookings_created, 0)
        self.assertFalse(Booking.objects.filter(slot__starts_at__date__in=days)
                         .exclude(created_at__lte=NOW).exists())

    def test_existing_sites_and_real_bookings_are_left_alone(self):
        mine = Site.objects.create(code='DC-HARBOUR', name='My own site', time_zone='Europe/Paris')
        Dock.objects.create(site=mine, code='X1', name='Mine')
        lake = Site.objects.create(code='DC-LAKE', name='Lake', time_zone='Europe/Helsinki')
        dock = Dock.objects.create(site=lake, code='D1', name='Dock 1')
        OpeningHours.objects.create(site=lake, weekday=NOW.weekday() + 1, opens=time(8), closes=time(16),
                                    slot_minutes=120)
        start = datetime.combine(NOW.date() + timedelta(days=1), time(8), tzinfo=lake.zone)
        slot = Slot.objects.create(dock=dock, starts_at=start, ends_at=start + timedelta(hours=2))
        real = Booking.objects.create(slot=slot, carrier=Carrier.objects.create(code='REAL-1', name='Real'),
                                      reference='REF-1', pallets=3)

        loaded = self.load()

        self.assertEqual(loaded.sites_created, 1)
        mine.refresh_from_db()
        self.assertEqual((mine.name, mine.time_zone), ('My own site', 'Europe/Paris'))
        self.assertEqual(list(mine.docks.values_list('code', flat=True)), ['X1'])
        self.assertFalse(mine.opening_hours.exists())
        self.assertEqual(list(slot.bookings.all()), [real])
        self.assertFalse(Booking.objects.get(pk=real.pk).is_simulated)
        self.assertEqual(OpeningHours.objects.filter(site=lake).count(), 1)


class DemoUsersTest(TestCase):

    def setUp(self):
        out = StringIO()
        with self.settings(SLOTBOOK=DEMO_ON):
            call_command('load_demo', stdout=out)
        self.output = out.getvalue()
        self.keys = {line.split()[0]: line.split()[1] for line in self.output.splitlines()[2:]}

    def api(self, username) -> APIClient:
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f'Token {self.keys[username]}')
        return client

    def test_prints_one_key_per_user(self):
        self.assertIn('slots and', self.output)
        self.assertEqual(set(self.keys), {'demo-carrier-7', 'demo-carrier-8', 'demo-planner'})
        self.assertIn('plans DC-BRIDGE, DC-HARBOUR, DC-LAKE', self.output)

    def test_the_keys_work_for_the_api(self):
        self.assertEqual(self.api('demo-carrier-7').get('/api/me').json(), {'carrier': 'CARRIER-7', 'plans': []})
        self.assertEqual(self.api('demo-planner').get('/api/me').json(),
                         {'carrier': None, 'plans': ['DC-BRIDGE', 'DC-HARBOUR', 'DC-LAKE']})
        page = self.api('demo-carrier-8').get('/api/bookings').json()
        self.assertGreater(page['count'], 0)
        self.assertTrue(all(b['is_simulated'] for b in page['results']))
        self.assertTrue(all(b['carrier'] == 'CARRIER-8' for b in page['results']))

    def test_demo_bookings_say_so_on_their_page(self):
        browser = Client()
        browser.post('/signin', {'access_key': self.keys['demo-carrier-7']})
        booking = Booking.objects.filter(carrier__code='CARRIER-7').first()
        self.assertContains(browser.get(f'/bookings/{booking.pk}'), '<dd>Made up for the demo</dd>')
        real = Booking.objects.create(slot=Slot.objects.filter(bookings__isnull=True, starts_at__gt=timezone.now()
                                                               + timedelta(days=1)).first(),
                                      carrier=booking.carrier, reference='REAL-1', pallets=2)
        self.assertNotContains(browser.get(f'/bookings/{real.pk}'), 'Made up for the demo')

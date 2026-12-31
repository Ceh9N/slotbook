from datetime import datetime, time, timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from booking.models import Booking, Carrier, CarrierMember, Dock, Site, SitePlanner, Slot


def token_client(user) -> APIClient:
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Token {Token.objects.create(user=user).key}')
    return client


class ApiTest(TestCase):
    """Two sites, two carriers and a planner for one site. Slots start tomorrow."""

    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.north = Site.objects.create(code='DC-NORTH', name='North depot', time_zone='Europe/Amsterdam')
        cls.west = Site.objects.create(code='DC-WEST', name='West depot', time_zone='America/New_York')
        cls.d1 = Dock.objects.create(site=cls.north, code='D1', name='Dock 1')
        cls.d2 = Dock.objects.create(site=cls.north, code='D2', name='Dock 2')
        cls.w1 = Dock.objects.create(site=cls.west, code='D1', name='Dock 1')

        cls.c7 = Carrier.objects.create(code='CARRIER-7', name='Carrier 7')
        cls.c8 = Carrier.objects.create(code='CARRIER-8', name='Carrier 8')
        cls.alice = users.create(username='carrier7-api')
        cls.bob = users.create(username='carrier8-api')
        cls.planner = users.create(username='north-planner')
        cls.nobody = users.create(username='no-role')
        CarrierMember.objects.create(user=cls.alice, carrier=cls.c7)
        CarrierMember.objects.create(user=cls.bob, carrier=cls.c8)
        SitePlanner.objects.create(user=cls.planner, site=cls.north)

    def setUp(self):
        self.c7_api = token_client(self.alice)
        self.c8_api = token_client(self.bob)
        self.planner_api = token_client(self.planner)
        self.tomorrow = self.north.today() + timedelta(days=1)

    def slot(self, dock=None, starts_in=timedelta(days=1), minutes=30) -> Slot:
        start = timezone.now().replace(second=0, microsecond=0) + starts_in
        return Slot.objects.create(dock=dock or self.d1, starts_at=start, ends_at=start + timedelta(minutes=minutes))

    def book(self, client, slot, reference='PO-1001', pallets=6):
        return client.post('/api/bookings', {'slot': slot.pk, 'reference': reference, 'pallets': pallets},
                           format='json')

    def slot_day(self, slot):
        return slot.dock.site.local(slot.starts_at).date().isoformat()

    def assertError(self, response, status, code, field=None):
        self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(response.json()['code'], code)
        self.assertTrue(response.json()['detail'])
        self.assertEqual(response.json().get('field'), field)


class AccessTest(ApiTest):

    def test_every_endpoint_needs_a_token(self):
        anonymous = APIClient()
        for path in ['/api/me', '/api/sites', '/api/sites/DC-NORTH/slots', '/api/bookings', '/api/bookings/1']:
            with self.subTest(path):
                self.assertError(anonymous.get(path), 401, 'not_authenticated')
        bad = APIClient()
        bad.credentials(HTTP_AUTHORIZATION='Token nope')
        self.assertError(bad.get('/api/me'), 401, 'not_authenticated')

    def test_me_tells_the_role(self):
        self.assertEqual(self.c7_api.get('/api/me').json(), {'carrier': 'CARRIER-7', 'plans': []})
        self.assertEqual(self.planner_api.get('/api/me').json(), {'carrier': None, 'plans': ['DC-NORTH']})

    def test_carriers_see_every_site_and_planners_their_own(self):
        self.assertEqual([s['code'] for s in self.c7_api.get('/api/sites').json()], ['DC-NORTH', 'DC-WEST'])
        self.assertEqual(self.planner_api.get('/api/sites').json(),
                         [{'code': 'DC-NORTH', 'name': 'North depot', 'time_zone': 'Europe/Amsterdam'}])
        self.assertEqual(token_client(self.nobody).get('/api/sites').json(), [])
        self.assertError(self.planner_api.get('/api/sites/DC-WEST/slots'), 404, 'not_found')

    def test_only_json_is_spoken(self):
        response = self.c7_api.post('/api/bookings', 'slot=1', content_type='application/x-www-form-urlencoded')
        self.assertError(response, 415, 'unsupported_media_type')
        response = self.c7_api.post('/api/bookings', '{"slot":', content_type='application/json')
        self.assertError(response, 400, 'invalid_json')
        self.assertError(self.c7_api.delete('/api/bookings'), 405, 'method_not_allowed')


class SlotListTest(ApiTest):

    def test_shows_a_local_day_with_both_clocks(self):
        start = datetime.combine(self.tomorrow, time(6), tzinfo=self.north.zone)
        Slot.objects.create(dock=self.d1, starts_at=start, ends_at=start + timedelta(minutes=30))
        body = self.c7_api.get(f'/api/sites/dc-north/slots?date={self.tomorrow}').json()
        self.assertEqual(body['site']['time_zone'], 'Europe/Amsterdam')
        self.assertEqual(body['date'], self.tomorrow.isoformat())
        [slot] = body['slots']
        self.assertTrue(slot['starts_at'].endswith('Z'))
        self.assertIn('T06:00:00+0', slot['local_start'])
        self.assertEqual((slot['dock'], slot['status'], slot['bookable']), ('D1', 'free', True))

    def test_carriers_learn_only_free_booked_or_yours(self):
        mine, theirs = self.slot(), self.slot(dock=self.d2)
        free = self.slot(starts_in=timedelta(days=1, minutes=30))
        self.book(self.c7_api, mine)
        self.book(self.c8_api, theirs, reference='X-1')
        slots = self.c7_api.get('/api/sites/DC-NORTH/slots', {'date': self.slot_day(mine)}).json()['slots']
        seen = {s['id']: s for s in slots}
        self.assertEqual(seen[mine.pk]['status'], 'yours')
        self.assertEqual(seen[theirs.pk]['status'], 'booked')
        self.assertEqual(seen[free.pk]['status'], 'free')
        self.assertFalse(seen[theirs.pk]['bookable'])
        self.assertNotIn('booking', seen[theirs.pk])
        self.assertNotIn('X-1', str(slots))

    def test_planners_see_who_booked(self):
        slot = self.slot()
        self.book(self.c8_api, slot, reference='X-1', pallets=4)
        slots = self.planner_api.get('/api/sites/DC-NORTH/slots', {'date': self.slot_day(slot)}).json()['slots']
        self.assertEqual(slots[0]['booking']['carrier'], 'CARRIER-8')
        self.assertEqual(slots[0]['booking']['pallets'], 4)
        self.assertFalse(slots[0]['bookable'])

    def test_filters_by_dock_and_hides_closed_docks(self):
        first = self.slot()
        self.slot(dock=self.d2)
        day = self.slot_day(first)
        response = self.c7_api.get('/api/sites/DC-NORTH/slots', {'date': day, 'dock': 'd2'})
        self.assertEqual(len(response.json()['slots']), 1)
        Dock.objects.filter(pk=self.d2.pk).update(is_active=False)
        self.assertEqual(len(self.c7_api.get('/api/sites/DC-NORTH/slots', {'date': day}).json()['slots']), 1)

    def test_a_slot_too_close_to_now_is_not_bookable(self):
        soon = self.slot(starts_in=timedelta(minutes=90))
        slots = self.c7_api.get('/api/sites/DC-NORTH/slots', {'date': self.slot_day(soon)}).json()['slots']
        self.assertFalse(next(s for s in slots if s['id'] == soon.pk)['bookable'])

    def test_refuses_odd_dates(self):
        for bad in ['tomorrow', '2027-13-01', (self.tomorrow + timedelta(days=90)).isoformat()]:
            with self.subTest(bad):
                self.assertError(self.c7_api.get('/api/sites/DC-NORTH/slots', {'date': bad}), 400,
                                 'invalid_input', 'date')


class BookTest(ApiTest):

    def test_books_a_free_slot_for_the_users_carrier(self):
        slot = self.slot()
        response = self.book(self.c7_api, slot, reference=' po-1001 ', pallets=33)
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual((body['status'], body['carrier'], body['reference'], body['pallets']),
                         ('confirmed', 'CARRIER-7', 'PO-1001', 33))
        self.assertEqual((body['slot']['site'], body['slot']['dock']), ('DC-NORTH', 'D1'))
        self.assertIsNone(body['cancelled_at'])
        self.assertFalse(Booking.objects.get().is_simulated)

    def test_a_carrier_cannot_book_for_another_carrier(self):
        slot = self.slot()
        response = self.c7_api.post('/api/bookings', {'slot': slot.pk, 'reference': 'PO-1', 'pallets': 1,
                                                      'carrier': 'CARRIER-8'}, format='json')
        self.assertEqual(response.json()['carrier'], 'CARRIER-7')

    def test_only_carriers_book(self):
        self.assertError(self.book(self.planner_api, self.slot()), 403, 'carriers_only')

    def test_checks_the_input(self):
        slot = self.slot()
        for body, field in [({'reference': 'PO-1', 'pallets': 1}, 'slot'),
                            ({'slot': 'one', 'reference': 'PO-1', 'pallets': 1}, 'slot'),
                            ({'slot': slot.pk, 'reference': 'po 1', 'pallets': 1}, 'reference'),
                            ({'slot': slot.pk, 'reference': 'PO-1', 'pallets': 0}, 'pallets'),
                            ({'slot': slot.pk, 'reference': 'PO-1', 'pallets': 34}, 'pallets')]:
            with self.subTest(body):
                self.assertError(self.c7_api.post('/api/bookings', body, format='json'), 400, 'invalid_input', field)
        self.assertError(self.book(self.c7_api, Slot(pk=999)), 400, 'unknown_slot', 'slot')
        self.assertFalse(Booking.objects.exists())

    @override_settings(SLOTBOOK={'BOOKING_CUTOFF_MINUTES': 120, 'MAX_PALLETS': 10, 'MAX_DAYS_AHEAD': 60})
    def test_limits_come_from_settings(self):
        response = self.book(self.c7_api, self.slot(), pallets=11)
        self.assertError(response, 400, 'invalid_input', 'pallets')
        self.assertIn('at most 10 pallets', response.json()['detail'])

    def test_refuses_a_taken_slot(self):
        slot = self.slot()
        self.book(self.c8_api, slot, reference='X-1')
        self.assertError(self.book(self.c7_api, slot), 409, 'slot_taken', 'slot')

    def test_refuses_a_slot_inside_the_cutoff_or_in_the_past(self):
        for starts_in in [timedelta(minutes=119), timedelta(hours=-1)]:
            with self.subTest(starts_in):
                self.assertError(self.book(self.c7_api, self.slot(starts_in=starts_in)), 409, 'too_late', 'slot')
        self.assertEqual(self.book(self.c7_api, self.slot(dock=self.d2, starts_in=timedelta(minutes=125))).status_code, 201)

    def test_refuses_a_closed_dock(self):
        slot = self.slot()
        Dock.objects.filter(pk=self.d1.pk).update(is_active=False)
        self.assertError(self.book(self.c7_api, slot), 409, 'dock_closed', 'slot')

    def test_a_delivery_is_booked_once(self):
        self.book(self.c7_api, self.slot())
        later = self.slot(starts_in=timedelta(days=2))
        self.assertError(self.book(self.c7_api, later), 409, 'reference_already_booked', 'reference')
        self.assertEqual(self.book(self.c8_api, later).status_code, 201)

    def test_a_cancelled_slot_can_be_booked_again(self):
        slot = self.slot()
        first = self.book(self.c8_api, slot, reference='X-1').json()
        self.c8_api.post(f'/api/bookings/{first["id"]}/cancel')
        self.assertEqual(self.book(self.c7_api, slot).status_code, 201)


class BookingListTest(ApiTest):

    def setUp(self):
        super().setUp()
        self.mine = self.book(self.c7_api, self.slot()).json()
        self.theirs = self.book(self.c8_api, self.slot(dock=self.d2), reference='X-1').json()
        self.west = self.book(self.c8_api, self.slot(dock=self.w1), reference='X-2').json()

    def ids(self, client, query=''):
        return [b['id'] for b in client.get('/api/bookings' + query).json()['results']]

    def test_carriers_see_their_own_bookings(self):
        self.assertEqual(self.ids(self.c7_api), [self.mine['id']])
        self.assertEqual(sorted(self.ids(self.c8_api)), sorted([self.theirs['id'], self.west['id']]))

    def test_planners_see_every_booking_at_their_site(self):
        self.assertEqual(sorted(self.ids(self.planner_api)), sorted([self.mine['id'], self.theirs['id']]))

    def test_someone_elses_booking_is_not_found(self):
        self.assertError(self.c7_api.get(f'/api/bookings/{self.theirs["id"]}'), 404, 'not_found')
        self.assertError(self.planner_api.get(f'/api/bookings/{self.west["id"]}'), 404, 'not_found')
        self.assertError(self.c7_api.post(f'/api/bookings/{self.theirs["id"]}/cancel'), 404, 'not_found')
        self.assertEqual(self.c7_api.get(f'/api/bookings/{self.mine["id"]}').json()['reference'], 'PO-1001')

    def test_filters(self):
        self.c8_api.post(f'/api/bookings/{self.west["id"]}/cancel')
        self.assertEqual(self.ids(self.c8_api, '?status=cancelled'), [self.west['id']])
        self.assertEqual(self.ids(self.c8_api, '?site=dc-north'), [self.theirs['id']])
        self.assertError(self.c8_api.get('/api/bookings?status=lost'), 400, 'invalid_input', 'status')


class CancelTest(ApiTest):

    def test_a_carrier_cancels_before_the_cutoff(self):
        booking = self.book(self.c7_api, self.slot()).json()
        response = self.c7_api.post(f'/api/bookings/{booking["id"]}/cancel')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'cancelled')
        self.assertIsNotNone(response.json()['cancelled_at'])
        self.assertError(self.c7_api.post(f'/api/bookings/{booking["id"]}/cancel'), 409, 'already_cancelled')

    def test_after_the_cutoff_only_the_planner_can_cancel(self):
        slot = self.slot(starts_in=timedelta(hours=3))
        booking = self.book(self.c7_api, slot).json()
        Slot.objects.filter(pk=slot.pk).update(starts_at=timezone.now() + timedelta(minutes=30),
                                               ends_at=timezone.now() + timedelta(minutes=60))
        self.assertError(self.c7_api.post(f'/api/bookings/{booking["id"]}/cancel'), 409, 'too_late')
        self.assertEqual(self.planner_api.post(f'/api/bookings/{booking["id"]}/cancel').status_code, 200)

    def test_nobody_cancels_after_the_slot(self):
        slot = self.slot(starts_in=timedelta(hours=3))
        booking = self.book(self.c7_api, slot).json()
        Slot.objects.filter(pk=slot.pk).update(starts_at=timezone.now() - timedelta(hours=1),
                                               ends_at=timezone.now() - timedelta(minutes=30))
        self.assertError(self.planner_api.post(f'/api/bookings/{booking["id"]}/cancel'), 409, 'slot_over')


class ApiUserCommandTest(TestCase):

    def run_command(self, *args):
        out = StringIO()
        call_command('api_user', *args, stdout=out)
        return out.getvalue().strip()

    def test_creates_a_carrier_user_with_a_token(self):
        key = self.run_command('carrier9-api', '--carrier', 'carrier-9')
        user = Token.objects.get(key=key).user
        self.assertFalse(user.has_usable_password())
        self.assertEqual(user.carrier_member.carrier.code, 'CARRIER-9')
        self.assertEqual(self.run_command('carrier9-api', '--carrier', 'CARRIER-9'), key)

    def test_creates_a_planner(self):
        Site.objects.create(code='DC-NORTH', name='North', time_zone='Europe/Amsterdam')
        key = self.run_command('north-planner', '--site', 'dc-north')
        self.assertEqual(Token.objects.get(key=key).user.planned_sites.get().site.code, 'DC-NORTH')

    def test_refuses_mistakes(self):
        for args, message in [(['x'], 'Give --carrier, --site or both.'),
                              (['x', '--site', 'NOPE'], 'No site with code NOPE.'),
                              (['x', '--carrier', 'bad code'], 'Use 2 to 20 capital letters')]:
            with self.subTest(args), self.assertRaisesMessage(CommandError, message):
                self.run_command(*args)


class SchemaTest(TestCase):
    """The OpenAPI document at /api/schema is made from the code, so it cannot drift."""

    PATHS = {'/api/me', '/api/sites', '/api/sites/{code}/slots', '/api/bookings', '/api/bookings/{id}',
             '/api/bookings/{id}/cancel'}

    def schema(self):
        import yaml
        response = self.client.get('/api/schema')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response['Content-Type'].startswith('application/vnd.oai.openapi'))
        return yaml.safe_load(response.content)

    def test_is_public_and_lists_every_endpoint(self):
        schema = self.schema()
        self.assertTrue(schema['openapi'].startswith('3.'))
        self.assertEqual(set(schema['paths']), self.PATHS)
        operations = [op for path in schema['paths'].values() for op in path.values()]
        self.assertEqual(len(operations), 7)
        self.assertTrue(all({'tokenAuth': []} in op['security'] for op in operations))
        self.assertIn('tokenAuth', schema['components']['securitySchemes'])

    def test_documents_errors_and_what_only_planners_see(self):
        schema = self.schema()
        book = schema['paths']['/api/bookings']['post']
        self.assertEqual(book['operationId'], 'book')
        self.assertEqual(set(book['responses']), {'201', '400', '401', '403', '409'})
        self.assertIn('slot_taken', book['responses']['409']['description'])
        components = schema['components']['schemas']
        self.assertEqual(set(components['Error']['properties']), {'code', 'detail', 'field'})
        self.assertEqual(components['Error']['required'], ['code', 'detail'])
        self.assertIn('booking', components['Slot']['properties'])
        self.assertNotIn('booking', components['Slot'].get('required', []))
        self.assertIn('is_simulated', components['Booking']['properties'])
        self.assertEqual(components['SlotStatusEnum']['enum'], ['free', 'booked', 'yours'])

    def test_also_as_json(self):
        response = self.client.get('/api/schema?format=json')
        self.assertEqual(response.json()['info']['title'], 'SlotBook API')

    def test_builds_without_warnings_and_is_valid_openapi(self):
        call_command('spectacular', '--validate', '--fail-on-warn', stdout=StringIO(), stderr=StringIO())

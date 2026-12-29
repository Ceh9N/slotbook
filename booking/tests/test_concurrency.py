"""Requests that arrive at the same moment, each on its own database connection.

TransactionTestCase commits for real, so the threads see each other's rows and locks
exactly as two gunicorn workers or two pods would.
"""

import threading
from collections import Counter
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from booking import services
from booking.errors import ConflictError
from booking.models import Booking, Carrier, CarrierMember, Dock, Site, SitePlanner, Slot


def at_once(requests):
    """Runs each request in its own thread, released together, and returns the results."""
    gate = threading.Barrier(len(requests))
    results = [None] * len(requests)

    def run(i, request):
        try:
            gate.wait()
            results[i] = request()
        except Exception as error:  # noqa: BLE001 - a failing thread reports what happened
            results[i] = error
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(i, r)) for i, r in enumerate(requests)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return results


class ConcurrencyTest(TransactionTestCase):

    def setUp(self):
        site = Site.objects.create(code='DC-NORTH', name='North depot', time_zone='Europe/Amsterdam')
        self.dock = Dock.objects.create(site=site, code='D1', name='Dock 1')
        start = timezone.now().replace(second=0, microsecond=0) + timedelta(days=1)
        self.slot = Slot.objects.create(dock=self.dock, starts_at=start, ends_at=start + timedelta(minutes=30))
        self.other_slot = Slot.objects.create(dock=self.dock, starts_at=start + timedelta(minutes=30),
                                              ends_at=start + timedelta(minutes=60))
        users = get_user_model().objects
        self.clients = []
        for n in range(8):
            carrier = Carrier.objects.create(code=f'CARRIER-{n}', name=f'Carrier {n}')
            user = users.create(username=f'carrier{n}-api')
            CarrierMember.objects.create(user=user, carrier=carrier)
            self.clients.append(self.client_for(user))
        planner = users.create(username='north-planner')
        SitePlanner.objects.create(user=planner, site=site)
        self.planner = self.client_for(planner)

    @staticmethod
    def client_for(user) -> APIClient:
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f'Token {Token.objects.create(user=user).key}')
        return client

    def post_booking(self, client, slot, reference='PO-1001'):
        def request():
            response = client.post('/api/bookings', {'slot': slot.pk, 'reference': reference, 'pallets': 4},
                                   format='json')
            return response.status_code, response.json().get('code')
        return request

    def test_two_carriers_at_once_get_one_booking_and_one_409(self):
        results = at_once([self.post_booking(c, self.slot) for c in self.clients[:2]])
        self.assertEqual(sorted(results, key=str), [(201, None), (409, 'slot_taken')])
        self.assertEqual(Booking.objects.filter(slot=self.slot, status='confirmed').count(), 1)

    def test_eight_carriers_at_once_get_one_booking(self):
        results = at_once([self.post_booking(c, self.slot) for c in self.clients])
        self.assertEqual(Counter(results), Counter({(201, None): 1, (409, 'slot_taken'): 7}))
        self.assertEqual(Booking.objects.filter(slot=self.slot).count(), 1)

    def test_one_delivery_in_two_slots_at_once_is_booked_once(self):
        client = self.clients[0]
        results = at_once([self.post_booking(client, self.slot), self.post_booking(client, self.other_slot)])
        self.assertEqual(sorted(results, key=str), [(201, None), (409, 'reference_already_booked')])
        self.assertEqual(Booking.objects.filter(reference='PO-1001', status='confirmed').count(), 1)

    def test_cancelling_twice_at_once_cancels_once(self):
        carrier = self.clients[0]
        booking = carrier.post('/api/bookings', {'slot': self.slot.pk, 'reference': 'PO-1', 'pallets': 1},
                               format='json').json()

        def cancel(client):
            def request():
                response = client.post(f'/api/bookings/{booking["id"]}/cancel')
                return response.status_code, response.json().get('code')
            return request

        results = at_once([cancel(carrier), cancel(self.planner)])
        self.assertEqual(sorted(results, key=str), [(200, None), (409, 'already_cancelled')])

    def test_a_freed_slot_is_rebooked_once(self):
        first = self.clients[0].post('/api/bookings', {'slot': self.slot.pk, 'reference': 'PO-1', 'pallets': 1},
                                     format='json').json()
        self.clients[0].post(f'/api/bookings/{first["id"]}/cancel')
        results = at_once([self.post_booking(c, self.slot) for c in self.clients[1:5]])
        self.assertEqual(Counter(results), Counter({(201, None): 1, (409, 'slot_taken'): 3}))


class DatabaseGuardTest(TransactionTestCase):
    """The database refuses a second booking even when the code's own check is skipped."""

    def setUp(self):
        site = Site.objects.create(code='DC-NORTH', name='North depot', time_zone='Europe/Amsterdam')
        dock = Dock.objects.create(site=site, code='D1', name='Dock 1')
        start = timezone.now() + timedelta(days=1)
        self.slot = Slot.objects.create(dock=dock, starts_at=start, ends_at=start + timedelta(minutes=30))
        self.c1 = Carrier.objects.create(code='CARRIER-1', name='Carrier 1')
        self.c2 = Carrier.objects.create(code='CARRIER-2', name='Carrier 2')

    def test_one_confirmed_booking_per_slot(self):
        Booking.objects.create(slot=self.slot, carrier=self.c1, reference='A-1', pallets=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Booking.objects.create(slot=self.slot, carrier=self.c2, reference='B-1', pallets=1)
        Booking.objects.filter(slot=self.slot).update(status='cancelled', cancelled_at=timezone.now())
        Booking.objects.create(slot=self.slot, carrier=self.c2, reference='B-1', pallets=1)

    def test_a_race_past_the_check_still_answers_slot_taken(self):
        Booking.objects.create(slot=self.slot, carrier=self.c1, reference='A-1', pallets=1)
        actor = services.Actor(user_id=0, carrier=self.c2, site_ids=frozenset())
        with mock.patch.object(services, 'slot_taken', return_value=False):
            with self.assertRaises(ConflictError) as raised:
                services.book(actor, self.slot.pk, 'B-1', 1)
        self.assertEqual(raised.exception.code, 'slot_taken')

from datetime import UTC, date, datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.templatetags.static import static
from django.test import Client, TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token

from booking.models import Booking, Carrier, CarrierMember, Dock, Site, SitePlanner, Slot


class WebTest(TestCase):
    """A site in Amsterdam with two docks, two carriers and a planner."""

    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.site = Site.objects.create(code='DC-NORTH', name='North depot', time_zone='Europe/Amsterdam')
        cls.d1 = Dock.objects.create(site=cls.site, code='D1', name='Dock 1')
        cls.d2 = Dock.objects.create(site=cls.site, code='D2', name='Dock 2')
        cls.c7 = Carrier.objects.create(code='CARRIER-7', name='Carrier 7')
        cls.c8 = Carrier.objects.create(code='CARRIER-8', name='Carrier 8')
        cls.alice = users.create(username='carrier7-api')
        cls.bob = users.create(username='carrier8-api')
        cls.planner = users.create(username='north-planner')
        CarrierMember.objects.create(user=cls.alice, carrier=cls.c7)
        CarrierMember.objects.create(user=cls.bob, carrier=cls.c8)
        SitePlanner.objects.create(user=cls.planner, site=cls.site)
        cls.keys = {u.username: Token.objects.create(user=u).key for u in [cls.alice, cls.bob, cls.planner]}

    def signed_in(self, user) -> Client:
        client = Client()
        client.force_login(user)
        return client

    def slot(self, dock=None, starts_in=timedelta(days=1)) -> Slot:
        start = timezone.now().replace(second=0, microsecond=0) + starts_in
        return Slot.objects.create(dock=dock or self.d1, starts_at=start, ends_at=start + timedelta(minutes=30))

    def day_of(self, slot) -> str:
        return self.site.local(slot.starts_at).date().isoformat()

    def booking(self, slot, carrier=None, reference='PO-1001', pallets=6) -> Booking:
        return Booking.objects.create(slot=slot, carrier=carrier or self.c7, reference=reference, pallets=pallets)


class SignInTest(WebTest):

    def test_pages_need_signing_in(self):
        for path in ['/', '/sites', '/sites/DC-NORTH', '/bookings', '/bookings/1', '/slots/1/book']:
            with self.subTest(path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response['Location'].startswith('/signin?next='))

    def test_signs_in_with_the_api_key(self):
        response = self.client.post('/signin', {'access_key': f'  {self.keys["carrier7-api"]} '})
        self.assertRedirects(response, '/', fetch_redirect_response=False)
        self.assertContains(self.client.get('/sites'), 'Carrier <strong>CARRIER-7</strong>')

    def test_a_wrong_key_says_so_and_keeps_nothing(self):
        response = self.client.post('/signin', {'access_key': 'nope'})
        self.assertEqual(response.status_code, 422)
        self.assertContains(response, '<title>Error: Sign in · SlotBook</title>', status_code=422)
        self.assertContains(response, 'That key is not valid.', status_code=422)
        self.assertContains(response, 'aria-invalid="true"', status_code=422)
        self.assertNotContains(response, 'value="nope"', status_code=422)
        self.assertEqual(self.client.post('/signin', {'access_key': ''}).status_code, 422)

    def test_goes_back_to_the_page_asked_for_but_never_off_site(self):
        key = self.keys['carrier7-api']
        response = self.client.post('/signin?next=/bookings', {'access_key': key})
        self.assertRedirects(response, '/bookings', fetch_redirect_response=False)
        other = Client()
        response = other.post('/signin?next=https://evil.example/', {'access_key': key})
        self.assertRedirects(response, '/', fetch_redirect_response=False)

    def test_sign_out_needs_a_post_with_a_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.alice)
        self.assertEqual(client.get('/signout').status_code, 405)
        response = client.post('/signout')
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, 'The form expired', status_code=403)

    def test_a_planner_of_one_site_lands_on_its_board(self):
        response = self.signed_in(self.planner).get('/')
        self.assertRedirects(response, '/sites/DC-NORTH', fetch_redirect_response=False)
        self.assertContains(self.signed_in(self.planner).get('/sites'), 'Planner <strong>DC-NORTH</strong>')


class BoardTest(WebTest):

    def test_the_board_shows_the_day_on_the_site_clock(self):
        tomorrow = self.site.today() + timedelta(days=1)
        start = datetime.combine(tomorrow, time(6), tzinfo=self.site.zone)
        Slot.objects.create(dock=self.d1, starts_at=start, ends_at=start + timedelta(minutes=30))
        response = self.signed_in(self.alice).get(f'/sites/dc-north/{tomorrow}')
        self.assertContains(response, 'Times in Europe/Amsterdam')
        self.assertContains(response, '<strong>06:00</strong>–06:30')
        self.assertContains(response, '<span class="state">Free</span>')
        self.assertContains(response, '<span class="state">No slot</span>')  # D2 has no slot then

    def test_the_board_without_a_day_opens_today(self):
        response = self.signed_in(self.alice).get('/sites/DC-NORTH')
        self.assertRedirects(response, f'/sites/DC-NORTH/{self.site.today()}', fetch_redirect_response=False)

    def test_carriers_see_yours_and_booked_but_not_who(self):
        mine, theirs = self.slot(), self.slot(dock=self.d2)
        self.booking(mine)
        self.booking(theirs, carrier=self.c8, reference='SECRET-REF')
        response = self.signed_in(self.alice).get(f'/sites/DC-NORTH/{self.day_of(mine)}')
        self.assertContains(response, '<span class="state">Yours</span>')
        self.assertContains(response, '<span class="state">Booked</span>')
        self.assertContains(response, 'PO-1001')
        self.assertNotContains(response, 'SECRET-REF')
        self.assertNotContains(response, 'CARRIER-8')

    def test_planners_see_who_booked_and_cannot_book(self):
        slot = self.slot()
        self.slot(dock=self.d2)
        self.booking(slot, carrier=self.c8, reference='X-1', pallets=4)
        response = self.signed_in(self.planner).get(f'/sites/DC-NORTH/{self.day_of(slot)}')
        self.assertContains(response, 'CARRIER-8 · X-1 · 4 pal.')
        self.assertNotContains(response, '/book"')

    def test_a_slot_inside_the_cutoff_is_closed(self):
        soon = self.slot(starts_in=timedelta(minutes=90))
        response = self.signed_in(self.alice).get(f'/sites/DC-NORTH/{self.day_of(soon)}')
        self.assertContains(response, '<span class="state">Closed</span>')
        self.assertNotContains(response, f'/slots/{soon.pk}/book')

    def test_an_empty_day_says_why(self):
        response = self.signed_in(self.alice).get(f'/sites/DC-NORTH/{self.site.today() + timedelta(days=3)}')
        self.assertContains(response, 'The site is closed that day, or its slots have not been made yet.')

    def test_a_clock_change_day_shows_the_zone_of_every_time(self):
        day = date(2027, 3, 28)
        with self.settings(SLOTBOOK={'BOOKING_CUTOFF_MINUTES': 120, 'MAX_PALLETS': 33, 'MAX_DAYS_AHEAD': 3650}):
            for hour in (1, 3):
                start = datetime.combine(day, time(hour), tzinfo=self.site.zone)
                Slot.objects.create(dock=self.d1, starts_at=start, ends_at=start + timedelta(minutes=30))
            response = self.signed_in(self.alice).get(f'/sites/DC-NORTH/{day}')
        self.assertContains(response, 'from CET to CEST')
        self.assertContains(response, '<span class="zone">CET</span>')
        self.assertContains(response, '<span class="zone">CEST</span>')

    def test_when_the_clocks_go_back_each_end_of_a_slot_has_its_own_zone(self):
        day = date(2027, 10, 31)  # 03:00 CEST becomes 02:00 CET
        first = datetime(2027, 10, 31, 0, 0, tzinfo=UTC)  # 02:00 CEST
        for n in range(3):  # 02:00 CEST, 02:30 CEST, 02:00 CET
            start = first + timedelta(minutes=30 * n)
            Slot.objects.create(dock=self.d1, starts_at=start, ends_at=start + timedelta(minutes=30))
        with self.settings(SLOTBOOK={'BOOKING_CUTOFF_MINUTES': 120, 'MAX_PALLETS': 33, 'MAX_DAYS_AHEAD': 3650}):
            response = self.signed_in(self.alice).get(f'/sites/DC-NORTH/{day}')
        self.assertContains(response, '<strong>02:00</strong>–02:30 <span class="zone">CEST</span>')
        self.assertContains(response, '<strong>02:30</strong> <span class="zone">CEST</span>–02:00 '
                                      '<span class="zone">CET</span>')
        self.assertContains(response, '<strong>02:00</strong>–02:30 <span class="zone">CET</span>')
        self.assertContains(response, ': book 02:00 CEST at D1')
        self.assertContains(response, ': book 02:00 CET at D1')
        crossing = Slot.objects.get(starts_at=first + timedelta(minutes=30))
        booking = self.booking(crossing)
        self.assertContains(self.signed_in(self.alice).get(f'/bookings/{booking.pk}'),
                            'Sun 31 Oct 2027, 02:30 CEST–02:00 CET')

    def test_days_far_away_and_unknown_sites_are_not_found(self):
        client = self.signed_in(self.alice)
        for path in [f'/sites/DC-NORTH/{self.site.today() + timedelta(days=400)}', '/sites/DC-NORTH/soon',
                     '/sites/NOPE']:
            with self.subTest(path):
                response = client.get(path)
                self.assertEqual(response.status_code, 404)
                self.assertContains(response, 'Not found', status_code=404)


class BookTest(WebTest):

    def test_books_a_slot_and_shows_it(self):
        slot = self.slot()
        client = self.signed_in(self.alice)
        page = client.get(f'/slots/{slot.pk}/book')
        self.assertContains(page, 'Book dock D1')
        response = client.post(f'/slots/{slot.pk}/book', {'reference': 'po-1001', 'pallets': '12'})
        booking = Booking.objects.get()
        self.assertRedirects(response, f'/bookings/{booking.pk}?done=booked', fetch_redirect_response=False)
        detail = client.get(f'/bookings/{booking.pk}?done=booked')
        self.assertContains(detail, 'Slot booked.')
        self.assertContains(detail, 'PO-1001')
        self.assertContains(detail, 'Cancel booking')

    def test_mistakes_keep_the_input_and_say_why(self):
        slot = self.slot()
        response = self.signed_in(self.alice).post(f'/slots/{slot.pk}/book', {'reference': 'po 1', 'pallets': '99'})
        self.assertEqual(response.status_code, 422)
        self.assertContains(response, '<title>Error: Book D1 · SlotBook</title>', status_code=422)
        self.assertContains(response, 'Use 2 to 20 capital letters', status_code=422)
        self.assertContains(response, 'at most 33 pallets', status_code=422)
        self.assertContains(response, 'value="99"', status_code=422)
        self.assertFalse(Booking.objects.exists())

    def test_a_slot_taken_meanwhile_answers_409_with_a_way_back(self):
        slot = self.slot()
        self.booking(slot, carrier=self.c8, reference='X-1')
        response = self.signed_in(self.alice).post(f'/slots/{slot.pk}/book', {'reference': 'PO-1', 'pallets': '1'})
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, 'This slot is already booked.', status_code=409)
        self.assertContains(response, 'Choose another slot', status_code=409)

    def test_a_reference_booked_elsewhere_is_shown_on_its_field(self):
        self.booking(self.slot(), reference='PO-1')
        later = self.slot(starts_in=timedelta(days=2))
        response = self.signed_in(self.alice).post(f'/slots/{later.pk}/book', {'reference': 'PO-1', 'pallets': '1'})
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, 'id="reference-error"', status_code=409)

    def test_planners_cannot_book(self):
        response = self.signed_in(self.planner).get(f'/slots/{self.slot().pk}/book')
        self.assertContains(response, 'Only carriers book slots', status_code=403)

    def test_input_is_escaped(self):
        response = self.signed_in(self.alice).post(f'/slots/{self.slot().pk}/book',
                                                   {'reference': '<script>', 'pallets': '1'})
        self.assertNotContains(response, '<script>', status_code=422)


class BookingsTest(WebTest):

    def test_carriers_list_their_own_upcoming_bookings(self):
        self.booking(self.slot(), reference='MINE-1')
        self.booking(self.slot(dock=self.d2), carrier=self.c8, reference='THEIRS-1')
        response = self.signed_in(self.alice).get('/bookings')
        self.assertContains(response, 'My bookings')
        self.assertContains(response, 'MINE-1')
        self.assertNotContains(response, 'THEIRS-1')

    def test_planners_list_every_booking_at_their_site(self):
        self.booking(self.slot(), reference='MINE-1')
        self.booking(self.slot(dock=self.d2), carrier=self.c8, reference='THEIRS-1')
        response = self.signed_in(self.planner).get('/bookings')
        self.assertContains(response, 'MINE-1')
        self.assertContains(response, 'THEIRS-1')

    def test_past_and_cancelled_are_apart(self):
        booking = self.booking(self.slot(), reference='GONE-1')
        Booking.objects.filter(pk=booking.pk).update(status='cancelled', cancelled_at=timezone.now())
        client = self.signed_in(self.alice)
        self.assertContains(client.get('/bookings'), 'No upcoming bookings')
        self.assertContains(client.get('/bookings?show=past'), 'GONE-1')

    def test_someone_elses_booking_is_not_found(self):
        theirs = self.booking(self.slot(), carrier=self.c8)
        client = self.signed_in(self.alice)
        for path in [f'/bookings/{theirs.pk}', f'/bookings/{theirs.pk}/cancel']:
            with self.subTest(path):
                self.assertEqual(client.get(path).status_code, 404)
        self.assertEqual(client.post(f'/bookings/{theirs.pk}/cancel').status_code, 404)


class CancelTest(WebTest):

    def test_cancels_after_asking(self):
        booking = self.booking(self.slot())
        client = self.signed_in(self.alice)
        self.assertContains(client.get(f'/bookings/{booking.pk}/cancel'), 'Cancel this booking?')
        response = client.post(f'/bookings/{booking.pk}/cancel')
        self.assertRedirects(response, f'/bookings/{booking.pk}?done=cancelled', fetch_redirect_response=False)
        page = client.get(f'/bookings/{booking.pk}?done=cancelled')
        self.assertContains(page, 'Booking cancelled.')
        self.assertContains(page, '<dt>Cancelled</dt>')
        self.assertNotContains(page, 'href="/bookings/%d/cancel"' % booking.pk)

    def test_after_the_cutoff_the_carrier_is_told_to_ask_the_site(self):
        booking = self.booking(self.slot(starts_in=timedelta(minutes=60)))
        client = self.signed_in(self.alice)
        self.assertContains(client.get(f'/bookings/{booking.pk}'), 'Ask the site to cancel it.')
        self.assertRedirects(client.get(f'/bookings/{booking.pk}/cancel'), f'/bookings/{booking.pk}')
        response = client.post(f'/bookings/{booking.pk}/cancel')
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, '<title>Error: ', status_code=409)
        self.assertContains(self.signed_in(self.planner).get(f'/bookings/{booking.pk}'), 'Cancel booking')

    def test_a_notice_is_never_user_text(self):
        booking = self.booking(self.slot())
        response = self.signed_in(self.alice).get(f'/bookings/{booking.pk}?done=<b>hi</b>')
        self.assertNotContains(response, '<b>hi</b>')
        self.assertNotContains(response, 'role="status"')


class PageBasicsTest(WebTest):

    def test_security_headers(self):
        response = self.client.get('/signin')
        policy = response['Content-Security-Policy']
        self.assertIn("default-src 'self'", policy)
        self.assertIn("frame-ancestors 'none'", policy)
        self.assertNotIn('unsafe-inline', policy)
        self.assertEqual(response['X-Frame-Options'], 'DENY')
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')

    def test_no_inline_styles_or_scripts(self):
        client = self.signed_in(self.alice)
        slot = self.slot()
        for path in ['/signin', '/sites', f'/sites/DC-NORTH/{self.day_of(slot)}', f'/slots/{slot.pk}/book',
                     '/bookings']:
            with self.subTest(path):
                html = (client if path != '/signin' else Client()).get(path).content.decode()
                self.assertNotIn('<style', html)
                self.assertNotIn('style=', html)
                self.assertNotIn('<script', html)

    def test_styles_are_served_with_a_hashed_name(self):
        url = static('css/app.css')
        self.assertRegex(url, r'^/static/css/app\.[0-9a-f]{12}\.css$')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn('max-age', response['Cache-Control'])

    def test_the_api_still_answers_in_json(self):
        response = self.client.get('/api/me')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()['code'], 'not_authenticated')

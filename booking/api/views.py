from datetime import date, timedelta

from django.conf import settings
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from booking import services
from booking.errors import DomainError
from booking.models import Booking, Site

from .serializers import BookingSerializer, NewBookingSerializer, SiteSerializer, SlotSerializer


def actor(request) -> services.Actor:
    if not hasattr(request, '_actor'):
        request._actor = services.Actor.of(request.user)
    return request._actor


class Me(APIView):
    """Who the token belongs to and what they can do."""

    def get(self, request):
        who = actor(request)
        return Response({
            'carrier': who.carrier.code if who.carrier else None,
            'plans': sorted(Site.objects.filter(pk__in=who.site_ids).values_list('code', flat=True)),
        })


class SiteList(generics.ListAPIView):
    serializer_class = SiteSerializer
    pagination_class = None

    def get_queryset(self):
        return services.visible_sites(actor(self.request))


class SiteSlots(APIView):
    """GET /api/sites/{code}/slots?date=YYYY-MM-DD&dock=D1: one local day of slots."""

    def get(self, request, code):
        who = actor(request)
        site = get_object_or_404(services.visible_sites(who), code=code.upper())
        today = site.today()
        day = self.day(request.query_params.get('date'), today)
        slots = services.day_slots(site, day)
        if dock := request.query_params.get('dock'):
            slots = slots.filter(dock__code=dock.upper())
        now = timezone.now()
        context = {'site': site, 'actor': who, 'bookable': lambda slot: services.bookable(slot, now)}
        return Response({
            'site': SiteSerializer(site).data,
            'date': day.isoformat(),
            'slots': SlotSerializer(slots, many=True, context=context).data,
        })

    @staticmethod
    def day(text, today: date) -> date:
        if not text:
            return today
        try:
            day = date.fromisoformat(text)
        except ValueError:
            raise DomainError('invalid_input', 'Use a date like 2027-01-05.', field='date') from None
        ahead = settings.SLOTBOOK['MAX_DAYS_AHEAD']
        if not today - timedelta(days=ahead) <= day <= today + timedelta(days=ahead):
            raise DomainError('invalid_input', f'Ask for a day within {ahead} days of today.', field='date')
        return day


class BookingList(generics.ListAPIView):
    """GET lists the bookings the user can see; POST books a slot."""

    serializer_class = BookingSerializer

    def get_queryset(self):
        bookings = services.visible_bookings(actor(self.request))
        wanted = self.request.query_params.get('status')
        if wanted:
            if wanted not in Booking.Status.values:
                raise DomainError('invalid_input', 'Status is confirmed or cancelled.', field='status')
            bookings = bookings.filter(status=wanted)
        if site := self.request.query_params.get('site'):
            bookings = bookings.filter(slot__dock__site__code=site.upper())
        return bookings

    def post(self, request):
        form = NewBookingSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        booking = services.book(actor(request), data['slot'], data['reference'], data['pallets'])
        booking = services.visible_bookings(actor(request)).get(pk=booking.pk)
        return Response(BookingSerializer(booking).data, status=status.HTTP_201_CREATED)


class BookingDetail(generics.RetrieveAPIView):
    serializer_class = BookingSerializer

    def get_queryset(self):
        return services.visible_bookings(actor(self.request))


class CancelBooking(APIView):
    def post(self, request, pk):
        who = actor(request)
        booking = get_object_or_404(services.visible_bookings(who), pk=pk)
        booking = services.cancel(who, booking)
        return Response(BookingSerializer(booking).data)

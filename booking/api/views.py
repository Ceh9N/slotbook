from datetime import date, timedelta

from django.conf import settings
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (OpenApiParameter, OpenApiResponse, extend_schema, extend_schema_view,
                                   inline_serializer)
from rest_framework import generics, serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from booking import services
from booking.errors import DomainError
from booking.models import Booking, Site

from .serializers import BookingSerializer, ErrorSerializer, NewBookingSerializer, SiteSerializer, SlotSerializer

ERRORS = {
    401: 'No token, or an unknown one: `not_authenticated`.',
    403: 'Only carriers book: `carriers_only`.',
    404: 'Not there, or not yours to see: `not_found`.',
}


def errors(*statuses: int, bad: str = '', conflict: str = '') -> dict:
    """Error responses for the schema. ``bad`` and ``conflict`` say what 400 and 409 mean here."""
    texts = ERRORS | {400: bad, 409: conflict}
    return {code: OpenApiResponse(ErrorSerializer, description=texts[code]) for code in statuses}


def actor(request) -> services.Actor:
    if not hasattr(request, '_actor'):
        request._actor = services.Actor.of(request.user)
    return request._actor


class Me(APIView):
    """Who the token belongs to and what they can do."""

    @extend_schema(operation_id='me', summary='The carrier you book for and the sites you plan',
                   description='A user can book for one carrier, plan sites, or both.', responses={
        200: inline_serializer('Me', {
            'carrier': serializers.CharField(allow_null=True, help_text='null when you do not book.'),
            'plans': serializers.ListField(child=serializers.CharField(), help_text='Codes of the sites you plan.'),
        }),
        **errors(401),
    })
    def get(self, request):
        who = actor(request)
        return Response({
            'carrier': who.carrier.code if who.carrier else None,
            'plans': sorted(Site.objects.filter(pk__in=who.site_ids).values_list('code', flat=True)),
        })


@extend_schema_view(get=extend_schema(
    operation_id='listSites', summary='Sites you can see: all for carriers, your own for planners',
    description='`time_zone` is the IANA zone of the site\'s clock, such as Europe/Amsterdam.',
    responses={200: SiteSerializer(many=True), **errors(401)}))
class SiteList(generics.ListAPIView):
    serializer_class = SiteSerializer
    pagination_class = None

    def get_queryset(self):
        return services.visible_sites(actor(self.request))


class SiteSlots(APIView):
    """GET /api/sites/{code}/slots?date=YYYY-MM-DD&dock=D1: one local day of slots."""

    @extend_schema(
        operation_id='daySlots', summary="One day of slots on the site's clock",
        description="The slots of the site's active docks that start on one local day, by start and dock. "
                    'On the night the clocks go back a local time appears twice: `starts_at` and the offset '
                    'in `local_start` tell the two apart.',
        parameters=[
            OpenApiParameter('code', str, OpenApiParameter.PATH, description='Site code, such as DC-HARBOUR.'),
            OpenApiParameter('date', OpenApiTypes.DATE, description="A local day. Default: the site's today. "
                             'At most 60 days away by default.'),
            OpenApiParameter('dock', str, description='Only this dock, such as D1.'),
        ],
        responses={
            200: inline_serializer('SiteDay', {
                'site': SiteSerializer(),
                'date': serializers.DateField(),
                'slots': SlotSerializer(many=True),
            }),
            **errors(400, 401, 404, bad='A date that is not YYYY-MM-DD or too far away: `invalid_input`.'),
        },
    )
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


@extend_schema_view(
    get=extend_schema(
        operation_id='listBookings',
        summary="Your carrier's bookings, or every booking at the sites you plan",
        description='Ordered by slot start, 50 per page. Bookings of other carriers and sites are not listed.',
        parameters=[
            OpenApiParameter('status', str, enum=Booking.Status.values),
            OpenApiParameter('site', str, description='Only this site.'),
        ],
        responses={200: BookingSerializer(many=True), **errors(400, 401, bad='An unknown status: `invalid_input`.')},
    ),
    post=extend_schema(
        operation_id='book', summary='Book a slot for your carrier',
        description='The slot must be free, at an active dock, and start more than the cut-off from now '
                    '(120 minutes by default). A delivery reference is confirmed in one slot at a time. Two '
                    'requests for one slot at the same moment get one 201 and one 409 `slot_taken`.',
        request=NewBookingSerializer,
        responses={
            201: OpenApiResponse(BookingSerializer, description='Booked.'),
            **errors(400, 401, 403, 409,
                     bad='`invalid_json`, `invalid_input` with the `field` at fault, or `unknown_slot`.',
                     conflict='`slot_taken`, `too_late`, `dock_closed` or `reference_already_booked`.'),
        },
    ),
)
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


@extend_schema_view(get=extend_schema(operation_id='getBooking', summary='One booking you can see',
                                      responses={200: BookingSerializer, **errors(401, 404)}))
class BookingDetail(generics.RetrieveAPIView):
    serializer_class = BookingSerializer

    def get_queryset(self):
        return services.visible_bookings(actor(self.request))


class CancelBooking(APIView):
    @extend_schema(
        operation_id='cancelBooking',
        summary='Cancel a booking: carriers until the cut-off, planners until the slot ends',
        description='The slot is free again at once. Two cancels at the same moment get one 200 and one 409.',
        parameters=[OpenApiParameter('id', int, OpenApiParameter.PATH)],
        request=None,
        responses={
            200: OpenApiResponse(BookingSerializer, description='The booking, now cancelled.'),
            **errors(401, 404, 409, conflict='`already_cancelled`, `too_late` for carriers after the cut-off, '
                                             'or `slot_over` for planners after the slot ended.'),
        },
    )
    def post(self, request, pk):
        who = actor(request)
        booking = get_object_or_404(services.visible_bookings(who), pk=pk)
        booking = services.cancel(who, booking)
        return Response(BookingSerializer(booking).data)

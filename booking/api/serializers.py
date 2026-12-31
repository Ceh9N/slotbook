from django.conf import settings
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.fields import SkipField

from booking.models import Booking, Site, Slot, code_validator


class CodeField(serializers.CharField):
    """A code such as a delivery reference: trimmed, upper case, then checked."""

    def __init__(self, **kwargs):
        super().__init__(max_length=20, validators=[code_validator], **kwargs)

    def to_internal_value(self, data):
        return super().to_internal_value(data).strip().upper()


class SiteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Site
        fields = ['code', 'name', 'time_zone']
        read_only_fields = fields


def local(instant, site: Site) -> str:
    return site.local(instant).isoformat()


class SlotBookingSerializer(serializers.ModelSerializer):
    """Who booked a slot. Only planners of the site get it; carriers never do."""

    carrier = serializers.CharField(source='carrier.code')

    class Meta:
        model = Booking
        fields = ['id', 'carrier', 'reference', 'pallets']
        read_only_fields = fields

    def get_attribute(self, slot):
        if not (slot.confirmed and self.context['actor'].plans(self.context['site'].pk)):
            raise SkipField
        return slot.confirmed[0]


class SlotSerializer(serializers.ModelSerializer):
    """A slot as one user sees it. Carriers only learn whether a slot is free or theirs."""

    dock = serializers.CharField(source='dock.code')
    local_start = serializers.SerializerMethodField(help_text="The start on the site's clock, with its offset.")
    local_end = serializers.SerializerMethodField(help_text="The end on the site's clock, with its offset.")
    status = serializers.SerializerMethodField(help_text='`yours` when your carrier booked it.')
    bookable = serializers.SerializerMethodField(help_text='Whether you can book it now. Always false for planners.')
    # Not read_only, which the schema would show as always there. Slots are never written.
    booking = SlotBookingSerializer(required=False, source='*',
                                    help_text='Only for planners of the site, when the slot is booked.')

    class Meta:
        model = Slot
        fields = ['id', 'dock', 'starts_at', 'ends_at', 'local_start', 'local_end', 'status', 'bookable', 'booking']
        read_only_fields = ['id', 'starts_at', 'ends_at']

    @extend_schema_field(OpenApiTypes.DATETIME)
    def get_local_start(self, slot):
        return local(slot.starts_at, self.context['site'])

    @extend_schema_field(OpenApiTypes.DATETIME)
    def get_local_end(self, slot):
        return local(slot.ends_at, self.context['site'])

    @extend_schema_field(serializers.ChoiceField(choices=['free', 'booked', 'yours']))
    def get_status(self, slot):
        if not slot.confirmed:
            return 'free'
        if slot.confirmed[0].carrier_id == getattr(self.context['actor'].carrier, 'pk', None):
            return 'yours'
        return 'booked'

    @extend_schema_field(OpenApiTypes.BOOL)
    def get_bookable(self, slot):
        return self.context['actor'].carrier is not None and self.context['bookable'](slot)


class BookingSlotSerializer(serializers.ModelSerializer):
    site = serializers.CharField(source='dock.site.code')
    dock = serializers.CharField(source='dock.code')
    local_start = serializers.SerializerMethodField(help_text="The start on the site's clock, with its offset.")
    local_end = serializers.SerializerMethodField(help_text="The end on the site's clock, with its offset.")

    class Meta:
        model = Slot
        fields = ['id', 'site', 'dock', 'starts_at', 'ends_at', 'local_start', 'local_end']
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.DATETIME)
    def get_local_start(self, slot):
        return local(slot.starts_at, slot.dock.site)

    @extend_schema_field(OpenApiTypes.DATETIME)
    def get_local_end(self, slot):
        return local(slot.ends_at, slot.dock.site)


class BookingSerializer(serializers.ModelSerializer):
    carrier = serializers.CharField(source='carrier.code')
    slot = BookingSlotSerializer()

    class Meta:
        model = Booking
        fields = ['id', 'status', 'carrier', 'reference', 'pallets', 'slot', 'created_at', 'cancelled_at',
                  'is_simulated']
        read_only_fields = fields


class NewBookingSerializer(serializers.Serializer):
    slot = serializers.IntegerField(min_value=1, help_text='The id of a free slot.')
    reference = CodeField(help_text='Delivery or order number: 2 to 20 capital letters, digits or dashes. '
                                    'Lower case is turned into upper case.')
    pallets = serializers.IntegerField(min_value=1, help_text='1 to the most per booking, 33 by default.')

    def validate_pallets(self, value):
        most = settings.SLOTBOOK['MAX_PALLETS']
        if value > most:
            raise serializers.ValidationError(f'One booking brings at most {most} pallets.')
        return value


class ErrorSerializer(serializers.Serializer):
    """Every error has this shape."""

    code = serializers.CharField(help_text='Stable, for programs: for example `slot_taken` or `too_late`.')
    detail = serializers.CharField(help_text='For people.')
    field = serializers.CharField(required=False, help_text='The input at fault, when there is one.')

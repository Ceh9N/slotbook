from django.conf import settings
from rest_framework import serializers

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


def local(instant, site: Site) -> str:
    return site.local(instant).isoformat()


class SlotSerializer(serializers.ModelSerializer):
    """A slot as one user sees it. Carriers only learn whether a slot is free or theirs."""

    dock = serializers.CharField(source='dock.code')
    local_start = serializers.SerializerMethodField()
    local_end = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    bookable = serializers.SerializerMethodField()

    class Meta:
        model = Slot
        fields = ['id', 'dock', 'starts_at', 'ends_at', 'local_start', 'local_end', 'status', 'bookable']

    def get_local_start(self, slot):
        return local(slot.starts_at, self.context['site'])

    def get_local_end(self, slot):
        return local(slot.ends_at, self.context['site'])

    def get_status(self, slot):
        if not slot.confirmed:
            return 'free'
        if slot.confirmed[0].carrier_id == getattr(self.context['actor'].carrier, 'pk', None):
            return 'yours'
        return 'booked'

    def get_bookable(self, slot):
        return self.context['actor'].carrier is not None and self.context['bookable'](slot)

    def to_representation(self, slot):
        data = super().to_representation(slot)
        if self.context['actor'].plans(self.context['site'].pk) and slot.confirmed:
            booking = slot.confirmed[0]
            data['booking'] = {'id': booking.pk, 'carrier': booking.carrier.code,
                               'reference': booking.reference, 'pallets': booking.pallets}
        return data


class BookingSlotSerializer(serializers.ModelSerializer):
    site = serializers.CharField(source='dock.site.code')
    dock = serializers.CharField(source='dock.code')
    local_start = serializers.SerializerMethodField()
    local_end = serializers.SerializerMethodField()

    class Meta:
        model = Slot
        fields = ['id', 'site', 'dock', 'starts_at', 'ends_at', 'local_start', 'local_end']

    def get_local_start(self, slot):
        return local(slot.starts_at, slot.dock.site)

    def get_local_end(self, slot):
        return local(slot.ends_at, slot.dock.site)


class BookingSerializer(serializers.ModelSerializer):
    carrier = serializers.CharField(source='carrier.code')
    slot = BookingSlotSerializer()

    class Meta:
        model = Booking
        fields = ['id', 'status', 'carrier', 'reference', 'pallets', 'slot', 'created_at', 'cancelled_at']


class NewBookingSerializer(serializers.Serializer):
    slot = serializers.IntegerField(min_value=1)
    reference = CodeField()
    pallets = serializers.IntegerField(min_value=1)

    def validate_pallets(self, value):
        most = settings.SLOTBOOK['MAX_PALLETS']
        if value > most:
            raise serializers.ValidationError(f'One booking brings at most {most} pallets.')
        return value

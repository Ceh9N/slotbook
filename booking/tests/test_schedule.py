from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from booking.schedule import Period, closing, day_slots, exists, instants, without_overlaps

AMS = ZoneInfo('Europe/Amsterdam')
NYC = ZoneInfo('America/New_York')

# In 2027 Amsterdam moves the clock from 02:00 to 03:00 on 28 March and from 03:00 back to
# 02:00 on 31 October.
SPRING = date(2027, 3, 28)
AUTUMN = date(2027, 10, 31)


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def starts(periods: list[Period], zone: ZoneInfo = AMS) -> list[str]:
    """Slot starts as the site's clock shows them, with the UTC offset."""
    return [p.starts_at.astimezone(zone).strftime('%H:%M%z') for p in periods]


class WallClockTest(SimpleTestCase):

    def test_an_ordinary_time_happens_once(self):
        self.assertEqual(instants(AMS, date(2027, 1, 5), time(9)), [utc('2027-01-05T08:00')])
        self.assertEqual(instants(AMS, date(2027, 7, 5), time(9)), [utc('2027-07-05T07:00')])

    def test_a_time_in_the_spring_gap_never_happens(self):
        self.assertFalse(exists(datetime(2027, 3, 28, 2, 30, tzinfo=AMS)))
        self.assertEqual(instants(AMS, SPRING, time(2, 30)), [])

    def test_a_time_in_the_autumn_overlap_happens_twice(self):
        self.assertEqual(instants(AMS, AUTUMN, time(2, 30)),
                         [utc('2027-10-31T00:30'), utc('2027-10-31T01:30')])

    def test_closing_in_the_gap_is_never_after_the_jump(self):
        self.assertLessEqual(closing(AMS, SPRING, time(2, 30)), utc('2027-03-28T01:00'))

    def test_closing_in_the_overlap_is_the_later_time(self):
        self.assertEqual(closing(AMS, AUTUMN, time(2, 30)), utc('2027-10-31T01:30'))


class DaySlotsTest(SimpleTestCase):

    def test_an_ordinary_day(self):
        slots = day_slots(AMS, date(2027, 1, 5), time(6), time(8), 30)
        self.assertEqual(starts(slots), ['06:00+0100', '06:30+0100', '07:00+0100', '07:30+0100'])
        self.assertEqual(slots[0], Period(utc('2027-01-05T05:00'), utc('2027-01-05T05:30')))

    def test_a_slot_that_does_not_fit_before_closing_is_left_out(self):
        slots = day_slots(AMS, date(2027, 1, 5), time(6), time(7, 15), 30)
        self.assertEqual(starts(slots), ['06:00+0100', '06:30+0100'])

    def test_summer_and_winter_give_the_same_local_times(self):
        winter = day_slots(AMS, date(2027, 1, 5), time(6), time(14), 60)
        summer = day_slots(AMS, date(2027, 7, 5), time(6), time(14), 60)
        self.assertEqual([s[:5] for s in starts(winter)], [s[:5] for s in starts(summer)])
        self.assertEqual(summer[0].starts_at, utc('2027-07-05T04:00'))

    def test_the_spring_night_skips_the_missing_hour(self):
        slots = day_slots(AMS, SPRING, time(1), time(4), 30)
        self.assertEqual(starts(slots), ['01:00+0100', '01:30+0100', '03:00+0200', '03:30+0200'])
        self.assertEqual(slots[1].ends_at, slots[2].starts_at)

    def test_the_autumn_night_has_the_repeated_hour_twice(self):
        slots = day_slots(AMS, AUTUMN, time(1), time(4), 30)
        self.assertEqual(starts(slots), ['01:00+0200', '01:30+0200', '02:00+0200', '02:30+0200',
                                         '02:00+0100', '02:30+0100', '03:00+0100', '03:30+0100'])
        for before, after in zip(slots, slots[1:]):
            self.assertEqual(before.ends_at, after.starts_at)

    def test_long_slots_never_overlap_across_the_jump(self):
        slots = day_slots(AMS, SPRING, time(0), time(6), 90)
        self.assertEqual(starts(slots), ['00:00+0100', '01:30+0100', '04:30+0200'])
        for before, after in zip(slots, slots[1:]):
            self.assertLessEqual(before.ends_at, after.starts_at)

    def test_another_zone_changes_on_another_day(self):
        # New York moves its clocks on 14 March 2027, Amsterdam not until 28 March.
        new_york = day_slots(NYC, date(2027, 3, 14), time(1), time(4), 60)
        self.assertEqual(starts(new_york, NYC), ['01:00-0500', '03:00-0400'])
        amsterdam = day_slots(AMS, date(2027, 3, 14), time(1), time(4), 60)
        self.assertEqual(starts(amsterdam), ['01:00+0100', '02:00+0100', '03:00+0100'])

    def test_every_slot_is_in_utc(self):
        for slot in day_slots(AMS, date(2027, 1, 5), time(6), time(8), 30):
            self.assertEqual(slot.starts_at.utcoffset().total_seconds(), 0)

    def test_hours_must_make_sense(self):
        with self.assertRaises(ValueError):
            day_slots(AMS, date(2027, 1, 5), time(8), time(6), 30)
        with self.assertRaises(ValueError):
            day_slots(AMS, date(2027, 1, 5), time(6), time(8), 0)


class WithoutOverlapsTest(SimpleTestCase):

    def test_keeps_the_earlier_of_two_overlapping_periods(self):
        a = Period(utc('2027-01-05T08:00'), utc('2027-01-05T09:00'))
        b = Period(utc('2027-01-05T08:30'), utc('2027-01-05T09:30'))
        c = Period(utc('2027-01-05T09:00'), utc('2027-01-05T10:00'))
        self.assertEqual(without_overlaps([c, b, a]), [a, c])

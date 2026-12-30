# Rules

SlotBook is built without a real operator behind it, so every rule below is marked with
where it comes from:

- **S**: stated by a source, such as a standard or the operator.
- **D**: follows from data.
- **A**: an assumption made for this demo. It is configurable or easy to change, and is
  listed under open questions.

## Time

| Rule | Source |
| --- | --- |
| Every instant is stored in UTC (`timestamptz`). | S: PostgreSQL and Django with `USE_TZ` |
| Each site has one IANA time zone, such as `Europe/Amsterdam`. Times are shown and opening hours are read in it. | A |
| A site's day runs from local midnight to the next local midnight, so it lasts 23, 24 or 25 hours. | A |

## Opening hours and slots

| Rule | Source |
| --- | --- |
| Opening hours are set per site and weekday in local wall-clock time, with a slot length. A weekday can have several stretches. | A |
| Opening hours do not cross midnight. A night shift is two stretches on two weekdays. | A |
| A slot is 5 to 720 minutes long. | A |
| Slot starts follow the wall clock from the opening time: opens, opens + length, and so on. | A |
| A slot lasts its length in real time, also across a clock change. | A |
| A start that does not exist because the clock jumps forward is skipped. | A |
| A start that happens twice because the clock goes back gives two slots, one in each hour. | A |
| A slot that would overlap the one before it is dropped, and so is one that would end after closing time. | A |
| A closing time that does not exist counts as the moment the clock jumps, so no slot runs past it. | A |
| Every active dock at a site gets the same slots. An inactive dock gets none. | A |
| Two slots at one dock never overlap; touching ends are fine. The database enforces this. | A |
| Generating slots again creates only the missing ones and never changes or removes a slot. | A |

## Bookings

| Rule | Source |
| --- | --- |
| A booking holds a carrier, a delivery reference and a number of pallets, from 1 to `SLOTBOOK_MAX_PALLETS` (default 33, a full 13.6 m trailer of euro pallets). | A |
| A slot takes one confirmed booking. The database enforces this, also for requests at the same moment. | A |
| A carrier books and cancels until `SLOTBOOK_BOOKING_CUTOFF_MINUTES` (default 120) before the slot starts. | A |
| A planner can cancel any booking at their site until the slot ends, for example after a no-show. | A |
| A carrier's delivery reference is confirmed in one slot at a time. The database enforces this. | A |
| A cancelled slot can be booked again. | A |
| No names, phone numbers, plates or free text about people are stored. | S: privacy by design |
| A booking is confirmed or cancelled. A cancelled booking has the time it was cancelled. | A |
| Demo bookings are flagged `is_simulated`. | S: portfolio standard |
| A slot with bookings, and a dock with slots, cannot be deleted. | A |

## Who can do what

| Rule | Source |
| --- | --- |
| API users sign in with a token; the screens take the same token as an access key. A user books for one carrier, plans one or more sites, or both. | A |
| A screen session ends after 12 hours or when the browser closes. | A |
| Carriers see every site's slots, but only whether a slot is free, booked or theirs. They never see another carrier's bookings. | A |
| Planners see the bookings at their own sites, with carrier, reference and pallets, and cannot book. | A |
| A booking the user cannot see answers 404, so its existence is not revealed. | A |
| Usernames are pseudonymous, such as `carrier7-api`. | S: privacy by design |

## Open questions

1. Should a slot change length on a clock-change night, or keep its real length as now?
2. Do sites ever open across midnight in one stretch, and should that be one stretch?
3. Is one truck per dock per slot right, or do some docks take two small deliveries?
4. Should different docks at one site have different hours or slot lengths?
5. How far ahead should slots be generated, and by a scheduled job or by hand?
6. What happens to bookings when opening hours change after slots were made?
7. Is the pallet limit per booking, per slot or per dock, and does it differ by dock?
8. What is the real cut-off for booking and cancelling, and is it the same for every site?
9. Should planners book on a carrier's behalf, for example after a phone call?
10. Should a carrier be able to move a booking to another slot in one step?

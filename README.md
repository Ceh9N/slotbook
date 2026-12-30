# SlotBook

SlotBook lets carriers book a time slot at a warehouse's loading docks. Each
site publishes its opening hours in its own time zone; SlotBook turns them
into slots that are stored in UTC, so a slot means the same moment for the
site, the carrier and the server, also on the nights the clocks change.

> In progress. Phase 4 of 5: screens for carriers and site planners.
> Demo data and screenshots come next.

## Screens

Open http://localhost:8085 and sign in with an access key (see
[Access keys](#access-keys)). The screens are server-rendered HTML with no
JavaScript and work on a phone.

| Screen | What it is for |
| --- | --- |
| Sites | Every site with its local time. |
| Day board | One local day: a row per start time, a ticket per dock, each *Free*, *Yours*, *Booked* or *Closed*. |
| Book | A slot's time on the site's clock, and the delivery reference and pallets. |
| Bookings | Upcoming, or past and cancelled. Carriers see their own, planners their sites'. |
| Booking | One booking, and cancelling while it is still allowed. |

A carrier sees another carrier's slot only as *Booked*. On a day the clocks
change, the board says so and shows CET or CEST next to every time. Colours,
layout and accessibility checks are in [docs/DESIGN.md](docs/DESIGN.md).

## How slots are made

A site sets its opening hours per weekday in local time, for example Monday
06:00–14:00 in 30-minute slots. `generate_slots` turns those hours into slots
for every active dock. With one dock open Monday to Friday 06:00–14:00:

```bash
python manage.py generate_slots DC-NORTH --from 2027-01-04 --days 14
# DC-NORTH: created 160 slots for 14 days from 2027-01-04, 0 were there already.
```

Running it again creates only what is missing.

Daylight saving time is where wall-clock hours and real time disagree. For a
site in Amsterdam open 01:00–04:00 in 30-minute slots:

| Night | Slots, local time |
| --- | --- |
| Ordinary | 01:00, 01:30, 02:00, 02:30, 03:00, 03:30 |
| 28 March 2027, clocks go forward at 02:00 | 01:00, 01:30, 03:00, 03:30: the missing hour has no slots |
| 31 October 2027, clocks go back at 03:00 | 01:00, 01:30, 02:00, 02:30, 02:00, 02:30, 03:00, 03:30: the repeated hour has slots twice |

Each slot keeps its real length, and slots never overlap. These choices are
assumptions; [docs/RULES.md](docs/RULES.md) lists every rule with its source
and the open questions.

## API

JSON over HTTP with a token: `Authorization: Token <key>`. Times are given
twice: in UTC (`starts_at`) and on the site's clock (`local_start`).

| Method and path | Who | What it does |
| --- | --- | --- |
| `GET /api/me` | anyone | The carrier you book for and the sites you plan. |
| `GET /api/sites` | anyone | Sites you can see: all for carriers, your own for planners. |
| `GET /api/sites/{code}/slots?date=&dock=` | anyone | One local day of slots, today by default. |
| `GET /api/bookings?status=&site=` | anyone | Your carrier's bookings, or every booking at your sites. 50 per page. |
| `POST /api/bookings` | carriers | Book a slot: `{"slot": 231, "reference": "PO-1001", "pallets": 12}`. |
| `GET /api/bookings/{id}` | anyone | One booking you can see. |
| `POST /api/bookings/{id}/cancel` | both | Cancel a booking. |

A carrier sees each slot as `free`, `booked` or `yours`, and whether it can
still be booked. A planner also sees who booked it:

```json
{
  "id": 231, "dock": "D1",
  "starts_at": "2026-12-30T00:00:00Z", "ends_at": "2026-12-30T00:30:00Z",
  "local_start": "2026-12-30T01:00:00+01:00", "local_end": "2026-12-30T01:30:00+01:00",
  "status": "booked", "bookable": false,
  "booking": {"id": 1, "carrier": "CARRIER-7", "reference": "PO-1001", "pallets": 12}
}
```

Rules for booking and cancelling:

- Only carriers book, and always for their own carrier.
- A slot takes one confirmed booking. A cancelled slot is free again.
- Carriers book and cancel until 120 minutes before the slot starts.
  Planners can cancel until the slot ends.
- A delivery reference is booked in one slot at a time per carrier.
- A booking brings 1 to 33 pallets.

The cut-off and pallet limit are assumptions, set with
`SLOTBOOK_BOOKING_CUTOFF_MINUTES` and `SLOTBOOK_MAX_PALLETS`.

Errors always look the same, with a `field` when one input is at fault:

```json
{"code": "slot_taken", "detail": "This slot is already booked.", "field": "slot"}
```

| Status | Codes |
| --- | --- |
| 400 | `invalid_input`, `invalid_json`, `unknown_slot` |
| 401 | `not_authenticated` |
| 403 | `carriers_only` |
| 404 | `not_found`, also for bookings of other carriers or sites |
| 409 | `slot_taken`, `too_late`, `dock_closed`, `reference_already_booked`, `already_cancelled`, `slot_over` |

### Access keys

One key works for the API and the screens. Keys are made with a command and
usernames are pseudonymous:

```bash
python manage.py api_user carrier7-api --carrier CARRIER-7
python manage.py api_user north-planner --site DC-NORTH
```

## Two bookings at once

Two carriers can press "book" for the same slot in the same millisecond, on
two different servers. SlotBook gives one of them the slot and the other a
`409 slot_taken`, never both. Two things make that so:

1. **A row lock on the slot.** Booking runs in one transaction that starts
   with `SELECT ... FOR UPDATE` on the slot. A second request for the same
   slot waits for the first to commit, then sees the booking and answers 409.
   Requests for different slots do not wait for each other.
2. **A constraint in the database.** A partial unique index allows one
   confirmed booking per slot, and one confirmed booking per carrier and
   delivery reference. If anything gets past the checks, PostgreSQL refuses
   the insert, and the error is turned into the same 409 with the same code.

Cancelling locks the booking first, so a carrier and a planner who cancel at
once get one `200` and one `409 already_cancelled`.

Checked with 10 tokens booking one slot at once, split over the two
Kubernetes replicas: 1 booking, 9 times `409 slot_taken`, and one confirmed
row in the database.

## Data model

| Model | What it is |
| --- | --- |
| `Site` | A warehouse with a code, a name and an IANA time zone. |
| `Dock` | A loading dock at a site. Inactive docks get no new slots. |
| `OpeningHours` | One stretch of opening hours on one weekday, with a slot length. |
| `Slot` | A stretch of time at one dock, start and end in UTC. |
| `Carrier` | A haulage company, known by its code. |
| `CarrierMember`, `SitePlanner` | Which API users book for a carrier and which plan a site. |
| `Booking` | A carrier's delivery reference and pallet count in a slot; confirmed or cancelled. |

PostgreSQL enforces the rules that must never break, also if code has a bug:

- two slots at one dock cannot overlap: an exclusion constraint on
  `tstzrange(starts_at, ends_at)` with `btree_gist`;
- a slot ends after it starts; opening hours close after they open, on a
  weekday from 0 to 6, with slots of 5 to 720 minutes;
- a booking has at least one pallet, a known status, and a cancel time
  exactly when it is cancelled;
- a slot has one confirmed booking, and a carrier's reference is confirmed
  in one slot at a time;
- a dock with slots and a slot with bookings cannot be deleted.

Bookings hold company codes and references only. No names, phone numbers or
other details about people are stored.

## Run with Docker

```bash
docker compose up --build
```

The app is on http://localhost:8085 with PostgreSQL in a second container.
Python is not needed on your computer. `/healthz` answers when the app runs,
`/readyz` when the database answers too. To try the slot generator:

```bash
docker compose exec web python manage.py shell -c "
from datetime import time
from booking.models import Site, Dock, OpeningHours
site = Site.objects.create(code='DC-NORTH', name='North depot', time_zone='Europe/Amsterdam')
Dock.objects.create(site=site, code='D1', name='Dock 1')
for weekday in range(5):
    OpeningHours.objects.create(site=site, weekday=weekday, opens=time(6), closes=time(14), slot_minutes=30)
"
docker compose exec web python manage.py generate_slots DC-NORTH --days 14
```

## Run on Kubernetes

Requires Docker, kind and kubectl.

```bash
./k8s/local-up.sh
kubectl --context kind-portfolio -n slotbook port-forward service/slotbook 8085:80
```

The script creates a local cluster named `portfolio` if needed, builds the
image, starts PostgreSQL, runs the migrations as a Job and deploys two
replicas. The database password and Django secret key are generated on first
deploy and never stored in the repository. Stop the Docker version first,
because both use port 8085. To remove it:

```bash
kubectl --context kind-portfolio delete namespace slotbook
```

## Tests

```bash
docker compose --profile test run --build --rm test
```

The tests run on PostgreSQL 17, the same as in Kubernetes, because the
overlap rule lives in the database. They cover slots on ordinary days and on
both clock-change nights in Amsterdam and New York, long slots across the
jump, slots that do not fit before closing, every database constraint,
comparing instants rather than wall clocks, the length of a local day,
generating slots again, the commands and their errors, the health checks,
that the models match the migrations, the API (tokens, what each role can
see and do, other carriers' bookings answering 404, the cut-off, pallet
limits from settings, every error code and its shape) and the screens
(sign-in with a key and safe redirects, what each role sees on the board, the
clock change notice, forms with mistakes, 409 and 403 pages, cancelling, CSRF,
security headers and no inline styles or scripts).

`test_concurrency.py` sends requests from parallel threads, each with its own
database connection, released together by a barrier: two and eight carriers
for one slot, one delivery in two slots, two cancels of one booking, and
rebooking a freed slot. Each case gives exactly one success. Two more tests
skip the code's own check to show the database still refuses a second
booking and the API still answers `slot_taken`. Before the fix, two carriers
both got the slot and eight got it six times.

## Project layout

```text
booking/schedule.py         Opening hours to UTC slots, plain Python
booking/models.py           Sites, docks, hours, slots, bookings and their constraints
booking/services.py         Slot generation, booking and cancelling rules
booking/errors.py           Errors with stable codes
booking/api/                REST API: views, serializers, error format
booking/web/                Screens: views, forms, sign-in with an access key
booking/templates/          Django templates
booking/static/             CSS and logo, served by WhiteNoise
booking/management/         generate_slots and api_user commands
booking/tests/              Tests
config/                     Django settings and URLs
docs/RULES.md               Rules, their source, open questions
docs/DESIGN.md              Screen design and accessibility checks
k8s/                        Kubernetes manifests and local-up.sh
```

## Tech stack

- Python 3.15, Django 6.1, Django REST framework 3.18
- Django templates and plain CSS, no JavaScript; WhiteNoise for static files
- PostgreSQL 17 with `btree_gist`, psycopg 3
- gunicorn
- Docker and Kubernetes (kind)

## Known limits

- **PostgreSQL only.** The overlap rule needs range types and GiST indexes,
  so there is no SQLite mode.
- **Keys do not expire.** Keys are made with a command and there is no
  rotation yet. Screen sessions end after 12 hours or when the browser closes.
- **No sign-in throttling.** Wrong keys are not rate limited yet; keys are
  40 random hex characters.
- **HTTP locally.** Set `DJANGO_SECURE_COOKIES=1` behind HTTPS so cookies are
  only sent over it.

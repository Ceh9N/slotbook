# SlotBook

SlotBook lets carriers book a time slot at a warehouse's loading docks. Each
site publishes its opening hours in its own time zone; SlotBook turns them
into slots that are stored in UTC, so a slot means the same moment for the
site, the carrier and the server, also on the nights the clocks change.

![Day board of DC-HARBOUR for carrier CARRIER-7: three docks, three of its own bookings](docs/screenshots/board.png)

## Screens

Open <http://localhost:8085/> after `docker compose up --build` and sign in
with a key from the [demo data](#demo-data). The screens are server-rendered
HTML with no JavaScript and work on a phone.

| Screen | What it is for |
| --- | --- |
| Sites | Every site with its local time. |
| Day board | One local day: a row per start time, a ticket per dock, each *Free*, *Yours*, *Booked* or *Closed*. |
| Book | A slot's time on the site's clock, and the delivery reference and pallets. |
| Bookings | Upcoming, or past and cancelled. Carriers see their own, planners their sites'. |
| Booking | One booking, and cancelling while it is still allowed. |

A carrier sees another carrier's slot only as *Booked*, as above. A planner
sees who booked each slot, the delivery reference and the pallets:

![The same day for the planner of DC-HARBOUR: carrier, reference and pallets in every booked slot](docs/screenshots/board-planner.png)

On a day the clocks change, the board says so and shows CET or CEST next to
every time. On 31 October 2027 02:00 and 02:30 happen twice, and the slot
across the change runs from 02:30 CEST to 02:00 CET:

![Night of 31 October 2027 in Amsterdam: 02:00 and 02:30 appear in CEST and again in CET](docs/screenshots/clock-change.png)

This night site is the example from [How slots are made](#how-slots-are-made),
added by hand for the picture, with `SLOTBOOK_MAX_DAYS_AHEAD` raised to look
that far ahead. The demo sites close at night.

| Booking with mistakes | My bookings | A demo booking |
| --- | --- | --- |
| ![Book form on a phone with two errors](docs/screenshots/book-errors-mobile.png) | ![Upcoming bookings on three sites, each on its own clock](docs/screenshots/bookings-mobile.png) | ![Booking PO-41832 marked as made up for the demo](docs/screenshots/booking-mobile.png) |

Colours, layout and accessibility checks are in [docs/DESIGN.md](docs/DESIGN.md).

## Demo data

```bash
docker compose up --build -d
docker compose exec web python manage.py load_demo
```

```text
Demo: 3 sites, 702 slots and 369 bookings added, for 7 days back and 14 days from today.
Access keys for the screens and the API (made-up users):
  demo-carrier-7  <key>  books for CARRIER-7
  demo-carrier-8  <key>  books for CARRIER-8
  demo-planner    <key>  plans DC-BRIDGE, DC-HARBOUR, DC-LAKE
```

Sign in with one of the keys, or send it to the API. The demo has three sites
on three clocks:

![Three sites, each with its own local time](docs/screenshots/sites.png)

| Site | Time zone | Docks | Open | Slots |
| --- | --- | --- | --- | --- |
| DC-HARBOUR | Europe/Amsterdam | 3 | Monday to Saturday, 06:00–14:00 | 60 minutes |
| DC-BRIDGE | Europe/London | 2 | Monday to Friday, 07:00–14:30 | 90 minutes |
| DC-LAKE | Europe/Helsinki | 2 | Monday to Friday, 08:00–16:00 | 120 minutes |

Four carriers, CARRIER-7, CARRIER-8, CARRIER-12 and CARRIER-21, have
bookings in about half of the slots from a week ago to two weeks ahead, and
some of them are cancelled. Days are counted from each site's today, and the
same slots get the same bookings in any database.

- Every code, name and reference is made up. Demo bookings are flagged
  `is_simulated`: the API returns it and the booking page says so.
- Running it again adds only what is missing: slots for new days, and
  bookings for days at a demo site that have none, in free slots only. A site
  that exists is left as it is, and other bookings are never changed.
- It only runs with `SLOTBOOK_DEMO=1`, which Docker Compose and the local
  Kubernetes manifests set. Never set it with real data: the demo makes users
  and prints their keys.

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
| `GET /api/schema` | anyone, no key | This API as OpenAPI 3. |

A carrier sees each slot as `free`, `booked` or `yours`, and whether it can
still be booked. A planner also sees who booked it.
[docs/API.md](docs/API.md) has every field, parameter and error code, with
real answers from the demo. `GET /api/schema` describes the same API as
OpenAPI 3; it is made from the code, and a test checks it is valid.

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

Bookings of other carriers or sites answer `404 not_found`, the same as
bookings that do not exist.

### Access keys

One key works for the API and the screens. The demo prints keys for its
users. Other keys are made with a command, and usernames are pseudonymous:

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
`/readyz` when the database answers too. Then load the demo:

```bash
docker compose exec web python manage.py load_demo
```

## Run on Kubernetes

Requires Docker, kind and kubectl.

```bash
./k8s/local-up.sh
kubectl --context kind-portfolio -n slotbook exec deploy/slotbook -- python manage.py load_demo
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
security headers and no inline styles or scripts). They also cover the demo
data (three clocks, the same bookings in any database, loading again, a week
later, existing sites and real bookings left alone, off unless switched on)
and the OpenAPI document (every endpoint, the error responses, valid OpenAPI
built without warnings).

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
booking/demo.py             Made-up demo sites, carriers and bookings
booking/models.py           Sites, docks, hours, slots, bookings and their constraints
booking/services.py         Slot generation, booking and cancelling rules
booking/errors.py           Errors with stable codes
booking/api/                REST API: views, serializers, error format
booking/web/                Screens: views, forms, sign-in with an access key
booking/templates/          Django templates
booking/static/             CSS and logo, served by WhiteNoise
booking/management/         generate_slots, api_user and load_demo commands
booking/tests/              Tests
config/                     Django settings and URLs
docs/API.md                 API reference with examples
docs/RULES.md               Rules, their source, open questions
docs/DESIGN.md              Screen design and accessibility checks
docs/screenshots/           Screenshots for this README
k8s/                        Kubernetes manifests and local-up.sh
```

## Tech stack

- Python 3.15, Django 6.1, Django REST framework 3.18
- drf-spectacular for the OpenAPI document
- Django templates and plain CSS, no JavaScript; WhiteNoise for static files
- PostgreSQL 17 with `btree_gist`, psycopg 3
- gunicorn
- Docker and Kubernetes (kind)

## Known limits

- **PostgreSQL only.** The overlap rule needs range types and GiST indexes,
  so there is no SQLite mode.
- **No setup screens.** Sites, docks, opening hours and carriers are set up
  in code or `manage.py shell`, as `booking/demo.py` does.
- **Keys do not expire.** Keys are made with a command and there is no
  rotation yet. Screen sessions end after 12 hours or when the browser closes.
- **No sign-in throttling.** Wrong keys are not rate limited yet; keys are
  40 random hex characters.
- **HTTP locally.** Set `DJANGO_SECURE_COOKIES=1` behind HTTPS so cookies are
  only sent over it.

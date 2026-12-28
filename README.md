# SlotBook

SlotBook lets carriers book a time slot at a warehouse's loading docks. Each
site publishes its opening hours in its own time zone; SlotBook turns them
into slots that are stored in UTC, so a slot means the same moment for the
site, the carrier and the server, also on the nights the clocks change.

> In progress. Phase 1 of 5: data model, PostgreSQL and time zones.
> The booking API comes next.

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

## Data model

| Model | What it is |
| --- | --- |
| `Site` | A warehouse with a code, a name and an IANA time zone. |
| `Dock` | A loading dock at a site. Inactive docks get no new slots. |
| `OpeningHours` | One stretch of opening hours on one weekday, with a slot length. |
| `Slot` | A stretch of time at one dock, start and end in UTC. |
| `Booking` | A carrier code, a delivery reference and a pallet count in a slot; confirmed or cancelled. |

PostgreSQL enforces the rules that must never break, also if code has a bug:

- two slots at one dock cannot overlap: an exclusion constraint on
  `tstzrange(starts_at, ends_at)` with `btree_gist`;
- a slot ends after it starts; opening hours close after they open, on a
  weekday from 0 to 6, with slots of 5 to 720 minutes;
- a booking has at least one pallet, a known status, and a cancel time
  exactly when it is cancelled;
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
generating slots again, the command and its errors, the health checks, and
that the models match the migrations.

## Project layout

```text
booking/schedule.py         Opening hours to UTC slots, plain Python
booking/models.py           Sites, docks, hours, slots, bookings and their constraints
booking/services.py         Slot generation in the database
booking/management/         generate_slots command
booking/tests/              Tests
config/                     Django settings and URLs
docs/RULES.md               Rules, their source, open questions
k8s/                        Kubernetes manifests and local-up.sh
```

## Tech stack

- Python 3.15, Django 6.1
- PostgreSQL 17 with `btree_gist`, psycopg 3
- gunicorn
- Docker and Kubernetes (kind)

## Known limits

- **PostgreSQL only.** The overlap rule needs range types and GiST indexes,
  so there is no SQLite mode.
- **No booking yet.** Bookings exist in the database; the API to make and
  cancel them comes in the next phase.
- **No sign-in yet.** There is nothing to sign in to so far.

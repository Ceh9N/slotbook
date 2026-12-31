# SlotBook API

JSON over HTTP under `/api`. The examples below are real answers from the
[demo data](../README.md#demo-data); only the keys are left out.

The same API is described as OpenAPI 3 at `GET /api/schema` (YAML, or JSON
with `?format=json`). It is made from the code, so it always matches. Load it
into Swagger Editor, Postman or a client generator.

## Access keys

Every request needs a key in the `Authorization` header:

```bash
curl -H "Authorization: Token $KEY" http://localhost:8085/api/me
```

```json
{"carrier": "CARRIER-7", "plans": []}
```

A key belongs to one user. A user books for one carrier, plans one or more
sites, or both. `manage.py load_demo` prints keys for the demo users and
`manage.py api_user` makes new ones. The same key signs in to the screens.

Without a key, or with an unknown one:

```json
HTTP 401
{"code": "not_authenticated", "detail": "Authentication credentials were not provided."}
```

## Times

Every slot gives its times twice:

| Field | Example | Meaning |
| --- | --- | --- |
| `starts_at`, `ends_at` | `2027-01-05T05:00:00Z` | The instant, in UTC. Use these to compare and sort. |
| `local_start`, `local_end` | `2027-01-05T06:00:00+01:00` | The same instant on the site's clock, with its offset. Use these to show. |

A day, as in `?date=2027-01-05`, is a day on the site's clock. On the night
the clocks go back a local time happens twice. In Amsterdam on 31 October
2027 there are two slots at 02:00: `02:00:00+02:00` (CEST) and
`02:00:00+01:00` (CET), an hour apart in `starts_at`.

## Who sees what

| | Carrier | Planner of a site |
| --- | --- | --- |
| Sites | All | Their own |
| Slots | `free`, `yours` or `booked`, without who booked | Who booked, the reference and pallets |
| Bookings | Their carrier's | Every booking at their sites |
| Book | Yes, for their carrier | No: `403 carriers_only` |
| Cancel | Until the cut-off, 120 minutes before the slot | Until the slot ends |

Bookings a user may not see answer `404 not_found`, the same as bookings that
do not exist.

## Endpoints

### `GET /api/me`

The carrier you book for (`null` if none) and the codes of the sites you plan.

### `GET /api/sites`

```json
[
  {"code": "DC-BRIDGE", "name": "Bridge depot", "time_zone": "Europe/London"},
  {"code": "DC-HARBOUR", "name": "Harbour depot", "time_zone": "Europe/Amsterdam"},
  {"code": "DC-LAKE", "name": "Lake depot", "time_zone": "Europe/Helsinki"}
]
```

### `GET /api/sites/{code}/slots?date=&dock=`

One local day of slots at the site's active docks, by start and dock. `date`
is `YYYY-MM-DD`, the site's today by default, at most 60 days away. `dock`
keeps one dock. Codes are not case sensitive.

As a carrier, `GET /api/sites/DC-HARBOUR/slots?date=2027-01-05&dock=D2`:

```json
{
  "site": {"code": "DC-HARBOUR", "name": "Harbour depot", "time_zone": "Europe/Amsterdam"},
  "date": "2027-01-05",
  "slots": [
    {
      "id": 233, "dock": "D2",
      "starts_at": "2027-01-05T05:00:00Z", "ends_at": "2027-01-05T06:00:00Z",
      "local_start": "2027-01-05T06:00:00+01:00", "local_end": "2027-01-05T07:00:00+01:00",
      "status": "free", "bookable": true
    },
    {
      "id": 234, "dock": "D2",
      "starts_at": "2027-01-05T06:00:00Z", "ends_at": "2027-01-05T07:00:00Z",
      "local_start": "2027-01-05T07:00:00+01:00", "local_end": "2027-01-05T08:00:00+01:00",
      "status": "yours", "bookable": false
    }
  ]
}
```

`bookable` is true when you could book the slot now: you book for a carrier,
the slot is free and it starts after the cut-off. The same slots for a
planner of the site, where a booked slot says who booked it:

```json
{
  "id": 234, "dock": "D2",
  "starts_at": "2027-01-05T06:00:00Z", "ends_at": "2027-01-05T07:00:00Z",
  "local_start": "2027-01-05T07:00:00+01:00", "local_end": "2027-01-05T08:00:00+01:00",
  "status": "booked", "bookable": false,
  "booking": {"id": 136, "carrier": "CARRIER-7", "reference": "PO-22424", "pallets": 19}
}
```

### `POST /api/bookings`

Books a slot for your carrier.

```bash
curl -X POST http://localhost:8085/api/bookings \
  -H "Authorization: Token $KEY" -H "Content-Type: application/json" \
  -d '{"slot": 233, "reference": "po-48113", "pallets": 18}'
```

```json
HTTP 201
{
  "id": 371,
  "status": "confirmed",
  "carrier": "CARRIER-7",
  "reference": "PO-48113",
  "pallets": 18,
  "slot": {
    "id": 233, "site": "DC-HARBOUR", "dock": "D2",
    "starts_at": "2027-01-05T05:00:00Z", "ends_at": "2027-01-05T06:00:00Z",
    "local_start": "2027-01-05T06:00:00+01:00", "local_end": "2027-01-05T07:00:00+01:00"
  },
  "created_at": "2026-12-30T16:11:57.359322Z",
  "cancelled_at": null,
  "is_simulated": false
}
```

| Field | Rule |
| --- | --- |
| `slot` | The id of a slot that is free, at an active dock, and starts more than 120 minutes from now. |
| `reference` | The delivery or order number: 2 to 20 capital letters, digits or dashes. Lower case is made upper case. A carrier can have one reference confirmed in one slot at a time. |
| `pallets` | 1 to 33. |

`is_simulated` is true for made-up demo bookings. The same slot, booked a
moment later by another carrier:

```json
HTTP 409
{"code": "slot_taken", "detail": "This slot is already booked.", "field": "slot"}
```

Two requests for one slot at the same moment, also on two servers, give one
`201` and one `409 slot_taken`. See
[Two bookings at once](../README.md#two-bookings-at-once).

### `GET /api/bookings?status=&site=`

Bookings you can see, by slot start, 50 per page. `status` is `confirmed` or
`cancelled`; `site` keeps one site. As a planner,
`GET /api/bookings?site=DC-LAKE&status=confirmed`:

```json
{
  "count": 56,
  "next": "http://localhost:8085/api/bookings?page=2&site=DC-LAKE&status=confirmed",
  "previous": null,
  "results": [
    {
      "id": 303, "status": "confirmed", "carrier": "CARRIER-7", "reference": "PO-51405", "pallets": 26,
      "slot": {
        "id": 583, "site": "DC-LAKE", "dock": "D1",
        "starts_at": "2026-12-23T06:00:00Z", "ends_at": "2026-12-23T08:00:00Z",
        "local_start": "2026-12-23T08:00:00+02:00", "local_end": "2026-12-23T10:00:00+02:00"
      },
      "created_at": "2026-12-20T18:00:00Z", "cancelled_at": null, "is_simulated": true
    }
  ]
}
```

### `GET /api/bookings/{id}`

One booking, in the same shape as above.

### `POST /api/bookings/{id}/cancel`

Cancels a booking, with no body. The answer is the booking with
`"status": "cancelled"` and its `cancelled_at`, and the slot is free again.
Cancelling it a second time:

```json
HTTP 409
{"code": "already_cancelled", "detail": "This booking is already cancelled."}
```

## Errors

Every error has the same shape. `code` is stable and meant for programs,
`detail` is meant for people, and `field` names the input at fault when there
is one:

```json
HTTP 400
{"code": "invalid_input", "detail": "Use 2 to 20 capital letters, digits or dashes, starting with a letter or digit.", "field": "reference"}
```

| Status | Code | When |
| --- | --- | --- |
| 400 | `invalid_json` | The body is not JSON. |
| 400 | `invalid_input` | A field or query parameter is wrong; `field` says which. |
| 400 | `unknown_slot` | No slot with that id. |
| 401 | `not_authenticated` | No key, or an unknown one. |
| 403 | `carriers_only` | A user who does not book for a carrier tried to book. |
| 404 | `not_found` | It does not exist, or it is not yours to see. |
| 405 | `method_not_allowed` | For example `GET` on a cancel. |
| 409 | `slot_taken` | The slot already has a confirmed booking. |
| 409 | `dock_closed` | The dock no longer takes bookings. |
| 409 | `too_late` | A carrier booking or cancelling within 120 minutes of the start. |
| 409 | `reference_already_booked` | Your carrier already has this reference in another slot. |
| 409 | `already_cancelled` | The booking was cancelled before. |
| 409 | `slot_over` | A planner cancelling after the slot ended. |
| 415 | `unsupported_media_type` | A body sent without `Content-Type: application/json`. |

## Settings

These values are assumptions until a site confirms them (see
[RULES.md](RULES.md)) and can be changed without code:

| Variable | Default | What it sets |
| --- | --- | --- |
| `SLOTBOOK_BOOKING_CUTOFF_MINUTES` | 120 | How long before a slot carriers can still book and cancel. |
| `SLOTBOOK_MAX_PALLETS` | 33 | Most pallets in one booking. |
| `SLOTBOOK_MAX_DAYS_AHEAD` | 60 | How many days away `?date=` and the screens can look. |

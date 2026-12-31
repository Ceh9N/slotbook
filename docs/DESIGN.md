# Screen design

Two kinds of people use SlotBook: carrier planners who book a slot for a truck,
often from a phone, and site planners who check what arrives at their docks. Both
need the same answer fast: what is free, what is mine, what is coming. This file
records the choices behind the screens and how they were checked.

## Principles

- **A timetable, not a calendar.** A day is a list of start times; each row holds
  one ticket per dock. It reads top to bottom on a phone and as a grid on a wide
  screen, with the same HTML.
- **Never colour alone.** Every ticket names its dock and its state in words:
  *Free*, *Yours*, *Booked*, *Closed* or *No slot*. Colour helps scanning.
- **The site's clock, always with its zone.** Every page that shows a time says
  which zone it is in, for example "Times in Europe/Amsterdam (CET, UTC+1)". On
  a day the clocks change, a notice says so and every time shows CET or CEST,
  because 02:30 can happen twice. A slot across the change shows both ends'
  zones: 02:30 CEST–02:00 CET.
- **Carriers see only what is theirs.** Another carrier's slot is just *Booked*:
  no code, no reference. Planners see who booked, what and how much.
- **Refuse before changing anything.** A slot taken by someone else in the
  meantime answers 409 with a link back to the board. A form with mistakes keeps
  the input and names each problem next to its field.
- **Made-up data says so.** A demo booking's page says it was made up for
  the demo, and the API flags it `is_simulated`.
- **No JavaScript.** Every screen is one HTML page; forms post back to the
  server. The content security policy allows only the site's own CSS and images.

## Screens

| Screen | For | What it is for |
| --- | --- | --- |
| Sign in | everyone | The same access key as the API. No passwords exist. |
| Sites | carriers | Each site with its current local time and number of docks. |
| Day board | both | One local day of slots per dock, previous and next day, dock filter. |
| Book | carriers | Slot summary and the delivery reference and pallets. |
| Booking | both | One booking with its times, and cancelling when still allowed. |
| Cancel | both | Asks once before cancelling, says the slot becomes free. |
| Bookings | both | Upcoming, or past and cancelled, 50 per page. |
| Not found, not allowed, form expired, server error | everyone | Say what happened and where to go. |

Empty states say why, not just "nothing": a day without slots says the site is
closed or slots were not made yet; a key without a role says to ask the site to
link it.

## Colours

| Use | Text | Background | Contrast |
| --- | --- | --- | --- |
| Body text | `#182230` | `#f5f4ef` | 14.6:1 |
| Muted text | `#4f5b69` | `#f5f4ef` | 6.3:1 |
| Free ticket, links | `#1d5c96` | `#ffffff` | 7.0:1 |
| Yours ticket, buttons | `#ffffff` | `#1d5c96` | 7.0:1 |
| Booked ticket | `#4f5b69` | `#eceae4` | 5.8:1 |
| Closed ticket | `#56606b` | `#f5f4ef` | 5.8:1 |
| Confirmed | `#1c6335` | `#e3f4e8` | 6.4:1 |
| Cancelled | `#8a1f1f` | `#fbe9e9` | 7.8:1 |
| Clock change notice | `#6b4500` | `#fff3d6` | 7.7:1 |
| Header text | `#d6dbe1` | `#182230` | 11.5:1 |
| Danger button | `#ffffff` | `#a11d1d` | 7.8:1 |

All text meets WCAG AA (4.5:1). Input borders are `#737c86` on white (4.2:1),
above the 3:1 needed for controls. Closed tickets also have a dashed border, so
they differ from free ones without colour.

## Layout

- Each board row is a start time and its tickets. Tickets sit in a grid that
  fills the row on a wide screen and wraps to two per line on a phone; the time
  moves above them below 576 px.
- Touch targets are at least 44 px high: tabs, buttons, tickets, inputs, the
  dock filter and the sign-out button.
- The header shows who is signed in: the carrier code, the planned sites, or
  both.

## Forms

- Labels sit above fields with a hint, such as "1 to 33." for pallets, taken
  from the same setting the API uses.
- After a failed submit the page title starts with "Error:", a summary says what
  to check, and each field with a problem has `aria-invalid` and a linked
  message. The status is 422 for invalid input, 409 for a conflict and 403 for
  a role that may not do it.
- After a change the browser is redirected, so reloading never books twice. The
  next page confirms with a fixed message chosen by a key; user text is never
  echoed into a notice.
- Every form has a CSRF token; sign out is a POST. An expired form explains
  what happened instead of showing Django's error page.

## How it was checked

The screens ran on the local Kubernetes cluster with two replicas and made-up
bookings, and were checked in Chromium with
[axe-core](https://github.com/dequelabs/axe-core) (WCAG 2.2 A and AA rules plus
best practices):

- sign in, sign in with a wrong key, sites, the day board as carrier and as
  planner, booking with and without mistakes, a booking, the bookings lists
  with and without entries, cancelling and the not found page, each at 1280,
  800, 390 and 320 px: no axe findings and no sideways scrolling;
- with the keyboard only: the first Tab reaches "Skip to content", and a free
  slot can be booked by tabbing to it, typing the reference and pallets and
  pressing Enter;
- with the demo data, for the README screenshots: both boards, the sites,
  the clock change nights of March and October 2027 and the phone screens,
  again with no axe findings. On a clock change day a screen reader also
  hears the zone, as in "book 02:00 CET at D1", so the two 02:00 slots differ.

The automated tests check the same screens without a browser: who sees what,
status codes, redirects, escaping, the clock change notice, the security
headers and that no page has inline styles or scripts (`test_web.py`).

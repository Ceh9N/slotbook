"""Server-rendered screens for carriers and planners. The rules are the API's rules:
everything goes through booking.services."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from booking import services
from booking.errors import DomainError
from booking.models import Booking, Site, Slot

from . import fmt
from .context import actor
from .forms import BookForm, SignInForm

# Fixed messages after a change, chosen by key so no user text is echoed.
DONE = {
    'booked': 'Slot booked.',
    'cancelled': 'Booking cancelled.',
}


# Sign in -------------------------------------------------------------------------------


@require_http_methods(['GET', 'POST'])
def signin(request):
    if request.user.is_authenticated:
        return redirect('home')
    form = SignInForm(request.POST or None)
    status = 200
    if request.method == 'POST':
        if form.is_valid():
            user = authenticate(request, access_key=form.cleaned_data['access_key'])
            if user is not None:
                login(request, user)
                wanted = request.GET.get('next', '')
                if url_has_allowed_host_and_scheme(wanted, {request.get_host()}, request.is_secure()):
                    return redirect(wanted)
                return redirect('home')
            form.add_error('access_key', 'That key is not valid. Ask your site contact for a new one.')
        status = 422
    return render(request, 'web/signin.html', {'form': form}, status=status)


@require_POST
def signout(request):
    logout(request)
    return redirect('signin')


@require_safe
@login_required
def home(request):
    who = actor(request)
    sites = services.visible_sites(who)
    if who.carrier is None and sites.count() == 1:
        return redirect('board', code=sites.get().code)
    return redirect('sites')


# Sites and the day board ---------------------------------------------------------------


@require_safe
@login_required
def sites(request):
    now = timezone.now()
    cards = [
        {'site': site, 'now': fmt.clock(now, site), 'zone': fmt.zone(now, site), 'docks': site.active_docks}
        for site in services.visible_sites(actor(request))
        .annotate(active_docks=Count('docks', filter=Q(docks__is_active=True)))
    ]
    return render(request, 'web/sites.html', {'cards': cards, 'nav': 'slots'})


@dataclass
class Cell:
    dock: str
    slot: Slot | None = None
    state: str = 'none'  # free, yours, booked, closed or none
    label: str = ''
    booking: Booking | None = None


@dataclass
class Row:
    start: str
    end: str
    zone: str
    end_zone: str  # differs from zone when the clocks change during the slot
    cells: list[Cell] = field(default_factory=list)


def cell_for(slot: Slot, who: services.Actor, site: Site, now) -> Cell:
    cell = Cell(dock=slot.dock.code, slot=slot)
    booking = slot.confirmed[0] if slot.confirmed else None
    mine = booking is not None and who.carrier is not None and booking.carrier_id == who.carrier.pk
    if booking and (mine or who.plans(site.pk)):
        cell.booking = booking
    if mine:
        cell.state, cell.label = 'yours', 'Yours'
    elif booking:
        cell.state, cell.label = 'booked', 'Booked'
    elif who.carrier is not None and services.bookable(slot, now):
        cell.state, cell.label = 'free', 'Free'
    elif now >= slot.starts_at - services.cutoff():
        cell.state, cell.label = 'closed', 'Closed'
    else:
        cell.state, cell.label = 'open', 'Free'
    return cell


@require_safe
@login_required
def board(request, code, day=None):
    who = actor(request)
    site = get_object_or_404(services.visible_sites(who), code=code.upper())
    today = site.today()
    if day is None:
        return redirect('board-day', code=site.code, day=today.isoformat())
    try:
        day = date.fromisoformat(day)
    except ValueError:
        raise Http404 from None
    ahead = settings.SLOTBOOK['MAX_DAYS_AHEAD']
    if abs((day - today).days) > ahead:
        raise Http404

    docks = list(site.docks.filter(is_active=True).order_by('code').values_list('code', flat=True))
    slots = list(services.day_slots(site, day))
    if dock := request.GET.get('dock'):
        dock = dock.upper()
        slots = [s for s in slots if s.dock.code == dock]
        docks = [d for d in docks if d == dock]

    now = timezone.now()
    start, end = site.day_bounds(day)
    zones = (fmt.zone(start, site), fmt.zone(end - timedelta(microseconds=1), site))
    rows: dict = {}
    for slot in slots:
        row = rows.setdefault(slot.starts_at, Row(start=fmt.clock(slot.starts_at, site),
                                                  end=fmt.clock(slot.ends_at, site),
                                                  zone=fmt.zone(slot.starts_at, site),
                                                  end_zone=fmt.zone(slot.ends_at, site),
                                                  cells=[Cell(dock=d) for d in docks]))
        row.cells[docks.index(slot.dock.code)] = cell_for(slot, who, site, now)

    counts = {'free': 0, 'yours': 0, 'booked': 0}
    for row in rows.values():
        for cell in row.cells:
            if cell.state in counts:
                counts[cell.state] += 1

    return render(request, 'web/board.html', {
        'nav': 'slots',
        'site': site,
        'day': day,
        'day_label': fmt.day(day),
        'is_today': day == today,
        'today': today,
        'previous': day - timedelta(days=1) if (today - day).days < ahead else None,
        'next': day + timedelta(days=1) if (day - today).days < ahead else None,
        'zone': fmt.zone(start, site),
        'offset': fmt.offset(start, site),
        'clock_change': zones if zones[0] != zones[1] else None,
        'docks': docks,
        'dock': dock or '',
        'rows': list(rows.values()),
        'counts': counts,
        'cutoff': services.minutes(services.cutoff()),
    })


# Booking -------------------------------------------------------------------------------


@require_http_methods(['GET', 'POST'])
@login_required
def book(request, pk):
    who = actor(request)
    slot = get_object_or_404(Slot.objects.select_related('dock__site'), pk=pk)
    if who.carrier is None:
        return render(request, 'web/problem.html', {
            'title': 'Only carriers book slots',
            'text': 'You plan this site, so you can see and cancel bookings but not make them.',
            'back': reverse('board-day', args=[slot.dock.site.code, slot.dock.site.local(slot.starts_at).date()]),
        }, status=403)

    form = BookForm(request.POST or None)
    status, problem = 200, None
    if request.method == 'POST':
        if form.is_valid():
            try:
                booking = services.book(who, slot.pk, form.cleaned_data['reference'], form.cleaned_data['pallets'])
            except DomainError as error:
                status = error.status
                if error.field == 'reference':
                    form.add_error('reference', error.detail)
                else:
                    problem = error
            else:
                return redirect(f"{reverse('booking', args=[booking.pk])}?done=booked")
        else:
            status = 422
    return render(request, 'web/book.html', {
        'nav': 'slots', 'slot': slot, 'site': slot.dock.site, 'when': fmt.when(slot),
        'form': form, 'problem': problem, 'cutoff': services.minutes(services.cutoff()),
        'back_day': slot.dock.site.local(slot.starts_at).date().isoformat(),
    }, status=status)


@require_safe
@login_required
def bookings(request):
    who = actor(request)
    now = timezone.now()
    show = request.GET.get('show', 'upcoming')
    all_visible = services.visible_bookings(who)
    if show == 'past':
        chosen = all_visible.exclude(status=Booking.Status.CONFIRMED, slot__ends_at__gt=now).order_by('-slot__starts_at', '-id')
    else:
        show = 'upcoming'
        chosen = all_visible.filter(status=Booking.Status.CONFIRMED, slot__ends_at__gt=now)
    page = Paginator(chosen, 50).get_page(request.GET.get('page'))
    rows = [{'booking': b, 'when': fmt.when(b.slot)} for b in page]
    return render(request, 'web/bookings.html', {'nav': 'bookings', 'show': show, 'page': page, 'rows': rows})


def visible_booking(request, pk) -> Booking:
    return get_object_or_404(services.visible_bookings(actor(request)), pk=pk)


def booking_context(request, booking: Booking, **extra):
    who = actor(request)
    site = booking.slot.dock.site
    problem = services.cancel_problem(who, booking, timezone.now())
    return {
        'nav': 'bookings',
        'booking': booking,
        'site': site,
        'when': fmt.when(booking.slot),
        'created': fmt.stamp(booking.created_at, site),
        'cancelled': fmt.stamp(booking.cancelled_at, site),
        'can_cancel': problem is None,
        'why_not': problem.detail if problem and booking.status == Booking.Status.CONFIRMED else '',
        'notice': DONE.get(request.GET.get('done', '')),
        'board_day': site.local(booking.slot.starts_at).date().isoformat(),
        **extra,
    }


@require_safe
@login_required
def booking(request, pk):
    found = visible_booking(request, pk)
    return render(request, 'web/booking.html', booking_context(request, found))


@require_http_methods(['GET', 'POST'])
@login_required
def cancel(request, pk):
    found = visible_booking(request, pk)
    if request.method == 'POST':
        try:
            services.cancel(actor(request), found)
        except DomainError as error:
            found.refresh_from_db()
            return render(request, 'web/booking.html', booking_context(request, found, problem=error.detail),
                          status=error.status)
        return redirect(f"{reverse('booking', args=[found.pk])}?done=cancelled")
    context = booking_context(request, found)
    if not context['can_cancel']:
        return redirect('booking', pk=found.pk)
    return render(request, 'web/cancel.html', context)


# Errors --------------------------------------------------------------------------------


def csrf_failure(request, reason=''):
    return render(request, 'web/problem.html', {
        'title': 'The form expired',
        'text': 'The page was open too long or you signed out in another tab. Go back, reload the page and try again.',
        'back': reverse('home'),
    }, status=403)

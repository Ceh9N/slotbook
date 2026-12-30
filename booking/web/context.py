from booking.services import Actor


def actor(request) -> Actor | None:
    """The signed-in user's roles, looked up once per request."""
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return None
    if not hasattr(request, '_actor'):
        request._actor = Actor.of(user)
    return request._actor


def who(request):
    found = actor(request)
    planned = []
    if found and found.site_ids:
        from booking.models import Site
        planned = list(Site.objects.filter(pk__in=found.site_ids).order_by('code').values_list('code', flat=True))
    return {'who': found, 'who_plans': planned}

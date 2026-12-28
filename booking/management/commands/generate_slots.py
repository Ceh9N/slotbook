from datetime import date

from django.core.management.base import BaseCommand, CommandError

from booking.models import Site
from booking.services import MAX_DAYS, generate_slots


class Command(BaseCommand):
    help = "Creates slots for a site's active docks from its opening hours."

    def add_arguments(self, parser):
        parser.add_argument('site', help='Site code, for example DC-AMS')
        parser.add_argument('--from', dest='first_day', type=date.fromisoformat,
                            help="First local day, YYYY-MM-DD. Default: the site's today.")
        parser.add_argument('--days', type=int, default=14, help=f'1 to {MAX_DAYS}, default 14.')

    def handle(self, *args, site, first_day, days, **options):
        try:
            found = Site.objects.get(code=site)
        except Site.DoesNotExist:
            raise CommandError(f'No site with code {site}.') from None
        first_day = first_day or found.today()
        try:
            result = generate_slots(found, first_day, days)
        except ValueError as error:
            raise CommandError(str(error)) from None
        self.stdout.write(
            f'{found.code}: created {result.created} slots for {days} days from {first_day}, '
            f'{result.existing} were there already.'
        )

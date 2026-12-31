from django.core.management.base import BaseCommand, CommandError

from booking.demo import DAYS_BEFORE, DAYS_FROM_TODAY, DemoDisabled, load_demo


class Command(BaseCommand):
    help = ('Loads made-up sites, carriers and bookings, and prints the access keys of the demo users. '
            'Safe to run again. Needs SLOTBOOK_DEMO=1.')

    def handle(self, *args, **options):
        try:
            loaded = load_demo()
        except DemoDisabled as error:
            raise CommandError(str(error)) from None
        self.stdout.write(
            f'Demo: {loaded.sites_created} sites, {loaded.slots_created} slots and '
            f'{loaded.bookings_created} bookings added, for {DAYS_BEFORE} days back and '
            f'{DAYS_FROM_TODAY} days from today.'
        )
        self.stdout.write('Access keys for the screens and the API (made-up users):')
        width = max(len(key.username) for key in loaded.keys)
        for key in loaded.keys:
            self.stdout.write(f'  {key.username:<{width}}  {key.key}  {key.role}')

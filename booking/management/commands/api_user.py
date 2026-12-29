from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from rest_framework.authtoken.models import Token

from booking.models import Carrier, CarrierMember, Site, SitePlanner, code_validator


class Command(BaseCommand):
    help = 'Creates an API user for a carrier or for sites to plan, and prints its token.'

    def add_arguments(self, parser):
        parser.add_argument('username', help='A pseudonymous name, such as carrier7-api. Not a real name.')
        parser.add_argument('--carrier', help='Carrier code to book for. Created if new.')
        parser.add_argument('--site', action='append', default=[], help='Site code to plan. Can be repeated.')

    @transaction.atomic
    def handle(self, *args, username, carrier, site, **options):
        if not carrier and not site:
            raise CommandError('Give --carrier, --site or both.')
        user, created = get_user_model().objects.get_or_create(username=username)
        if created:
            user.set_unusable_password()
            user.save()
        if carrier:
            code = carrier.upper()
            try:
                code_validator(code)
            except ValidationError as error:
                raise CommandError(error.messages[0]) from None
            found, _ = Carrier.objects.get_or_create(code=code, defaults={'name': code})
            CarrierMember.objects.update_or_create(user=user, defaults={'carrier': found})
        for code in site:
            try:
                SitePlanner.objects.get_or_create(user=user, site=Site.objects.get(code=code.upper()))
            except Site.DoesNotExist:
                raise CommandError(f'No site with code {code.upper()}.') from None
        token, _ = Token.objects.get_or_create(user=user)
        self.stdout.write(token.key)

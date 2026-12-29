import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    """Carriers become their own table. Bookings so far were never made through an API, so
    the carrier code column is replaced instead of converted."""

    dependencies = [
        ('booking', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Carrier',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('code', models.CharField(max_length=20, unique=True, validators=[django.core.validators.RegexValidator('^[A-Z0-9][A-Z0-9-]{1,19}$', 'Use 2 to 20 capital letters, digits or dashes, starting with a letter or digit.')])),
                ('name', models.CharField(max_length=80)),
            ],
            options={'ordering': ['code']},
        ),
        migrations.CreateModel(
            name='CarrierMember',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('carrier', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='members', to='booking.carrier')),
                ('user', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='carrier_member', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='SitePlanner',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('site', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='planners', to='booking.site')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='planned_sites', to=settings.AUTH_USER_MODEL)),
            ],
            options={'constraints': [models.UniqueConstraint(fields=('user', 'site'), name='planner_once_per_site')]},
        ),
        migrations.RemoveField(model_name='booking', name='carrier'),
        migrations.AddField(
            model_name='booking',
            name='carrier',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='bookings', to='booking.carrier'),
        ),
        migrations.AddConstraint(
            model_name='booking',
            constraint=models.UniqueConstraint(condition=models.Q(('status', 'confirmed')), fields=('carrier', 'reference'), name='booking_reference_confirmed_once'),
        ),
    ]

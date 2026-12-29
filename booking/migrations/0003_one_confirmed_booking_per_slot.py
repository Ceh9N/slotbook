from django.db import migrations, models


class Migration(migrations.Migration):
    """A slot takes one confirmed booking. Fails if a slot already has two, which then have
    to be sorted out by hand: the database cannot know which one the site honours."""

    dependencies = [
        ('booking', '0002_carriers_and_planners'),
    ]

    operations = [
        migrations.AddConstraint(
            model_name='booking',
            constraint=models.UniqueConstraint(condition=models.Q(('status', 'confirmed')), fields=('slot',),
                                               name='booking_one_confirmed_per_slot'),
        ),
    ]

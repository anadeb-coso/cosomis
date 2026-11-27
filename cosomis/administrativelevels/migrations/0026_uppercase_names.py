from django.db import migrations
from django.db.models.functions import Upper


def uppercase_names(apps, schema_editor):
    """Existing names in uppercase, as they are now saved (UpperNameMixin). PostgreSQL's UPPER keeps the
    accents, like Python's str.upper()."""
    for model in ('AdministrativeLevel', 'CVD'):
        Model = apps.get_model('administrativelevels', model)
        Model.objects.exclude(name=Upper('name')).update(name=Upper('name'))


class Migration(migrations.Migration):

    dependencies = [
        ('administrativelevels', '0025_alter_administrativelevel_latitude_and_more'),
    ]

    operations = [
        migrations.RunPython(uppercase_names, migrations.RunPython.noop),
    ]

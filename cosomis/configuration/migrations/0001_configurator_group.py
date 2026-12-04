"""Configurator group: gives access to "Management and settings" (configuration app), as superusers.

The auth tables belong to CDD (unified database): their migrations are not in the COSOMIS graph
(settings.MIGRATION_MODULES), so the real Group model is used here, without a dependency on auth."""
from django.db import migrations


def create_group(apps, schema_editor):
    from django.contrib.auth.models import Group
    Group.objects.using(schema_editor.connection.alias).get_or_create(name='Configurator')


class Migration(migrations.Migration):
    dependencies = []
    operations = [migrations.RunPython(create_group, migrations.RunPython.noop)]

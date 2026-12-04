from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from configuration.access import CONFIGURATOR_GROUP
from configuration.registry import REGISTRY
from subprojects.models import SubprojectSector, SubprojectType, WorksType


class ConfigurationAccessTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('plain', password='x')
        self.group, _ = Group.objects.get_or_create(name=CONFIGURATOR_GROUP)

    def test_anonymous_is_sent_to_login(self):
        self.assertEqual(self.client.get(reverse('configuration:home')).status_code, 302)

    def test_user_without_the_group_is_refused(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('configuration:home')).status_code, 403)
        self.assertEqual(self.client.get(reverse('configuration:list', args=['works-types'])).status_code, 403)

    def test_configurator_and_superuser_are_allowed(self):
        self.user.groups.add(self.group)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('configuration:home')).status_code, 200)
        superuser = User.objects.create_superuser('root', password='x')
        self.client.force_login(superuser)
        self.assertEqual(self.client.get(reverse('configuration:home')).status_code, 200)


class ConfigurationScreensTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser('root', password='x'))

    def test_every_list_answers(self):
        from configuration import modules  # noqa: F401
        for slug in REGISTRY:
            for params in ({}, {'export': 'xlsx'}, {'export': 'pdf'}):
                response = self.client.get(reverse('configuration:list', args=[slug]), params)
                self.assertEqual(response.status_code, 200, (slug, params))

    def test_create_keeps_the_history(self):
        self.client.post(reverse('configuration:create', args=['works-types']), {'name': 'Réhabilitation test'})
        works_type = WorksType.objects.get(name='Réhabilitation test')
        self.assertTrue(works_type.users_involved)
        response = self.client.get(reverse('configuration:history', args=['works-types', works_type.pk]))
        self.assertEqual(response.status_code, 200)

    def test_an_unused_reference_value_can_be_renamed(self):
        # SubprojectType.sector points to the sector by its id: renaming is harmless.
        sector = SubprojectSector.objects.create(name='Secteur test')
        SubprojectType.objects.create(name='Type test', sector=sector)
        self.client.post(reverse('configuration:update', args=['sectors', sector.pk]), {'name': 'Autre nom'})
        sector.refresh_from_db()
        self.assertEqual(sector.name, 'Autre nom')

    def test_a_reference_value_used_by_its_text_is_locked(self):
        # Subproject.subproject_sector keeps the sector name: the name field is disabled, so a posted name is ignored.
        from configuration import modules  # noqa: F401
        sector = SubprojectSector.objects.create(name='Secteur test')
        module = REGISTRY['sectors']
        module.used_keys = lambda instance: {'name': 3}
        try:
            form = module.form_class()({'name': 'Autre nom'}, instance=sector)
            module.prepare_form(form, sector)
            self.assertTrue(form.fields['name'].disabled)
            self.assertTrue(form.is_valid())
            self.assertEqual(form.cleaned_data['name'], 'Secteur test')
        finally:
            del module.used_keys

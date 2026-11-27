"""Admin des vagues : ajout de plusieurs niveaux administratifs en une fois pour un Projet et une Vague."""
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from administrativelevels.models import AdministrativeLevel as A
from process_manager.models import AdministrativeLevelWave, Wave
from subprojects.models import Project


class AdministrativeLevelWaveAdminTests(TestCase):
    databases = {'default', 'cdd'}  # 'cdd' = même base (lue par le context processor des menus)

    def setUp(self):
        # Le context processor lit les projets de l'utilisateur en SQL brut dans les tables de CDD.
        for target in ('cosomis.services.get_user_projects', 'cosomis.project_scope.get_user_projects'):
            patcher = mock.patch(target, return_value=[])
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client.force_login(User.objects.create_superuser('zz_admin', 'zz@example.com', 'pwd'))
        self.project = Project.objects.create(name='ZZ PROJECT', description='-')
        self.wave = Wave.objects.create(number=901, description='ZZ vague')
        commune = A.objects.create(name='ZZ COMMUNE', type=A.COMMUNE)
        self.cantons = [A.objects.create(name=f'ZZ CANTON {i}', type=A.CANTON, parent=commune) for i in range(3)]
        self.add_url = reverse('admin:process_manager_administrativelevelwave_add')

    def post(self, levels, **extra):
        data = {'project': self.project.id, 'wave': self.wave.id, 'administrative_levels': [l.id for l in levels],
                'begin': '2026-01-05', 'end': '2026-03-31', 'description': 'ZZ'}
        data.update(extra)
        return self.client.post(self.add_url, data, follow=True)

    def lines(self):
        return AdministrativeLevelWave.objects.filter(project=self.project, wave=self.wave)

    def test_add_form_offers_several_levels(self):
        page = self.client.get(self.add_url)
        self.assertContains(page, 'name="administrative_levels"')
        self.assertContains(page, 'multiple')

    def test_one_line_per_selected_level(self):
        response = self.post(self.cantons)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(self.lines().values_list('administrative_level_id', flat=True)), {c.id for c in self.cantons})
        for line in self.lines():
            self.assertEqual((str(line.begin), str(line.end), line.description), ('2026-01-05', '2026-03-31', 'ZZ'))

    def test_levels_already_in_the_wave_are_skipped(self):
        AdministrativeLevelWave.objects.create(project=self.project, wave=self.wave, administrative_level=self.cantons[0])
        response = self.post(self.cantons)
        self.assertEqual(self.lines().count(), 3)
        self.assertContains(response, 'ZZ CANTON 0')  # signalé comme ignoré

    def test_all_levels_already_in_the_wave_is_refused(self):
        AdministrativeLevelWave.objects.create(project=self.project, wave=self.wave, administrative_level=self.cantons[0])
        response = self.post(self.cantons[:1])
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['adminform'].form.errors)
        self.assertEqual(self.lines().count(), 1)

    def test_same_level_in_another_wave_is_allowed(self):
        other = Wave.objects.create(number=902, description='ZZ autre')
        AdministrativeLevelWave.objects.create(project=self.project, wave=other, administrative_level=self.cantons[0])
        self.post(self.cantons[:1])
        self.assertEqual(self.lines().count(), 1)

    def test_change_form_keeps_one_level(self):
        line = AdministrativeLevelWave.objects.create(project=self.project, wave=self.wave, administrative_level=self.cantons[0])
        page = self.client.get(reverse('admin:process_manager_administrativelevelwave_change', args=[line.id]))
        self.assertContains(page, 'name="administrative_level"')
        self.assertNotContains(page, 'name="administrative_levels"')

    def test_change_list_with_filters_and_search(self):
        AdministrativeLevelWave.objects.create(project=self.project, wave=self.wave, administrative_level=self.cantons[0])
        url = reverse('admin:process_manager_administrativelevelwave_changelist')
        page = self.client.get(url, {'q': 'ZZ CANTON', 'administrative_level__type': 'Canton', 'wave__id__exact': self.wave.id})
        self.assertContains(page, 'ZZ CANTON 0')

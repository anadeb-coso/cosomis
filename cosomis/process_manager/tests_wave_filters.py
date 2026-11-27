"""Filtre « Vagues » (process_manager.wave_filters) : règles, filtres généraux et pages qui l'affichent."""
import json
from unittest import mock

from django.contrib.auth.models import User
from django.test import RequestFactory, TestCase
from django.urls import reverse

from administrativelevels.models import CVD, AdministrativeLevel as A, GeographicalUnit as GU
from process_manager.models import AdministrativeLevelWave, Wave
from process_manager.wave_filters import (WaveScope, filter_administrative_levels, filter_cvds,
                                          filter_geographical_units, filter_subprojects, filter_villages)
from subprojects.models import Project, Subproject, SubprojectTypeDesignation


class WaveFixtures(TestCase):
    databases = {'default', 'cdd'}  # 'cdd' = même base (projets de l'utilisateur, lus par les menus)

    def setUp(self):
        SubprojectTypeDesignation.objects.get_or_create(name='Subproject')
        self.project = Project.objects.create(name='ZZ PROJECT', description='-')
        self.other_project = Project.objects.create(name='ZZ OTHER', description='-')
        self.region = A.objects.create(name='ZZ REGION', type=A.REGION)
        prefecture = A.objects.create(name='ZZ PREFECTURE', type=A.PREFECTURE, parent=self.region)
        self.commune = A.objects.create(name='ZZ COMMUNE', type=A.COMMUNE, parent=prefecture)
        self.canton = A.objects.create(name='ZZ CANTON VAGUE', type=A.CANTON, parent=self.commune)
        self.other_canton = A.objects.create(name='ZZ CANTON HORS', type=A.CANTON, parent=self.commune)
        self.village = A.objects.create(name='ZZ VILLAGE VAGUE', type=A.VILLAGE, parent=self.canton)
        self.village_without_cvd = A.objects.create(name='ZZ VILLAGE SANS CVD', type=A.VILLAGE, parent=self.canton)
        self.other_village = A.objects.create(name='ZZ VILLAGE HORS', type=A.VILLAGE, parent=self.other_canton)
        self.other_village_without_cvd = A.objects.create(name='ZZ VILLAGE HORS SANS CVD', type=A.VILLAGE,
                                                          parent=self.other_canton)
        levels = [self.region, prefecture, self.commune, self.canton, self.other_canton, self.village,
                  self.village_without_cvd, self.other_village, self.other_village_without_cvd]
        for project in (self.project, self.other_project):
            project.administrative_levels.add(*levels)

        self.unit = GU.objects.create(canton=self.canton, attributed_number_in_canton=1, unique_code='ZZ-UG-1')
        self.other_unit = GU.objects.create(canton=self.other_canton, attributed_number_in_canton=1, unique_code='ZZ-UG-2')
        self.cvd = CVD.objects.create(name='ZZ CVD VAGUE', geographical_unit=self.unit, unique_code='ZZ-CVD-1',
                                      headquarters_village=self.village)
        self.other_cvd = CVD.objects.create(name='ZZ CVD HORS', geographical_unit=self.other_unit, unique_code='ZZ-CVD-2',
                                            headquarters_village=self.other_village)
        A.objects.filter(pk=self.village.pk).update(cvd=self.cvd, geographical_unit=self.unit)
        A.objects.filter(pk=self.other_village.pk).update(cvd=self.other_cvd, geographical_unit=self.other_unit)

        self.wave = Wave.objects.create(number=901, description='ZZ vague 1')
        self.other_wave = Wave.objects.create(number=902, description='ZZ vague 2')
        AdministrativeLevelWave.objects.create(project=self.project, wave=self.wave, administrative_level=self.canton)
        # La même vague couvre l'autre canton, mais pour un autre projet seulement.
        AdministrativeLevelWave.objects.create(project=self.other_project, wave=self.wave,
                                               administrative_level=self.other_canton)

        self.school = self.subproject('ZZ ECOLE', location_subproject_realized=self.village)
        self.track = self.subproject('ZZ PISTE', canton=self.canton)
        self.far_school = self.subproject('ZZ ECOLE HORS', location_subproject_realized=self.other_village)

    def subproject(self, title, **fields):
        sp = Subproject.objects.create(full_title_of_approved_subproject=title, latitude=6.1, longitude=1.2, **fields)
        sp.projects.add(self.project, self.other_project)
        return sp

    def scope(self, waves=None, projects=None):
        return WaveScope([w.id for w in waves or [self.wave]], [p.id for p in projects or [self.project]])


class WaveScopeTests(WaveFixtures):
    def test_levels_of_the_wave_with_those_below_and_above(self):
        names = set(filter_administrative_levels(A.objects.filter(name__startswith='ZZ'), self.scope())
                    .values_list('name', flat=True))
        self.assertEqual(names, {'ZZ REGION', 'ZZ PREFECTURE', 'ZZ COMMUNE', 'ZZ CANTON VAGUE', 'ZZ VILLAGE VAGUE',
                                 'ZZ VILLAGE SANS CVD'})

    def test_only_the_levels_of_the_projects_shown(self):
        both = self.scope(projects=[self.project, self.other_project])
        self.assertIn(self.other_village, filter_administrative_levels(A.objects.all(), both))
        self.assertNotIn(self.other_village, filter_administrative_levels(A.objects.all(), self.scope()))

    def test_wave_without_level_gives_nothing(self):
        self.assertFalse(filter_administrative_levels(A.objects.filter(name__startswith='ZZ'),
                                                      self.scope(waves=[self.other_wave])).exists())

    def test_no_wave_chosen_keeps_everything(self):
        queryset = A.objects.filter(name__startswith='ZZ')
        self.assertIs(filter_administrative_levels(queryset, None), queryset)

    def test_cvds_units_villages_and_subprojects(self):
        scope = self.scope()
        self.assertEqual(list(filter_cvds(CVD.objects.filter(name__startswith='ZZ'), scope)), [self.cvd])
        self.assertEqual(list(filter_geographical_units(GU.objects.filter(unique_code__startswith='ZZ'), scope)),
                         [self.unit])
        self.assertEqual(set(filter_villages(A.objects.filter(type=A.VILLAGE, name__startswith='ZZ'), scope)),
                         {self.village, self.village_without_cvd})
        self.assertEqual(set(filter_subprojects(Subproject.objects.filter(full_title_of_approved_subproject__startswith='ZZ'),
                                                scope)), {self.school, self.track})  # la piste par son canton

    def test_general_filters_read_the_waves_of_the_request(self):
        user = User.objects.create_user('zz_user', 'zz@example.com', 'pwd')
        for params, expected in (({}, 3), ({'wave[]': [str(self.wave.id)]}, 2), ({'wave': [str(self.wave.id)]}, 2),
                                 ({'wave[]': [str(self.wave.id)],
                                   'all_projects[]': [str(self.project.id), str(self.other_project.id)]}, 3)):
            request = RequestFactory().get('/', params)
            request.user, request.session = user, {'project_id': self.project.id}
            subprojects = Subproject.objects.get_objects_by_general_filtre(request, None).filter(
                full_title_of_approved_subproject__startswith='ZZ')
            self.assertEqual(subprojects.distinct().count(), expected, params)
        request = RequestFactory().get('/', {'wave[]': [str(self.wave.id)]})
        request.user, request.session = user, {'project_id': self.project.id}
        villages = A.objects.get_objects_by_general_filtre(request, None).filter(type=A.VILLAGE, name__startswith='ZZ')
        self.assertEqual(set(villages), {self.village, self.village_without_cvd})


class WavePagesTests(WaveFixtures):
    def setUp(self):
        super().setUp()
        projects = [(self.project.id, self.project.name), (self.other_project.id, self.other_project.name)]
        for target in ('cosomis.services.get_user_projects', 'cosomis.project_scope.get_user_projects',
                       'administrativelevels.views_villages_without_cvd.get_user_projects'):
            patcher = mock.patch(target, return_value=projects)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client.force_login(User.objects.create_superuser('zz_admin', 'zz@example.com', 'pwd'))
        session = self.client.session
        session['project_id'] = self.project.id
        session['tree_structure_projects_ids'] = [self.project.id, self.other_project.id]
        session['tree_structure_projects_names'] = [self.project.name, self.other_project.name]
        session.save()

    def rows(self, url_name, **params):
        """Lignes du tableau (requête DataTables de la page) dont le texte contient « ZZ »."""
        params = dict(params, format='datatables', draw=1, start=0, length=1000)
        response = self.client.get(reverse(url_name), params, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        return [' '.join(map(str, row)) for row in json.loads(response.content)['data'] if 'ZZ' in ' '.join(map(str, row))]

    def assertWaveFilter(self, url_name, inside, outside, **params):
        rows = ' | '.join(self.rows(url_name, wave=self.wave.id, **params))
        for name in inside:
            self.assertIn(name, rows, url_name)
        for name in outside:
            self.assertNotIn(name, rows, url_name)
        everything = ' | '.join(self.rows(url_name, **params))
        for name in outside:
            self.assertIn(name, everything, url_name)

    def test_administrative_levels(self):
        self.assertWaveFilter('administrativelevels:list', ['ZZ VILLAGE VAGUE'], ['ZZ VILLAGE HORS'], type='Village')
        self.assertWaveFilter('administrativelevels:list', ['ZZ COMMUNE'], [], type='Commune')

    def test_cvds_and_geographical_units(self):
        self.assertWaveFilter('administrativelevels:cvds_list', ['ZZ CVD VAGUE'], ['ZZ CVD HORS'])
        self.assertWaveFilter('administrativelevels:geographical_units_list', ['ZZ CANTON VAGUE'], ['ZZ CANTON HORS'])

    def test_villages_without_cvd(self):
        self.assertWaveFilter('administrativelevels:villages_without_cvd', ['ZZ VILLAGE SANS CVD'],
                              ['ZZ VILLAGE HORS SANS CVD'], project=self.project.id)

    def test_subprojects_and_infrastructures(self):
        self.assertWaveFilter('subprojects:list', ['ZZ ECOLE', 'ZZ PISTE'], ['ZZ ECOLE HORS'])
        self.assertWaveFilter('subprojects:infrastructures_list', ['ZZ ECOLE', 'ZZ PISTE'], ['ZZ ECOLE HORS'])

    def test_all_projects_widens_the_wave(self):
        rows = ' | '.join(self.rows('subprojects:list', wave=self.wave.id, include_all_projects=1))
        self.assertIn('ZZ ECOLE HORS', rows)  # le canton hors est dans la vague pour l'autre projet

    def test_subprojects_list_all_projects(self):
        only_other = self.subproject('ZZ AUTRE PROJET SEULEMENT', location_subproject_realized=self.other_village)
        only_other.projects.remove(self.project)
        self.assertNotIn('ZZ AUTRE PROJET SEULEMENT', ' | '.join(self.rows('subprojects:list')))
        self.assertIn('ZZ AUTRE PROJET SEULEMENT', ' | '.join(self.rows('subprojects:list', include_all_projects=1)))

    def test_pages_show_the_waves_list(self):
        for url_name in ('administrativelevels:list', 'administrativelevels:cvds_list',
                         'administrativelevels:geographical_units_list', 'administrativelevels:villages_without_cvd',
                         'subprojects:list', 'subprojects:infrastructures_list',
                         'subprojects:display_grouped:display_grouped_dashboard', 'subprojects:map',
                         'dashboard:dashboard_summary', 'dashboard:dashboard_administrativelevels',
                         'dashboard:dashboard_subprojects'):
            page = self.client.get(reverse(url_name), {'wave': self.wave.id})
            self.assertContains(page, 'id="id_wave"', msg_prefix=url_name)
            self.assertContains(page, f'<option value="{self.wave.id}" selected>', msg_prefix=url_name)

    def test_all_projects_choice_on_the_subprojects_list_and_map(self):
        for url_name in ('subprojects:list', 'subprojects:map'):
            self.assertContains(self.client.get(reverse(url_name)), 'id="id_include_all_projects"', msg_prefix=url_name)
        page = self.client.get(reverse('subprojects:list'), {'include_all_projects': 1, 'wave': self.wave.id})
        self.assertContains(page, 'checked')
        self.assertContains(page, 'ZZ vague 1')  # badge des filtres actifs

    def test_map_and_dashboard_requests(self):
        map_view = reverse('subprojects:map_view')
        everything = self.client.get(map_view).content.decode()
        filtered = self.client.get(map_view, {'wave[]': [self.wave.id]}).content.decode()
        self.assertIn('ZZ ECOLE HORS', everything)
        self.assertNotIn('ZZ ECOLE HORS', filtered)
        self.assertIn('ZZ ECOLE', filtered)
        response = self.client.get(reverse('dashboard:dashboard_summary_subprojects'), {'wave[]': [self.wave.id]},
                                   HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)

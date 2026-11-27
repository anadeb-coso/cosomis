"""Situation des photos et coordonnées des ouvrages (subprojects.export.images_status) : filtres projet / composante,
rapport de la page Rapports et export /subprojects/export/excel-insufficient/."""
from datetime import date
from io import BytesIO
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from administrativelevels.models import AdministrativeLevel as A
from authentication.models import Facilitator
from reports.financial_reports import ReportParameters, ReportType, compute, report_filters
from subprojects.export.images_status import images_status
from subprojects.models import Component, Project, Subproject, SubprojectFile, SubprojectTypeDesignation

COMPLETED, IN_PROGRESS = 'Achevé', 'En cours'


class PhotosStatusFixtures(TestCase):
    databases = {'default', 'cdd'}  # 'cdd' = même base (facilitateurs de CDD)

    def setUp(self):
        SubprojectTypeDesignation.objects.get_or_create(name='Subproject')
        region = A.objects.create(name='ZZ REGION', type=A.REGION)
        prefecture = A.objects.create(name='ZZ PREFECTURE', type=A.PREFECTURE, parent=region)
        commune = A.objects.create(name='ZZ COMMUNE', type=A.COMMUNE, parent=prefecture)
        self.canton = A.objects.create(name='ZZ CANTON', type=A.CANTON, parent=commune)
        self.village = A.objects.create(name='ZZ VILLAGE', type=A.VILLAGE, parent=self.canton)
        self.project = Project.objects.create(name='ZZ PROJECT', description='-')
        self.other_project = Project.objects.create(name='ZZ OTHER', description='-')
        self.component = Component.objects.create(name='ZZ COMPOSANTE 1', project=self.project)
        self.subcomponent = Component.objects.create(name='ZZ COMPOSANTE 1.1', parent=self.component, project=self.project)
        self.other_component = Component.objects.create(name='ZZ COMPOSANTE 2', project=self.project)

    def structure(self, title, status, photos=0, photo_name=COMPLETED, coordinates=True, project=None, component=None,
                  **fields):
        sp = Subproject.objects.create(
            full_title_of_approved_subproject=title, current_status_of_the_site=status, location_subproject_realized=self.village,
            component=component or self.subcomponent, latitude=6.1 if coordinates else None,
            longitude=1.2 if coordinates else None, **fields)
        sp.projects.add(project or self.project)
        for i in range(photos):
            SubprojectFile.objects.create(subproject=sp, name=photo_name, url=f'zz/{title}-{i}.jpg', date_taken=date(2026, 1, 1))
        return sp

    def summary(self, project=None, component=None):
        return dict(images_status(project or self.project, component)['summary'])


class ImagesStatusTests(PhotosStatusFixtures):
    def test_photos_and_coordinates_of_completed_structures(self):
        complete = self.structure('ZZ OK', COMPLETED, photos=3)
        lacking = self.structure('ZZ 2 PHOTOS', COMPLETED, photos=2, coordinates=False)
        SubprojectFile.objects.create(subproject=lacking, name=COMPLETED, url='zz/plan.pdf', date_taken=date(2026, 1, 1))
        data = images_status(self.project)
        summary = dict(data['summary'])
        self.assertEqual(summary["Nombre d'ouvrages achevés"], 2)
        self.assertEqual(summary["Nombre d'ouvrages achevés avec 3 images"], 1)
        self.assertEqual(summary["Nombre d'ouvrages achevés sans 3 images"], 1)  # le .pdf n'est pas une photo
        self.assertEqual(data['without_photos'], [lacking])
        self.assertEqual(data['without_coordinates'], [lacking])
        self.assertNotIn(complete, data['without_coordinates'])

    def test_structures_in_progress_are_counted(self):
        self.structure('ZZ EN COURS PHOTO', IN_PROGRESS, photos=1, photo_name=IN_PROGRESS)
        self.structure('ZZ EN COURS', IN_PROGRESS)
        self.structure('ZZ ACHEVE', COMPLETED, photos=3)
        summary = self.summary()
        self.assertEqual((summary["Total"], summary["Nombre d'ouvrages en cours"]), (3, 2))
        self.assertEqual(summary["Nombre d'ouvrages en cours avec images"], 1)
        self.assertEqual(summary["Nombre d'ouvrages en cours sans images"], 1)

    def test_project_filter(self):
        self.structure('ZZ A', COMPLETED, photos=3)
        self.structure('ZZ B', COMPLETED, project=self.other_project)
        self.assertEqual(self.summary()["Total"], 1)
        self.assertEqual(self.summary(self.other_project)["Total"], 1)

    def test_component_filter_includes_its_sub_components(self):
        self.structure('ZZ 1.1', COMPLETED)
        self.structure('ZZ 1', COMPLETED, component=self.component)
        self.structure('ZZ 2', COMPLETED, component=self.other_component)
        self.assertEqual(self.summary(component=self.component)["Total"], 2)
        self.assertEqual(self.summary(component=self.subcomponent)["Total"], 1)
        self.assertEqual(self.summary(component=self.other_component)["Total"], 1)
        self.assertEqual(self.summary()["Total"], 3)

    def test_component_1_2_is_left_out_unless_chosen(self):
        self.structure('ZZ 2', COMPLETED, component=self.other_component)
        self.structure('ZZ 1.1', COMPLETED)
        with mock.patch('subprojects.export.images_status.EXCLUDED_COMPONENT_IDS', [self.other_component.id]):
            self.assertEqual(self.summary()["Total"], 1)
            self.assertEqual(self.summary(component=self.other_component)["Total"], 1)

    def test_by_technical_facilitator(self):
        self.structure('ZZ OK', COMPLETED, photos=3)
        self.structure('ZZ SANS', COMPLETED, coordinates=False)
        Facilitator.objects.using('cdd').create(
            no_sql_user='zz_u', no_sql_pass='x', no_sql_db_name='zz_db', username='zz_ft', password='x', code='ZZFT1',
            active=True, facilitator_type='technical_facilitator', name='ZZ FT',
            stabilization_administrative_ids=[self.village.id])
        row = next(r for r in images_status(self.project)['by_facilitator'] if r['name'] == 'ZZ FT')
        self.assertEqual((row['cantons'], row['completed'], row['without_photos'], row['without_coordinates']), (1, 2, 1, 1))
        self.assertEqual((row['photos_rate'], row['coordinates_rate'], row['global_rate']), (0.5, 0.5, 0.5))


class PhotosReportTests(PhotosStatusFixtures):
    def setUp(self):
        super().setUp()
        for target in ('cosomis.services.get_user_projects', 'cosomis.project_scope.get_user_projects'):
            patcher = mock.patch(target, return_value=[])
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client.force_login(User.objects.create_superuser('zz_admin', 'zz@example.com', 'pwd'))
        self.structure('ZZ 1.1', COMPLETED, photos=1)
        self.structure('ZZ 2', COMPLETED, component=self.other_component)

    def test_report_takes_the_project_and_component_filters(self):
        self.assertEqual(report_filters(ReportType.SP_PHOTOS), ('project', 'component'))
        data = compute(ReportParameters(report_type=ReportType.SP_PHOTOS, project=self.project, component=self.component))
        self.assertEqual(data['kpis'][0][1], 1)
        without_photos = data['sections'][0]['rows']
        self.assertEqual(without_photos, [['ZZ REGION', 'ZZ PREFECTURE', 'ZZ COMMUNE', 'ZZ CANTON', 'ZZ VILLAGE', '', 'ZZ 1.1',
                                           'ZZ COMPOSANTE 1.1']])

    def test_reports_page_generates_the_report(self):
        page = self.client.get(reverse('rapports:home'))
        self.assertContains(page, 'name="component"')
        self.assertContains(page, '"SP_PHOTOS": ["project", "component"]')
        for file_format in ('pdf', 'docx', 'xlsx'):
            response = self.client.get(reverse('rapports:home'), {
                'report_type': ReportType.SP_PHOTOS, 'format': file_format, 'project': self.project.id,
                'component': self.component.id})
            self.assertEqual(response.status_code, 200, file_format)
            self.assertTrue(response.content, file_format)

    def test_excel_export_takes_the_filters(self):
        url = reverse('subprojects:export:export_subprojects_images_status_excel')

        def totals(**params):
            workbook = load_workbook(BytesIO(self.client.get(url, params).content))
            self.assertEqual(workbook.sheetnames, ["Status des Images des ouvrages", "Villages_ouvrages sans 3 images",
                                                   "Villages_ouvrages sans coords", "Situation par FT"])
            return workbook.worksheets[0]['A2'].value

        self.assertEqual(totals(project=self.project.id), 2)
        self.assertEqual(totals(project=self.project.id, component=self.component.id), 1)
        self.assertEqual(totals(project_name=self.project.name, component=self.other_component.id), 1)
        self.assertEqual(totals(project=self.other_project.id), 0)

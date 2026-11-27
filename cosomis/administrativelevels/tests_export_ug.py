"""Export des UG (functions_export_ug) : colonnes FC affecté / FC stabilisé / FT stabilisé, sur demande."""
import datetime
from unittest import mock

from django.contrib.auth.models import User
from django.db import connections
from django.test import TestCase
from django.urls import reverse

from administrativelevels.functions_export_ug import (
    COLUMNS, FACILITATOR_COLUMNS, export_columns, get_geographical_units_rows,
)
from administrativelevels.models import CVD, AdministrativeLevel as A, GeographicalUnit as GU
from assignments.models import AssignAdministrativeLevelToFacilitator as Assign
from authentication.models import Facilitator
from subprojects.models import Project

FC_ASSIGNED, FC_PHONE, FC_EMAIL = FACILITATOR_COLUMNS['assigned']
FC_STABILIZED = FACILITATOR_COLUMNS['community'][0]
FT_STABILIZED, FT_PHONE, FT_EMAIL = FACILITATOR_COLUMNS['technical']


class ExportFixtures(TestCase):
    databases = {'default', 'cdd'}  # 'cdd' = même base (table des facilitateurs de CDD)

    def setUp(self):
        region = A.objects.create(name='ZZ REGION', type=A.REGION)
        prefecture = A.objects.create(name='ZZ PREFECTURE', type=A.PREFECTURE, parent=region)
        commune = A.objects.create(name='ZZ COMMUNE', type=A.COMMUNE, parent=prefecture)
        self.canton = A.objects.create(name='ZZ CANTON', type=A.CANTON, parent=commune)
        self.unit = GU.objects.create(canton=self.canton, attributed_number_in_canton=1, unique_code='ZZ000001')
        self.cvd = CVD.objects.create(name='ZZ CVD', geographical_unit=self.unit, unique_code='ZZ000001')
        self.v1 = A.objects.create(name='ZZ V1', type=A.VILLAGE, parent=self.canton, cvd=self.cvd, geographical_unit=self.unit)
        self.v2 = A.objects.create(name='ZZ V2', type=A.VILLAGE, parent=self.canton, cvd=self.cvd, geographical_unit=self.unit)
        self.ids = [self.canton.id, self.v1.id, self.v2.id]
        self.project = Project.objects.create(name='ZZ PROJECT', description='-')
        self.other_project = Project.objects.create(name='ZZ OTHER', description='-')
        self.count = 0

    def facilitator(self, name, kind='community_facilitator', stabilized=(), updated=None, **fields):
        self.count += 1
        values = dict(no_sql_user=f'zz_u{self.count}', no_sql_pass='x', no_sql_db_name=f'zz_db{self.count}',
                      username=f'zz_{self.count}', password='x', code=f'ZZ{self.count:04d}', active=True,
                      facilitator_type=kind, name=name, phone=f'9000000{self.count}', email=f'zz{self.count}@example.com',
                      stabilization_administrative_ids=[v.id for v in stabilized])
        values.update(fields)
        facilitator = Facilitator.objects.using('cdd').create(**values)
        if updated:
            with connections['cdd'].cursor() as cursor:
                cursor.execute("UPDATE authentication_facilitator SET updated_date = %s WHERE id = %s", [updated, facilitator.id])
        return facilitator

    def assign(self, facilitator, village, project=None, activated=True):
        return Assign.objects.create(administrative_level=village, facilitator_id=str(facilitator.id),
                                     project=project or self.project, activated=activated)

    def rows(self, with_facilitators=True):
        rows = get_geographical_units_rows(self.ids, with_facilitators=with_facilitators, project_id=self.project.id)
        return {row['Village/Quartier']: row for row in rows}


class ExportFacilitatorsTests(ExportFixtures):
    def test_columns_only_when_asked(self):
        self.assertEqual(export_columns(False), list(COLUMNS))
        columns = export_columns(True)
        position = columns.index('Unité géographique')
        self.assertEqual(columns[position + 1:position + 10], [c for cs in FACILITATOR_COLUMNS.values() for c in cs])
        self.assertNotIn(FC_ASSIGNED, self.rows(with_facilitators=False)['ZZ V1'])

    def test_assigned_fc_is_the_active_assignment_on_the_current_project(self):
        current = self.facilitator('ZZ FC COURANT')
        self.assign(self.facilitator('ZZ FC ANCIEN'), self.v1, activated=False)
        self.assign(current, self.v1)
        self.assign(self.facilitator('ZZ FC AUTRE PROJET'), self.v2, project=self.other_project)
        rows = self.rows()
        self.assertEqual((rows['ZZ V1'][FC_ASSIGNED], rows['ZZ V1'][FC_PHONE], rows['ZZ V1'][FC_EMAIL]),
                         ('ZZ FC COURANT', current.phone, current.email))
        self.assertIsNone(rows['ZZ V2'][FC_ASSIGNED])  # affectation sur un autre projet seulement

    def test_last_stabilized_fc_and_ft(self):
        old = datetime.datetime(2025, 1, 1, tzinfo=datetime.timezone.utc)
        recent = datetime.datetime(2026, 6, 1, tzinfo=datetime.timezone.utc)
        self.facilitator('ZZ FC ANCIEN', stabilized=[self.v1], updated=old)
        self.facilitator('ZZ FC RECENT', stabilized=[self.v1, self.v2], updated=recent)
        self.facilitator('ZZ FC INACTIF', stabilized=[self.v1], updated=recent + datetime.timedelta(days=1), active=False)
        self.facilitator('ZZ FC TEST', stabilized=[self.v1], updated=recent + datetime.timedelta(days=1), develop_mode=True)
        ft = self.facilitator('ZZ FT', kind='technical_facilitator', stabilized=[self.v2], updated=old)
        rows = self.rows()
        self.assertEqual(rows['ZZ V1'][FC_STABILIZED], 'ZZ FC RECENT')
        self.assertEqual(rows['ZZ V2'][FC_STABILIZED], 'ZZ FC RECENT')
        self.assertIsNone(rows['ZZ V1'][FT_STABILIZED])
        self.assertEqual((rows['ZZ V2'][FT_STABILIZED], rows['ZZ V2'][FT_PHONE], rows['ZZ V2'][FT_EMAIL]),
                         ('ZZ FT', ft.phone, ft.email))

    def test_without_modification_date_the_most_recently_created_wins(self):
        self.facilitator('ZZ FC 1', stabilized=[self.v1])
        self.facilitator('ZZ FC 2', stabilized=[self.v1])
        self.assertEqual(self.rows()['ZZ V1'][FC_STABILIZED], 'ZZ FC 2')

    def test_assigned_and_stabilized_are_independent(self):
        assigned = self.facilitator('ZZ FC AFFECTE')
        self.assign(assigned, self.v1)
        self.facilitator('ZZ FC STABILISE', stabilized=[self.v1])
        row = self.rows()['ZZ V1']
        self.assertEqual((row[FC_ASSIGNED], row[FC_STABILIZED]), ('ZZ FC AFFECTE', 'ZZ FC STABILISE'))


class ExportViewTests(ExportFixtures):
    def setUp(self):
        super().setUp()
        for target in ('cosomis.services.get_user_projects', 'cosomis.project_scope.get_user_projects'):
            patcher = mock.patch(target, return_value=[])
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client.force_login(User.objects.create_superuser('zz_admin', 'zz@example.com', 'pwd'))
        session = self.client.session
        session['project_id'] = self.project.id
        session['tree_structure_projects_ids'] = [self.project.id]
        session.save()
        self.url = reverse('administrativelevels:download_geographical_units')

    def export(self, **data):
        captured = {}

        def fake_download(request, file_path, content_type):
            captured['path'] = file_path
            from django.http import HttpResponse
            return HttpResponse('ok')

        with mock.patch('administrativelevels.views.get_export_administrative_level_ids', return_value=self.ids), \
                mock.patch('administrativelevels.views.download_file.download', side_effect=fake_download), \
                mock.patch('administrativelevels.views.get_geographical_units_under_file_excel_or_csv',
                           return_value='x.csv') as export:
            self.client.post(self.url, dict(file_type='csv', **data))
        return export.call_args.kwargs

    def test_checkbox_drives_the_facilitator_columns(self):
        self.assertEqual(self.export(), {'with_facilitators': False, 'project_id': self.project.id})
        self.assertEqual(self.export(with_facilitators='on')['with_facilitators'], True)

    def test_checkbox_only_in_the_geographical_units_modal(self):
        page = self.client.get(reverse('administrativelevels:geographical_units_list'))
        self.assertContains(page, 'name="with_facilitators"')
        page = self.client.get(reverse('administrativelevels:cvds_list'))
        self.assertNotContains(page, 'name="with_facilitators"')

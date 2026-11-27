"""Colonnes SZ (dernier superviseur du village, functions_supervisors) des exports des niveaux administratifs, des
CVD et des UG."""
import datetime
import os

import pandas as pd
from django.contrib.auth.models import Group, User
from django.db import connections
from django.test import TestCase

from administrativelevels.functions import get_administratives_levels_under_file_excel_or_csv
from administrativelevels.functions_cvd import get_cvd_under_file_excel_or_csv
from administrativelevels.functions_export_ug import get_geographical_units_rows
from administrativelevels.functions_supervisors import SUPERVISOR_COLUMNS, village_supervisors
from administrativelevels.models import CVD, AdministrativeLevel as A, GeographicalUnit as GU

SZ, SZ_EMAIL = SUPERVISOR_COLUMNS
OLD = datetime.datetime(2025, 1, 1, tzinfo=datetime.timezone.utc)
RECENT = datetime.datetime(2026, 6, 1, tzinfo=datetime.timezone.utc)


class SupervisorFixtures(TestCase):
    databases = {'default', 'cdd'}  # 'cdd' = même base (fiches de localités de CDD)

    def setUp(self):
        region = A.objects.create(name='ZZ REGION', type=A.REGION)
        prefecture = A.objects.create(name='ZZ PREFECTURE', type=A.PREFECTURE, parent=region)
        commune = A.objects.create(name='ZZ COMMUNE', type=A.COMMUNE, parent=prefecture)
        self.canton = A.objects.create(name='ZZ CANTON', type=A.CANTON, parent=commune)
        self.unit = GU.objects.create(canton=self.canton, attributed_number_in_canton=1, unique_code='ZZ-UG-1')
        self.cvd = CVD.objects.create(name='ZZ CVD', geographical_unit=self.unit, unique_code='ZZ-CVD-1')
        self.v1 = A.objects.create(name='ZZ V1', type=A.VILLAGE, parent=self.canton, cvd=self.cvd, geographical_unit=self.unit)
        self.v2 = A.objects.create(name='ZZ V2', type=A.VILLAGE, parent=self.canton, cvd=self.cvd, geographical_unit=self.unit)
        self.v3 = A.objects.create(name='ZZ V3', type=A.VILLAGE, parent=self.canton)
        CVD.objects.filter(pk=self.cvd.pk).update(headquarters_village=self.v2)
        self.cvd.refresh_from_db()
        # Utilisateurs, groupes et localités sur la connexion 'cdd' (celle qui lit les localités) : en test, chaque
        # connexion a sa transaction et ne voit pas ce que l'autre a créé.
        self.group, _created = Group.objects.using('cdd').get_or_create(name='Supervisor')

    def supervisor(self, username, villages, updated, additional=(), active=True, group=True):
        # En SQL : la création par l'ORM déclenche un signal qui écrit (jeton) sur l'autre connexion.
        with connections['cdd'].cursor() as cursor:
            cursor.execute(
                "INSERT INTO auth_user (password, is_superuser, username, first_name, last_name, email, is_staff, "
                "is_active, date_joined) VALUES ('x', false, %s, %s, 'SZ', %s, false, %s, now()) RETURNING id",
                [username, username.upper(), f'{username}@example.com', active])
            user_id = cursor.fetchone()[0]
            if group:
                cursor.execute("INSERT INTO auth_user_groups (user_id, group_id) VALUES (%s, %s)", [user_id, self.group.id])
        user = User.objects.using('cdd').get(pk=user_id)
        with connections['cdd'].cursor() as cursor:
            cursor.execute(
                "INSERT INTO authentication_userlocalities (user_id, administrative_id, administrative_choices, "
                "additional_administrative_choices, village_ids, additional_village_ids, updated_at) "
                "VALUES (%s, '1', '[]', '[]', %s::jsonb, %s::jsonb, %s)",
                [user.id, str([v.id for v in villages]), str([v.id for v in additional]), updated])
        return user


class VillageSupervisorsTests(SupervisorFixtures):
    def test_last_updated_supervisor_of_each_village(self):
        old = self.supervisor('zz_old', [self.v1, self.v2], OLD)
        recent = self.supervisor('zz_recent', [self.v1], RECENT)
        self.supervisor('zz_inactive', [self.v1, self.v2], RECENT + datetime.timedelta(days=1), active=False)
        self.supervisor('zz_not_sz', [self.v1, self.v2], RECENT + datetime.timedelta(days=1), group=False)
        self.assertEqual(village_supervisors([self.v1.id, self.v2.id, self.v3.id]), {self.v1.id: recent, self.v2.id: old})

    def test_additional_villages_count(self):
        sz = self.supervisor('zz_add', [], OLD, additional=[self.v3])
        self.assertEqual(village_supervisors([self.v3.id]), {self.v3.id: sz})


class ExportSupervisorColumnsTests(SupervisorFixtures):
    def setUp(self):
        super().setUp()
        self.sz1 = self.supervisor('zz_one', [self.v1], OLD)
        self.sz2 = self.supervisor('zz_two', [self.v2], RECENT)

    def read(self, relative_path):
        path = os.path.join('media', relative_path.replace('\\\\', '/'))
        self.addCleanup(os.remove, path)
        return pd.read_csv(path).fillna('')

    def test_administrative_levels_export(self):
        frame = self.read(get_administratives_levels_under_file_excel_or_csv('csv', [self.v1.id, self.v2.id, self.v3.id]))
        rows = {r['Village/localité']: (r[SZ], r[SZ_EMAIL]) for _i, r in frame.iterrows()}
        self.assertEqual(rows, {'ZZ V1': ('ZZ_ONE SZ', 'zz_one@example.com'), 'ZZ V2': ('ZZ_TWO SZ', 'zz_two@example.com'),
                                'ZZ V3': ('', '')})

    def test_cvd_export_lists_the_supervisors_of_its_villages(self):
        frame = self.read(get_cvd_under_file_excel_or_csv('csv', [self.v1.id, self.v2.id]))
        row = frame[frame['CVD'] == 'ZZ CVD'].iloc[0]
        self.assertEqual(row[SZ], 'ZZ_TWO SZ; ZZ_ONE SZ')  # village siège d'abord
        self.assertEqual(row[SZ_EMAIL], 'zz_two@example.com; zz_one@example.com')

    def test_geographical_units_export(self):
        rows = {r['Village/Quartier']: r for r in get_geographical_units_rows([self.canton.id, self.v1.id, self.v2.id])}
        self.assertEqual((rows['ZZ V1'][SZ], rows['ZZ V2'][SZ_EMAIL]), ('ZZ_ONE SZ', 'zz_two@example.com'))

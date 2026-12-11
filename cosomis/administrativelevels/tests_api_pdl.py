"""API get-administrative-levels-for-pdl : niveaux administratifs lus par la commande 1_syncvillagegeneral du PDL."""
from django.test import TestCase, override_settings

from administrativelevels.models import CVD, AdministrativeLevel as A, GeographicalUnit

TOKEN = 'pdl-test-token'


@override_settings(TOKEN_ALLOWED_TO_ACCESS_API=[TOKEN])
class AdministrativeLevelsForPdlApiTestCase(TestCase):
    url = '/api/administrativelevels/get-administrative-levels-for-pdl/'

    def setUp(self):
        self.region = A.objects.create(name="ZZTEST SAVANES", type=A.REGION)
        self.prefecture = A.objects.create(name="OTI", type=A.PREFECTURE, parent=self.region)
        self.commune = A.objects.create(name="OTI 2", type=A.COMMUNE, parent=self.prefecture)
        self.canton = A.objects.create(name="LOKO", type=A.CANTON, parent=self.commune)
        self.village = A.objects.create(name="Kerekete", type=A.VILLAGE, parent=self.canton,
                                        latitude="10.123456", longitude="0.654321")
        self.other_village = A.objects.create(name="TOMONGUE", type=A.VILLAGE, parent=self.canton)
        unit = GeographicalUnit.objects.create(canton=self.canton, attributed_number_in_canton=1, unique_code="ZZTEST-UG1")
        cvd = CVD.objects.create(name="CVD 1", geographical_unit=unit, unique_code="ZZTEST-CVD1",
                                 headquarters_village=self.village)
        A.objects.filter(pk__in=[self.village.pk, self.other_village.pk]).update(cvd=cvd)

    def post(self, data):
        return self.client.post(self.url, data, content_type='application/json')

    def test_requires_a_token(self):
        self.assertEqual(self.post({}).status_code, 400)
        self.assertEqual(self.post({'token': 'wrong'}).status_code, 400)

    def test_lists_every_level_with_parents_first(self):
        response = self.post({'token': TOKEN})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        order = [row['id'] for row in data]
        for row in data:
            if row['parent_id']:
                self.assertLess(order.index(row['parent_id']), order.index(row['id']))

        rows = {row['id']: row for row in data}
        village = rows[self.village.pk]
        self.assertEqual(village['name'], "KEREKETE")  # le SIG range les noms en majuscules
        self.assertEqual(village['type'], A.VILLAGE)
        self.assertEqual(village['parent_id'], self.canton.pk)
        self.assertTrue(village['is_headquarters'])
        self.assertEqual((village['latitude'], village['longitude']), ("10.123456", "0.654321"))

        self.assertFalse(rows[self.other_village.pk]['is_headquarters'])
        self.assertIsNone(rows[self.other_village.pk]['latitude'])
        self.assertIsNone(rows[self.region.pk]['parent_id'])

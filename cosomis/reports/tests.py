"""Reports page: operational reports (sub-projects, administrative levels, procurement) and photo albums."""
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import translation

from administrativelevels.models import CVD, AdministrativeLevel as A, GeographicalUnit
from procurement.models import Delivery, DeliveryLine, SupplyOrder, SupplyOrderLine
from reports.financial_reports import (ReportCategory, ReportParameters, ReportType, compute, excel,
                                       grouped_report_choices, pdf, report_category)
from reports.gallery_export import GalleryParameters, collect
from reports.word_report import word
from subprojects.models import Project, Subproject, SubprojectFile, SubprojectSector, SubprojectTypeDesignation


def tiny_jpeg():
    from PIL import Image
    stream = BytesIO()
    Image.new('RGB', (40, 30), 'green').save(stream, format='JPEG')
    return stream.getvalue(), 40, 30


class ReportFixtures(TestCase):
    databases = {'default', 'cdd'}  # 'cdd' = same database (projects of the user, facilitators)

    @classmethod
    def setUpTestData(cls):
        for name in ('Subproject', 'Infrastructure'):
            SubprojectTypeDesignation.objects.get_or_create(name=name)
        for name in ('Education', 'Hydraulique'):
            SubprojectSector.objects.get_or_create(name=name)
        cls.project = Project.objects.create(name='ZZ PROJECT', description='-')
        region = A.objects.create(name='ZZ REGION', type=A.REGION)
        prefecture = A.objects.create(name='ZZ PREFECTURE', type=A.PREFECTURE, parent=region)
        cls.commune = A.objects.create(name='ZZ COMMUNE', type=A.COMMUNE, parent=prefecture)
        cls.canton = A.objects.create(name='ZZ CANTON', type=A.CANTON, parent=cls.commune)
        other_commune = A.objects.create(name='ZZ OTHER COMMUNE', type=A.COMMUNE, parent=prefecture)
        other_canton = A.objects.create(name='ZZ OTHER CANTON', type=A.CANTON, parent=other_commune)
        unit = GeographicalUnit.objects.create(canton=cls.canton, attributed_number_in_canton=1, unique_code='ZZ-UG-1')
        cls.cvd = CVD.objects.create(name='ZZ CVD', geographical_unit=unit, unique_code='ZZ-CVD-1', account_number='123')
        cls.village = A.objects.create(name='ZZ VILLAGE', type=A.VILLAGE, parent=cls.canton, cvd=cls.cvd)
        cls.village_without_cvd = A.objects.create(name='ZZ VILLAGE 2', type=A.VILLAGE, parent=cls.canton)
        cls.far_village = A.objects.create(name='ZZ FAR VILLAGE', type=A.VILLAGE, parent=other_canton)

        def subproject(title, designation, sector, village, **fields):
            sp = Subproject.objects.create(full_title_of_approved_subproject=title, subproject_type_designation_id=designation,
                                           subproject_sector_id=sector, location_subproject_realized=village, **fields)
            sp.projects.add(cls.project)
            return sp

        # As in the data: a sub-project's row is its main structure (number_of_infrastructures = 1); its other
        # structures are "Infrastructure" rows linked to it, with the same joint number and a copy of its beneficiaries.
        cls.kit = subproject('School', 'Subproject', 'Education', cls.village, estimated_cost=1000,
                             number=1, joint_subproject_number=1, number_of_infrastructures=1,
                             contract_amount_work_companies=800, current_level_of_physical_realization_of_the_work_percent=50,
                             direct_beneficiaries_men=10, direct_beneficiaries_women=30,
                             name_of_the_awarded_company_works_companies='A & B <BTP>',
                             expected_end_date_of_the_contract=date.today() - timedelta(days=5),
                             current_status_of_the_site='En cours')
        cls.structure = subproject('School', 'Infrastructure', 'Education', cls.village, estimated_cost=200,
                                   number=2, joint_subproject_number=1, number_of_infrastructures=1,
                                   link_to_subproject=cls.kit, current_status_of_the_site='Achevé',
                                   direct_beneficiaries_men=10, direct_beneficiaries_women=30)
        cls.borehole = subproject('Borehole', 'Subproject', 'Hydraulique', cls.far_village, estimated_cost=500,
                                  number=3, joint_subproject_number=2, number_of_infrastructures=1,
                                  current_status_of_the_site='Achevé', direct_beneficiaries_men=5)
        subproject('Abandoned', 'Subproject', 'Education', cls.village, estimated_cost=9999, number=4,
                   joint_subproject_number=3, number_of_infrastructures=1, infrastructure_deleted=True)

        order = SupplyOrder.objects.create(subproject=cls.kit, reference='BC-1', subject='Benches', supplier='Wood & Co',
                                           expected_delivery_date=date.today() - timedelta(days=1))
        line = SupplyOrderLine.objects.create(order=order, designation='Bench', quantity=Decimal('10'), unit_price=Decimal('5'))
        delivery = Delivery.objects.create(order=order, delivery_note='BL-1')
        DeliveryLine.objects.create(delivery=delivery, order_line=line, quantity_delivered=Decimal('4'))

    def setUp(self):
        # KPI labels are compared in English (the site's default language is French).
        translation.activate('en')
        self.addCleanup(translation.deactivate)

    def parameters(self, report_type, **kwargs):
        return ReportParameters(report_type=report_type, project=self.project, **kwargs)


class ReportTypeTests(TestCase):
    def test_categories(self):
        self.assertEqual(report_category(ReportType.SUMMARY), ReportCategory.FINANCIAL)
        self.assertEqual(report_category(ReportType.SP_LIST), ReportCategory.SUBPROJECTS)
        self.assertEqual(report_category(ReportType.ADM_CVD), ReportCategory.ADMINISTRATIVE)
        self.assertEqual(report_category(ReportType.PROC_ORDERS), ReportCategory.PROCUREMENT)
        self.assertEqual(report_category(ReportType.FAC_LIST), ReportCategory.FACILITATORS)

    def test_every_type_is_in_one_group(self):
        codes = [code for _label, choices in grouped_report_choices() for code, _l in choices]
        self.assertEqual(sorted(codes), sorted(ReportType.values))
        self.assertTrue(all(len(code) <= 20 for code in ReportType.values))  # ReportTemplate.report_type max_length


class SubprojectReportTests(ReportFixtures):
    def test_summary_counts_as_the_dashboard_and_skips_deleted(self):
        data = compute(self.parameters(ReportType.SP_SUMMARY))
        kpis = dict(data['kpis'])
        self.assertEqual(kpis['Sub-projects'], 2)  # "Subproject" rows
        self.assertEqual(kpis['Infrastructures'], 3)  # every structure, the sub-projects' own rows included
        self.assertEqual(kpis['Estimated cost'], '1 700')  # 1000 + 200 + 500, the deleted one left out
        self.assertEqual(kpis['Late'], 1)
        self.assertEqual(kpis['Beneficiaries'], '45')  # once per sub-project: the structure's copy is not added
        self.assertEqual(kpis['Sub-projects completed'], 1)
        self.assertEqual(kpis['Infrastructures completed'], 2)
        states = data['sections'][0]['rows']
        self.assertEqual([row[1] for row in states], [1, 1, 0])  # sub-projects: completed, in progress, not started
        self.assertEqual([row[3] for row in states], [2, 1, 0])  # infrastructures

    def test_locality_filter(self):
        data = compute(self.parameters(ReportType.SP_LIST, locality=self.commune))
        rows = data['sections'][0]['rows']
        # The structure is listed right after its sub-project, under the sub-project's title.
        self.assertEqual([(row[0], row[1]) for row in rows], [('School', 'SP-1'), ('School', 'INF-2')])

    def test_sector_and_designation_filters(self):
        rows = compute(self.parameters(ReportType.SP_LIST, sector='Hydraulique'))['sections'][0]['rows']
        self.assertEqual([r[0] for r in rows], ['Borehole'])
        rows = compute(self.parameters(ReportType.SP_LIST, designation='Subproject'))['sections'][0]['rows']
        self.assertEqual(sorted(r[1] for r in rows), ['SP-1', 'SP-3'])
        rows = compute(self.parameters(ReportType.SP_LIST, designation='Infrastructure'))['sections'][0]['rows']
        self.assertEqual(sorted(r[1] for r in rows), ['INF-2', 'SP-1', 'SP-3'])

    def test_beneficiaries_once_per_subproject(self):
        kpis = dict(compute(self.parameters(ReportType.SP_BENEFICIARIES))['kpis'])
        self.assertEqual(kpis['Total beneficiaries'], '45')  # 40 + 5, not 40 + 40 + 5

    def test_progress_lists_late_works(self):
        late = compute(self.parameters(ReportType.SP_PROGRESS))['sections'][1]['rows']
        self.assertEqual(len(late), 1)
        self.assertIn('School', late[0][0])

    def test_every_format_renders_with_markup_characters(self):
        # "A & B <BTP>" must not break the PDF (ReportLab parses paragraph text as markup).
        for report_type in (ReportType.SP_SUMMARY, ReportType.SP_CONTRACTS, ReportType.SP_BENEFICIARIES):
            p = self.parameters(report_type, locality=self.commune)
            for render in (pdf, word, excel):
                self.assertTrue(render(p))


class AdministrativeReportTests(ReportFixtures):
    def test_summary_of_a_commune(self):
        kpis = dict(compute(self.parameters(ReportType.ADM_SUMMARY, locality=self.commune))['kpis'])
        self.assertEqual(kpis['Cantons'], 1)
        self.assertEqual(kpis['Villages'], 2)
        self.assertEqual(kpis['CVDs'], 1)
        self.assertEqual(kpis['Villages without CVD'], 1)
        self.assertEqual(kpis['Sub-projects'], 1)

    def test_villages_without_cvd(self):
        rows = compute(self.parameters(ReportType.ADM_NO_CVD, locality=self.commune))['sections'][0]['rows']
        self.assertEqual([r[0] for r in rows], ['ZZ VILLAGE 2'])

    def test_cvds(self):
        rows = compute(self.parameters(ReportType.ADM_CVD, locality=self.canton))['sections'][0]['rows']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], 'ZZ CVD')
        self.assertEqual(rows[0][4], 1)  # villages of the CVD


class ProcurementReportTests(ReportFixtures):
    def test_orders(self):
        data = compute(self.parameters(ReportType.PROC_ORDERS))
        kpis = dict(data['kpis'])
        self.assertEqual(kpis['Orders'], 1)
        self.assertEqual(kpis['Partially delivered'], 1)
        self.assertEqual(kpis['Late'], 1)
        self.assertEqual(data['sections'][0]['rows'][0][7], '40.0 %')

    def test_orders_outside_the_locality_are_left_out(self):
        far = A.objects.get(name='ZZ OTHER COMMUNE')
        self.assertEqual(dict(compute(self.parameters(ReportType.PROC_ORDERS, locality=far))['kpis'])['Orders'], 0)

    def test_suppliers_and_deliveries_render(self):
        for report_type in (ReportType.PROC_SUPPLIERS, ReportType.PROC_DELIVERIES):
            self.assertTrue(pdf(self.parameters(report_type)))


class GalleryExportTests(ReportFixtures):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        base = 'https://cddfiles.s3.amazonaws.com/zz/'
        SubprojectFile.objects.create(subproject=cls.kit, name='Front', url=base + 'a.jpg', date_taken=date(2026, 3, 1))
        SubprojectFile.objects.create(subproject=cls.structure, name='Latrines', url=base + 'b.jpg', date_taken=date(2025, 3, 1))
        SubprojectFile.objects.create(subproject=cls.borehole, name='Pump', url=base + 'c.jpg', date_taken=date(2026, 3, 1))
        SubprojectFile.objects.create(subproject=cls.kit, name='Plan', url=base + 'plan.pdf', file_type='pdf',
                                      date_taken=date(2026, 3, 1))

    def test_photos_of_a_subproject_include_its_structures(self):
        photos = collect(GalleryParameters(source='works', project=self.project, subproject=self.kit))
        self.assertEqual(sorted(f['name'] for f in photos), ['Front', 'Latrines'])

    def test_filters_and_limit(self):
        p = GalleryParameters(source='works', project=self.project, sector='Hydraulique')
        self.assertEqual([f['name'] for f in collect(p)], ['Pump'])
        p = GalleryParameters(source='works', project=self.project, year=2026, limit=1)
        self.assertEqual(len(collect(p)), 1)
        self.assertEqual(len(p.notes), 1)  # truncated

    def test_meeting_photos_need_a_locality(self):
        p = GalleryParameters(source='cycle', project=self.project)
        self.assertEqual(collect(p), [])
        self.assertEqual(len(p.notes), 1)


@mock.patch('reports.gallery_export.fetch', lambda url: tiny_jpeg())
@mock.patch('cosomis.services.get_user_projects', lambda user: [])  # reads a CDD table (site-wide context processor)
class ReportViewTests(ReportFixtures):
    def setUp(self):
        super().setUp()
        self.client.force_login(User.objects.create_user('zz-reports', password='x'))
        SubprojectFile.objects.create(subproject=self.kit, name='Front', url='https://cddfiles.s3.amazonaws.com/zz/a.jpg',
                                      date_taken=date(2026, 3, 1))

    def test_page(self):
        response = self.client.get(reverse('rapports:home'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, ReportType.SP_SUMMARY.value)

    def test_locality_cascade_of_both_forms(self):
        response = self.client.get(reverse('rapports:home'))
        # Two cascades (report and photo gallery), plain lists: select2 would not send the native change event.
        self.assertEqual(response.content.decode().count('class="mb-2 js-geo-cascade"'), 2)
        self.assertEqual(response.content.decode().count('js-geo no-select2'), 10)
        children = self.client.get(reverse('administrativelevels:gallery_children'), {'parent': self.commune.pk}).json()
        self.assertEqual([v['name'] for v in children['values']], ['ZZ CANTON'])

    def test_operational_report_with_locality(self):
        response = self.client.get(reverse('rapports:home'), {
            'report_type': ReportType.SP_LIST, 'format': 'xlsx', 'project': self.project.pk, 'commune': self.commune.pk})
        self.assertEqual(response.status_code, 200)
        self.assertIn('spreadsheetml', response['Content-Type'])

    def test_gallery_album_in_both_formats(self):
        for file_format, content_type in (('docx', 'wordprocessingml'), ('pdf', 'pdf')):
            response = self.client.get(reverse('rapports:gallery'), {
                'source': 'works', 'project': self.project.pk, 'canton': self.canton.pk, 'format': file_format})
            self.assertEqual(response.status_code, 200)
            self.assertIn(content_type, response['Content-Type'])

    def test_gallery_with_unknown_subproject_shows_the_form_again(self):
        response = self.client.get(reverse('rapports:gallery'), {'subproject': 999999, 'format': 'pdf'})
        self.assertEqual(response.status_code, 200)
        self.assertIn('subproject', response.context['gallery_form'].errors)

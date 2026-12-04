"""Predefined financial reports (PDF on the COSO/MFB letterhead, or Excel).

Every figure comes from FinancialDashboardView's own aggregation, so a report can
never disagree with the financial dashboard for the same filters.
"""
import os
import re
from dataclasses import dataclass, field
from io import BytesIO
from types import SimpleNamespace
from xml.sax.saxutils import escape

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext, gettext_lazy as _

LETTERHEAD = os.path.join(settings.BASE_DIR, 'static', 'images', 'entete_coso_mfb.jpg')
GREEN = '#0B7A3E'
# Share of the letterhead image height taken by its header (logos) and its footer band.
LETTERHEAD_TOP_SHARE = 0.185
LETTERHEAD_BOTTOM_SHARE = 0.105


def letterhead_parts():
    """Top (logos) and bottom (address band) parts of the full-page letterhead, as PNG streams."""
    from PIL import Image

    if not os.path.exists(LETTERHEAD):
        return None, None
    image = Image.open(LETTERHEAD).convert('RGB')
    width, height = image.size
    parts = []
    for box in ((0, 0, width, int(height * LETTERHEAD_TOP_SHARE)),
                (0, int(height * (1 - LETTERHEAD_BOTTOM_SHARE)), width, height)):
        stream = BytesIO()
        image.crop(box).save(stream, format='PNG')
        stream.seek(0)
        parts.append(stream)
    return parts


SOFT_GREEN = '#EAF5EE'
GREY = '#2F3740'  # dark grey: secondary text must stay readable once printed


class ReportType(models.TextChoices):
    # Financial reports
    SUMMARY = 'SUMMARY', _('Summary of the financial situation')
    BY_PROJECT = 'BY_PROJECT', _('Situation by IDA project')
    BY_FUNDING = 'BY_FUNDING', _('Situation by credit / grant')
    FUND_REQUESTS = 'FUND_REQUESTS', _('List of fund requests')
    DISBURSEMENTS = 'DISBURSEMENTS', _('List of disbursements')
    BANK_TRANSFERS = 'BANK_TRANSFERS', _('List of bank transfers')
    ACCOUNT_BALANCES = 'ACCOUNT_BALANCES', _('Account balances')
    # Sub-projects and infrastructures (reports.operational_reports)
    SP_SUMMARY = 'SP_SUMMARY', _('Summary of sub-projects and infrastructures')
    SP_LIST = 'SP_LIST', _('List of sub-projects and infrastructures')
    SP_PROGRESS = 'SP_PROGRESS', _('Progress of the works')
    SP_CONTRACTS = 'SP_CONTRACTS', _('Works contracts')
    SP_BENEFICIARIES = 'SP_BENEFICIARIES', _('Beneficiaries of the sub-projects')
    SP_PHOTOS = 'SP_PHOTOS', _('Photos and coordinates of the structures')
    SP_PHOTOS_ALL = 'SP_PHOTOS_ALL', _('Photos and coordinates of the structures, including component 1.2')
    # Administrative levels
    ADM_SUMMARY = 'ADM_SUMMARY', _('Summary of the administrative levels')
    ADM_VILLAGES = 'ADM_VILLAGES', _('List of villages')
    ADM_NO_CVD = 'ADM_NO_CVD', _('Villages without CVD')
    ADM_CVD = 'ADM_CVD', _('List of CVDs')
    # Procurement
    PROC_ORDERS = 'PROC_ORDERS', _('List of supply orders')
    PROC_SUPPLIERS = 'PROC_SUPPLIERS', _('Situation by supplier')
    PROC_DELIVERIES = 'PROC_DELIVERIES', _('Deliveries and receptions')
    # Facilitators
    FAC_SUMMARY = 'FAC_SUMMARY', _('Summary of the facilitators')
    FAC_LIST = 'FAC_LIST', _('List of facilitators')


class ReportCategory(models.TextChoices):
    FINANCIAL = 'financial', _('Financial')
    SUBPROJECTS = 'subprojects', _('Sub-projects and infrastructures')
    ADMINISTRATIVE = 'administrative', _('Administrative levels')
    PROCUREMENT = 'procurement', _('Procurement')
    FACILITATORS = 'facilitators', _('Facilitators')


CATEGORY_PREFIXES = {'SP_': ReportCategory.SUBPROJECTS, 'ADM_': ReportCategory.ADMINISTRATIVE,
                     'PROC_': ReportCategory.PROCUREMENT, 'FAC_': ReportCategory.FACILITATORS}
# Filters each category of report takes into account (the others are hidden in the form and ignored). The same
# filters are applied the same way everywhere (one or several projects, with their child projects or not; the
# locality and the waves; the sector, type, designation, component and status of the structures; the year):
# a report only leaves out the filters that make no sense for its data.
STRUCTURE_FILTERS = ('project', 'locality', 'wave', 'sector', 'subproject_type', 'designation', 'component', 'status')
CATEGORY_FILTERS = {
    ReportCategory.FINANCIAL: ('project', 'funding', 'year'),
    ReportCategory.SUBPROJECTS: STRUCTURE_FILTERS,
    ReportCategory.ADMINISTRATIVE: ('project', 'locality', 'wave'),
    ReportCategory.PROCUREMENT: STRUCTURE_FILTERS + ('year',),
    ReportCategory.FACILITATORS: ('project', 'locality', 'wave'),
}


# Reports whose filters differ from those of their category.
TYPE_FILTERS = {
    # completed and in-progress structures are counted apart: no status filter
    ReportType.SP_PHOTOS: ('project', 'locality', 'wave', 'sector', 'subproject_type', 'designation', 'component'),
    ReportType.SP_PHOTOS_ALL: ('project', 'locality', 'wave', 'sector', 'subproject_type', 'designation', 'component'),
    # bank transfers and account balances are bound to accounts (located), not to a project or a funding
    ReportType.BANK_TRANSFERS: ('locality', 'year'),
    ReportType.ACCOUNT_BALANCES: ('locality', 'year'),
}

STATUSES = {
    'not_started': _("Not started"),
    'in_progress': _("In progress"),
    'completed': _("Completed"),
}


def report_filters(report_type):
    """Filters the report takes into account (the others are hidden in the form and ignored)."""
    return TYPE_FILTERS.get(report_type) or CATEGORY_FILTERS[report_category(report_type)]


def report_category(report_type):
    for prefix, category in CATEGORY_PREFIXES.items():
        if str(report_type).startswith(prefix):
            return category
    return ReportCategory.FINANCIAL


def grouped_report_choices():
    """[(category label, [(code, label), ...]), ...] for a grouped drop-down list."""
    groups = {category: [] for category in ReportCategory}
    for code, label in ReportType.choices:
        groups[report_category(code)].append((code, label))
    return [(category.label, choices) for category, choices in groups.items()]


@dataclass
class ReportParameters:
    report_type: str = ReportType.SUMMARY
    title: str = ''
    project: object = None
    funding: object = None
    year: int = None
    introduction: str = ''
    recipient_mention: str = ''
    signatory: str = ''
    locality: object = None  # AdministrativeLevel (region ... village)
    sector: str = ''
    subproject_type: str = ''
    designation: str = ''  # 'Subproject' (sub-projects) or 'Infrastructure' (every structure)
    component: object = None  # subprojects.Component (with its sub-components)
    projects: list = field(default_factory=list)  # several projects (with `project`, the project of a template)
    include_children: bool = False  # each project counts with its child projects (COSO -> FA-COSO, FA2-COSO)
    waves: list = field(default_factory=list)  # process_manager.Wave
    status: str = ''  # 'not_started', 'in_progress' or 'completed' (current status of the structure)

    def chosen_projects(self):
        chosen = ([self.project] if self.project else []) + list(self.projects)
        return list({project.pk: project for project in chosen}.values())

    def project_ids(self):
        """Ids of the projects chosen (with their child projects when asked); [] = every project."""
        ids = [project.pk for project in self.chosen_projects()]
        if ids and self.include_children:
            from subprojects.models import Project
            frontier = list(ids)
            while frontier:
                frontier = [pk for pk in Project.objects.filter(parent_id__in=frontier).values_list('pk', flat=True)
                            if pk not in ids]
                ids += frontier
        return ids

    def wave_ids(self):
        return [wave.pk for wave in self.waves]

    def applies(self, name):
        return name in report_filters(self.report_type)

    @property
    def category(self):
        return report_category(self.report_type)

    @classmethod
    def from_template(cls, template):
        return cls(report_type=template.report_type, title=template.title, project=template.project,
                   funding=template.funding, year=template.year, introduction=template.introduction or '',
                   recipient_mention=template.recipient_mention or '', signatory=template.signatory or '')

    def scope(self):
        filters = report_filters(self.report_type)
        criteria = []
        projects = self.chosen_projects()
        if projects and 'project' in filters:
            names = ', '.join(sorted(str(project) for project in projects))
            criteria.append((gettext("Projects: {value}") if len(projects) > 1 else gettext("Project: {value}")).format(
                value=names) + (' ' + gettext("(with their child projects)") if self.include_children else ''))
        if self.waves and 'wave' in filters:
            criteria.append(gettext("Waves: {value}").format(value=', '.join(str(wave.number) for wave in self.waves)))
        if self.status and 'status' in filters:
            criteria.append(gettext("Status: {value}").format(value=STATUSES.get(self.status, self.status)))
        if self.component and 'component' in filters:
            criteria.append(gettext("Component: {value}").format(value=self.component))
        if self.funding and 'funding' in filters:
            criteria.append(gettext("Credit/Grant: {value}").format(value=self.funding))
        if self.locality and 'locality' in filters:
            criteria.append(f"{gettext(self.locality.type)} {self.locality.name}")
        if self.sector and 'sector' in filters:
            criteria.append(gettext("Sector: {value}").format(value=self.sector))
        if self.subproject_type and 'subproject_type' in filters:
            criteria.append(gettext("Type: {value}").format(value=self.subproject_type))
        if self.designation and 'designation' in filters:
            criteria.append(gettext("Sub-projects") if self.designation == 'Subproject' else gettext("Infrastructures"))
        if self.year and 'year' in filters:
            criteria.append(gettext("Year: {value}").format(value=self.year))
        return " · ".join(str(c) for c in criteria) or gettext("All projects")

    def display_title(self):
        return str(self.title or dict(ReportType.choices)[self.report_type])


def amount(value):
    return f"{(value or 0):,.0f}".replace(',', ' ')


def percent(value):
    return f"{(value or 0) * 100:.1f} %".replace('.', ',')


def _dashboard_context(p):
    from financial.views_dashboard import FinancialDashboardView

    from django.http import QueryDict

    view = FinancialDashboardView()
    params = QueryDict(mutable=True)
    params.setlist('project', [str(pk) for pk in p.project_ids()])
    params['funding'] = str(p.funding.pk) if p.funding else ''
    params['year'] = str(p.year) if p.year else ''
    view.request = SimpleNamespace(GET=params)
    view.kwargs = {}
    return view.get_context_data()


def _section(title, headers, rows, numeric=(), widths=None):
    """A generic table, rendered the same way in PDF and Excel. `numeric` = indexes
    of the amount columns (right-aligned, numbers in Excel); `widths` = relative widths of the
    columns in the PDF (default: a wider first column, the others equal)."""
    return {'title': str(title), 'headers': [str(h) for h in headers], 'rows': rows, 'numeric': set(numeric),
            'widths': widths}


def compute(p):
    """Report data, independent of the output format: {'kpis': [(label, value)], 'sections': [_section(...)]}."""
    if p.category != ReportCategory.FINANCIAL:
        from reports.operational_reports import compute as operational_compute
        return operational_compute(p)
    return financial_compute(p)


def located_accounts(p):
    """Accounts of the report's locality: their administrative level, or the canton / villages of their CVD, is in it."""
    from administrativelevels.functions_gallery import level_scope
    from financial.models import Account

    scope = level_scope(p.locality)
    levels = set(scope.villages) | set(scope.cantons) | {p.locality.pk}
    return Account.objects.filter(Q(administrative_level_id__in=_levels_under(p.locality)) | Q(cvd_id__in=scope.cvd_ids)
                                  | Q(cvd__geographical_unit__canton_id__in=levels))


def _levels_under(level):
    from administrativelevels.models import AdministrativeLevel
    ids, frontier = {level.pk}, [level.pk]
    while frontier:
        frontier = [pk for pk in AdministrativeLevel.objects.filter(parent_id__in=frontier).values_list('pk', flat=True)
                    if pk not in ids]
        ids.update(frontier)
    return ids


def financial_compute(p):
    from financial.models.financial import BankTransfer, Disbursement, DisbursementRequest

    ctx = _dashboard_context(p)
    fr, dis, bt = ctx['fund_requests'], ctx['disbursements'], ctx['bank_transfers']
    kpis = [
        (gettext("Fund requests"), fr['count']),
        (gettext("Amount requested"), amount(fr['total_requested'])),
        (gettext("Amount validated"), amount(fr['total_validated'])),
        (gettext("Validation rate"), percent(fr['validation_rate'])),
        (gettext("Available on the project account"), amount(ctx['available_balance_project'])),
        (gettext("Disbursements"), dis['count']),
        (gettext("Amount disbursed"), amount(dis['total_disbursed'])),
        (gettext("Amount justified"), amount(dis['total_justified'])),
        (gettext("Justification gap"), amount(dis['justification_gap'])),
        (gettext("Bank transfers"), f"{bt['count']} / {amount(bt['total_transferred'])}"),
    ]

    funding_headers = [_("Requests"), _("Requested"), _("Validated"), _("Validation rate"), _("Disbursed"), _("Available")]

    def by_project():
        rows = []
        for r in ctx['project_breakdown']:
            if p.project_ids() and r['project'].pk not in p.project_ids():
                continue
            rows.append([r['project'].name, amount(r['total_amount']), r['count'], amount(r['total_requested']),
                         amount(r['total_validated']), percent(r['validation_rate']), amount(r['total_disbursed']),
                         amount(r['available_balance'])])
        return _section(_("Situation by IDA project"), [_("IDA project"), _("Total amount")] + funding_headers,
                        rows, numeric=range(1, 8))

    def by_funding():
        rows = []
        for r in ctx['funding_breakdown']:
            if p.funding and r['funding'].pk != p.funding.pk:
                continue
            rows.append([str(r['funding']), amount(r['funding'].initial_amount), r['count'], amount(r['total_requested']),
                         amount(r['total_validated']), percent(r['validation_rate']), amount(r['total_disbursed']),
                         amount(r['available_balance'])])
        return _section(_("Situation by credit / grant"), [_("Credit / Grant"), _("Initial amount")] + funding_headers,
                        rows, numeric=range(1, 8))

    def balances():
        accounts = set(located_accounts(p).values_list('pk', flat=True)) if p.locality else None
        rows = [[r['account'].name if hasattr(r['account'], 'name') else str(r['account']),
                 r['account'].get_account_type_display(), amount(r['total_received']), amount(r['total_sent']),
                 amount(r['returned_to_sender']), amount(r['available_balance'])] for r in ctx['account_balances']
                if accounts is None or r['account'].pk in accounts]
        return _section(_("Account balances"), [_("Account"), _("Type"), _("Received"), _("Sent"),
                                                _("Returned to sender"), _("Available")], rows, numeric=range(2, 6))

    def requests_qs():
        qs = DisbursementRequest.objects.select_related('project', 'funding').prefetch_related('validations', 'disbursement_set')
        if p.project_ids():
            qs = qs.filter(project_id__in=p.project_ids())
        if p.funding:
            qs = qs.filter(funding=p.funding)
        if p.year:
            qs = qs.filter(requested_date__year=p.year)
        return qs.order_by('requested_date')

    def fund_requests():
        rows = [[f"{r.requested_date:%d/%m/%Y}", str(r.project), str(r.funding or '-'), amount(r.amount_requested),
                 amount(r.amount_validated), amount(r.total_disbursed), r.get_status_display()] for r in requests_qs()]
        return _section(_("List of fund requests"), [_("Date"), _("Project"), _("Credit / Grant"), _("Requested"),
                                                     _("Validated"), _("Disbursed"), _("Status")], rows, numeric=(3, 4, 5))

    def disbursements():
        qs = (Disbursement.objects.filter(disbursement_request__in=requests_qs())
              .select_related('disbursement_request__project', 'disbursement_request__funding').order_by('disbursement_date'))
        rows = [[f"{d.disbursement_date:%d/%m/%Y}", str(d.project), str(d.funding or '-'), amount(d.amount_disbursed),
                 amount(d.justified_amount), amount(d.justification_gap), d.get_justification_status_display()] for d in qs]
        return _section(_("List of disbursements"), [_("Date"), _("Project"), _("Credit / Grant"), _("Disbursed"),
                                                     _("Justified"), _("Gap"), _("Justification")], rows, numeric=(3, 4, 5))

    def transfers():
        qs = BankTransfer.objects.select_related('sender', 'recipient').order_by('transfer_date')
        if p.locality:  # transfers sent or received by an account of the locality
            accounts = located_accounts(p)
            qs = qs.filter(Q(sender__in=accounts) | Q(recipient__in=accounts))
        if p.year:
            qs = qs.filter(transfer_date__year=p.year)
        rows = [[f"{t.transfer_date:%d/%m/%Y}" if t.transfer_date else '-', str(t.sender or '-'), str(t.recipient or '-'),
                 t.get_level_display() or '-', t.get_direction_display(), amount(t.amount_transferred), t.motif or '']
                for t in qs]
        return _section(_("List of bank transfers"), [_("Date"), _("Sender"), _("Recipient"), _("Level"), _("Direction"),
                                                      _("Amount"), _("Motif")], rows, numeric=(5,))

    builders = {
        ReportType.SUMMARY: [by_project, by_funding, balances],
        ReportType.BY_PROJECT: [by_project],
        ReportType.BY_FUNDING: [by_funding],
        ReportType.FUND_REQUESTS: [fund_requests],
        ReportType.DISBURSEMENTS: [disbursements],
        ReportType.BANK_TRANSFERS: [transfers],
        ReportType.ACCOUNT_BALANCES: [balances],
    }
    return {'kpis': kpis, 'sections': [build() for build in builders[p.report_type]]}


# --------------------------------------------------------------------------- PDF
def _kpi_table(kpis, width, cell, green):
    """Key figures, 5 per row: a row of labels above a row of values (bold)."""
    from reportlab.lib import colors
    from reportlab.platypus import Paragraph, Table, TableStyle

    rows = []
    for start in range(0, len(kpis), 5):
        chunk = list(kpis[start:start + 5])
        chunk += [('', '')] * (5 - len(chunk))
        rows.append([Paragraph(escape(str(label)), cell) for label, _v in chunk])
        rows.append([str(v) for _l, v in chunk])
    style = [('TEXTCOLOR', (0, 0), (-1, -1), colors.HexColor(GREY)), ('BOX', (0, 0), (-1, -1), 0.5, green),
             ('VALIGN', (0, 0), (-1, -1), 'TOP')]
    for value_row in range(1, len(rows), 2):
        style += [('FONTNAME', (0, value_row), (-1, value_row), 'Helvetica-Bold'),
                  ('FONTSIZE', (0, value_row), (-1, value_row), 10),
                  ('TEXTCOLOR', (0, value_row), (-1, value_row), colors.black),
                  ('BOTTOMPADDING', (0, value_row), (-1, value_row), 8)]
    table = Table(rows, colWidths=[width / 5] * 5)
    table.setStyle(TableStyle(style))
    return table


def pdf_page_callbacks():
    """onFirstPage / onLaterPages drawing the COSO/MFB letterhead: header (logos) on the first page only,
    footer band (address) and page number on every page."""
    from reportlab.lib import colors
    from reportlab.lib.units import cm
    from reportlab.lib.utils import ImageReader

    top, bottom = letterhead_parts()
    top = ImageReader(top) if top else None
    bottom = ImageReader(bottom) if bottom else None

    def page_decoration(canvas, doc, first_page):
        canvas.saveState()
        width, height = doc.pagesize
        if first_page and top:
            canvas.drawImage(top, 0, height * (1 - LETTERHEAD_TOP_SHARE), width=width, height=height * LETTERHEAD_TOP_SHARE)
        if bottom:
            canvas.drawImage(bottom, 0, 0, width=width, height=height * LETTERHEAD_BOTTOM_SHARE)
        canvas.setFont('Helvetica', 8)
        canvas.setFillColor(colors.HexColor(GREY))
        canvas.drawRightString(width - 1.8 * cm, height - (4.6 if first_page else 1.0) * cm,
                               gettext("Page {page}").format(page=doc.page))
        canvas.restoreState()

    return (lambda c, d: page_decoration(c, d, True)), (lambda c, d: page_decoration(c, d, False))


def pdf(p):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    data = compute(p)
    buffer = BytesIO()
    green = colors.HexColor(GREEN)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle('t', parent=styles['Title'], textColor=green, fontSize=15, spaceAfter=2)
    subtitle = ParagraphStyle('st', parent=styles['Normal'], textColor=colors.HexColor(GREY), fontSize=9, alignment=1)
    h2 = ParagraphStyle('h2', parent=styles['Heading2'], textColor=green, fontSize=11, spaceBefore=10, spaceAfter=4)
    normal = ParagraphStyle('n', parent=styles['Normal'], fontSize=8.5)
    cell = ParagraphStyle('c', parent=styles['Normal'], fontSize=7.5, leading=9, textColor=colors.black)
    head_cell = ParagraphStyle('hc', parent=cell, textColor=colors.white, fontName='Helvetica-Bold')

    # Small top margin on every page; the first page adds a spacer below its letterhead header.
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm, topMargin=1.5 * cm,
                            bottomMargin=3.4 * cm, title=p.display_title(), author="COSO")
    width = A4[0] - 3.6 * cm
    # Every text goes through escape(): Paragraph parses its text as markup (a name with "&" or "<" breaks it).
    elements = [Paragraph(escape(p.display_title()), title_style),
                Paragraph(escape(gettext("{scope} — situation as of {now:%d/%m/%Y %H:%M}").format(
                    scope=p.scope(), now=timezone.localtime())), subtitle), Spacer(1, 6)]
    if p.recipient_mention:
        elements.insert(0, Paragraph(escape(p.recipient_mention), ParagraphStyle('m', parent=normal, alignment=2)))
    if p.introduction:
        elements += [Paragraph(escape(p.introduction).replace('\n', '<br/>'), normal), Spacer(1, 4)]

    kpis = data['kpis']
    if kpis:
        elements.append(Paragraph(gettext("Key figures"), h2))
        elements.append(_kpi_table(kpis, width, cell, green))

    for section in data['sections']:
        elements.append(Paragraph(escape(f"{section['title']} ({len(section['rows'])})"), h2))
        if not section['rows']:
            elements.append(Paragraph(gettext("No data for this selection."), normal))
            continue
        columns = len(section['headers'])
        if section.get('widths'):
            col_widths = [width * w / sum(section['widths']) for w in section['widths']]
        else:
            first = width * (0.26 if columns > 6 else 0.3)
            col_widths = [first] + [(width - first) / (columns - 1)] * (columns - 1)
        lines = [[Paragraph(escape(h), head_cell) for h in section['headers']]]
        for row in section['rows']:
            lines.append([str(v) if i in section['numeric'] else Paragraph(escape(str(v)), cell) for i, v in enumerate(row)])
        table = Table(lines, colWidths=col_widths, repeatRows=1)
        style = [
            ('BACKGROUND', (0, 0), (-1, 0), green), ('FONTSIZE', (0, 1), (-1, -1), 7.5),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor(SOFT_GREEN)]),
            ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#C9D6CE')), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ]
        style += [('ALIGN', (i, 1), (i, -1), 'RIGHT') for i in section['numeric']]
        table.setStyle(TableStyle(style))
        elements.append(table)

    if p.signatory:
        elements += [Spacer(1, 16), Paragraph(escape(p.signatory), ParagraphStyle('s', parent=normal, alignment=2))]
    elements.insert(0, Spacer(1, 3.7 * cm))
    on_first_page, on_later_pages = pdf_page_callbacks()
    doc.build(elements, onFirstPage=on_first_page, onLaterPages=on_later_pages)
    return buffer.getvalue()


# ------------------------------------------------------------------------- Excel
def excel(p):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    data = compute(p)
    workbook = Workbook()
    header_font, header_fill = Font(bold=True, color='FFFFFF'), PatternFill('solid', fgColor=GREEN.lstrip('#'))

    def sheet_title(ws, text):
        ws.append([text])
        ws['A1'].font = Font(bold=True, size=13, color=GREEN.lstrip('#'))
        ws.append([gettext("{scope} — situation as of {now:%d/%m/%Y %H:%M}").format(scope=p.scope(), now=timezone.localtime())])
        ws.append([])

    def to_number(value):
        try:
            return float(str(value).replace(' ', '').replace(',', '.').replace('%', ''))
        except ValueError:
            return value

    ws = workbook.active
    ws.title = gettext("Key figures")[:31]
    sheet_title(ws, p.display_title())
    for label, value in data['kpis']:
        ws.append([label, value])
    ws.column_dimensions['A'].width, ws.column_dimensions['B'].width = 40, 28

    for section in data['sections']:
        # Excel forbids : \ / ? * [ ] in sheet names and limits them to 31 characters.
        name = re.sub(r'[:\\/?*\[\]]', '-', section['title'])[:31]
        ws = workbook.create_sheet(name)
        sheet_title(ws, section['title'])
        ws.append(section['headers'])
        for c in ws[ws.max_row]:
            c.font, c.fill, c.alignment = header_font, header_fill, Alignment(wrap_text=True, vertical='center')
        for row in section['rows']:
            ws.append([to_number(v) if i in section['numeric'] else v for i, v in enumerate(row)])
            for i in section['numeric']:
                ws.cell(row=ws.max_row, column=i + 1).number_format = '#,##0.0' if '%' in str(row[i]) else '#,##0'
        for index in range(len(section['headers'])):
            ws.column_dimensions[chr(65 + index)].width = 38 if index == 0 else 18

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()

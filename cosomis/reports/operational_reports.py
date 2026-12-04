"""Operational reports: sub-projects and infrastructures, administrative levels, procurement and facilitators.

Same output as the financial reports ({'kpis': [(label, value)], 'sections': [_section(...)]}), so the PDF,
Word and Excel renderers of reports.financial_reports / reports.word_report are shared.

Sub-projects and infrastructures are counted as on the dashboard (dashboard.views_summary):
- a sub-project is a row designated "Subproject"; its row is also its main structure;
- an infrastructure (structure) is any row with number_of_infrastructures = 1: the sub-project's own row and its
  "Infrastructure" rows (linked by link_to_subproject, same joint_subproject_number);
- a sub-project's state is read on its row: completed, not started ("Identifié"), otherwise in progress; an
  infrastructure is completed, in progress, otherwise not started;
- amounts add up every row (each row carries its own); the beneficiaries of an "Infrastructure" row are a copy of
  its sub-project's, so they are counted once per sub-project;
- in the lists, an "Infrastructure" row is named by its type of structure (its title is the sub-project's title).
The sub-projects of a locality are those located in one of its villages, crossing one of them, belonging to one of
its cantons or CVDs (administrativelevels.functions_profile); structures that will no longer be built are left out.
"""
from collections import Counter, defaultdict
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from administrativelevels.functions_profile import one_row_per_subproject, subproject_key
from cosomis.constants import STRUCTURE_COMPLETED_STATUS, STRUCTURE_IN_PROGRESS_STATUS, STRUCTURE_NOT_START_STATUS
from reports.financial_reports import ReportType as T, _section, amount, percent, report_filters

SUBPROJECT = 'Subproject'
INFRASTRUCTURE = 'Infrastructure'
NOT_SPECIFIED = '-'

SUBPROJECT_FIELDS = (
    'id', 'number', 'full_title_of_approved_subproject', 'subproject_type_designation', 'subproject_sector',
    'type_of_subproject', 'number_of_infrastructures', 'joint_subproject_number', 'link_to_subproject_id',
    'link_to_subproject__number', 'link_to_subproject__full_title_of_approved_subproject',
    'current_status_of_the_site', 'current_level_of_physical_realization_of_the_work_percent',
    'estimated_cost', 'contract_amount_work_companies', 'exact_amount_spent', 'total_contract_amount_paid',
    'contract_number_of_work_companies', 'name_of_the_awarded_company_works_companies',
    'date_signature_contract_work_companies', 'name_of_company_awarded_efme', 'contract_companies_amount_for_efme',
    'amount_of_the_contract_for_construction_supervisors', 'amount_of_the_controllers_contract_in_SES',
    'amount_of_the_facilitator_contract', 'launch_date_of_the_construction_site_in_the_village',
    'expected_end_date_of_the_contract', 'work_completion_date', 'date_of_provisional_acceptance_of_work_contracts',
    'direct_beneficiaries_men', 'direct_beneficiaries_women', 'indirect_beneficiaries_men',
    'indirect_beneficiaries_women', 'location_subproject_realized_id', 'location_subproject_realized__name',
    'location_subproject_realized__parent__name', 'location_subproject_realized__parent__parent__name',
    'canton__name', 'canton__parent__name',
)
LEVEL_FIELDS = ('id', 'name', 'type', 'parent_id', 'cvd_id', 'geographical_unit_id', 'area_status', 'frontalier', 'rural')
BENEFICIARY_FIELDS = ('direct_beneficiaries_men', 'direct_beneficiaries_women', 'indirect_beneficiaries_men',
                      'indirect_beneficiaries_women')
COMPLETED, IN_PROGRESS, NOT_STARTED = 'completed', 'in_progress', 'not_started'


# -- Common helpers -----------------------------------------------------------------------------------------------
def _date(value):
    return f"{value:%d/%m/%Y}" if value else ''


def _yes_no(value):
    return _("Yes") if value else _("No")


def _number(value):
    return f"{value:,}".replace(',', ' ') if value else '0'


def _project_ids(p):
    """Projects chosen (several, with their child projects when asked); [] = every project."""
    return p.project_ids()


def _all_project_ids(p):
    from subprojects.models import Project
    return _project_ids(p) or list(Project.objects.values_list('pk', flat=True))


def _locality_scope(p):
    if not p.locality:
        return None
    from administrativelevels.functions_gallery import level_scope
    return level_scope(p.locality)


def designation_q(designation):
    """Filter of the "Sub-projects / infrastructures" choice: the sub-projects ("Subproject" rows) or every
    structure (number_of_infrastructures = 1, the sub-projects' own rows included), as on the dashboard."""
    if designation == SUBPROJECT:
        return Q(subproject_type_designation_id=SUBPROJECT)
    if designation == INFRASTRUCTURE:
        return Q(number_of_infrastructures=1)
    return Q()


STATUS_VALUES = {
    'not_started': STRUCTURE_NOT_START_STATUS,
    'in_progress': STRUCTURE_IN_PROGRESS_STATUS,
    'completed': STRUCTURE_COMPLETED_STATUS,
}


def subprojects_of(p):
    """Active sub-projects and infrastructures of the report's selection (project, locality and, when the
    category of report takes them, sector, type of structure and designation)."""
    from administrativelevels.functions_profile import subprojects_queryset
    from subprojects.models import Subproject

    project_ids = _project_ids(p)
    scope = _locality_scope(p)
    if scope is not None:
        queryset = subprojects_queryset(project_ids, list(scope.villages), scope.cantons, scope.cvd_ids)
    else:
        queryset = Subproject.objects.filter(pk__in=Subproject.objects.get_actifs(project_ids).values('pk'))
    filters = report_filters(p.report_type)
    if p.component and 'component' in filters:  # with its sub-components
        queryset = queryset.filter(component_id__in=p.component.self_and_descendant_ids)
    if p.waves and 'wave' in filters:  # structures in the levels of the waves, for the projects of the report
        from process_manager.wave_filters import filter_subprojects, wave_scope
        queryset = filter_subprojects(queryset, wave_scope(wave_ids=p.wave_ids(), project_ids=project_ids))
    if p.status and 'status' in filters:
        queryset = queryset.filter(current_status_of_the_site__in=STATUS_VALUES[p.status])
    if p.sector and 'sector' in filters:
        queryset = queryset.filter(subproject_sector_id=p.sector)
    if p.subproject_type and 'subproject_type' in filters:
        queryset = queryset.filter(type_of_subproject_id=p.subproject_type)
    if p.designation and 'designation' in filters:
        queryset = queryset.filter(designation_q(p.designation))
    return queryset


def _subproject_rows(p):
    """Rows of the selection; the "Infrastructure" rows right after their sub-project."""
    rows = list(subprojects_of(p).values(*SUBPROJECT_FIELDS))
    for r in rows:
        r['village'] = r['location_subproject_realized__name'] or ''
        r['canton'] = r['location_subproject_realized__parent__name'] or r['canton__name'] or ''
        r['commune'] = r['location_subproject_realized__parent__parent__name'] or r['canton__parent__name'] or ''
        r['is_subproject'] = r['subproject_type_designation'] == SUBPROJECT
        r['is_structure'] = r['number_of_infrastructures'] == 1
        r['subproject_key'] = subproject_key(r)  # the sub-project the row belongs to
    heads = {}
    for r in sorted(rows, key=lambda r: not r['is_subproject']):
        heads.setdefault(r['subproject_key'], r)

    def order(r):
        head = heads[r['subproject_key']]
        return (head['commune'], head['canton'], head['village'], head['subproject_sector'] or '',
                head['full_title_of_approved_subproject'] or '', str(r['subproject_key']), not r['is_subproject'],
                r['number'] if r['number'] is not None else r['id'])
    rows.sort(key=order)
    return rows


def _place(r):
    if r['village'] and r['canton']:
        return f"{r['village']} ({r['canton']})"
    return r['village'] or r['canton'] or NOT_SPECIFIED


def _code(r):
    return f"{'SP' if r['is_subproject'] else 'INF'}-{r['number'] if r['number'] is not None else r['id']}"


def _subproject_title(r):
    """Title of the sub-project the row belongs to."""
    if r['is_subproject']:
        return r['full_title_of_approved_subproject'] or ''
    return r['link_to_subproject__full_title_of_approved_subproject'] or r['full_title_of_approved_subproject'] or ''


def _structure(r):
    """Name of the structure, as on the dashboard: the title of a sub-project, the type of an infrastructure
    (followed by the number of its sub-project)."""
    if r['is_subproject']:
        return r['full_title_of_approved_subproject'] or r['type_of_subproject'] or NOT_SPECIFIED
    name = r['type_of_subproject'] or r['full_title_of_approved_subproject'] or NOT_SPECIFIED
    parent = r['link_to_subproject__number']
    return f"{name} (SP-{parent})" if parent is not None else name


def _progress(r):
    value = r['current_level_of_physical_realization_of_the_work_percent']
    return f"{value:.0f} %" if value is not None else NOT_SPECIFIED


def _beneficiary_rows(rows):
    """One row per sub-project for the beneficiaries (an "Infrastructure" row repeats its sub-project's)."""
    return one_row_per_subproject(rows)


def _beneficiaries(r):
    return sum(r[f] or 0 for f in BENEFICIARY_FIELDS)


def _average_progress(rows):
    values = [r['current_level_of_physical_realization_of_the_work_percent'] for r in rows
              if r['current_level_of_physical_realization_of_the_work_percent'] is not None]
    return round(sum(values) / len(values)) if values else None


def _subproject_state(r):
    """State of a sub-project, read on its row (dashboard): completed, not started, otherwise in progress."""
    from cosomis.constants import STRUCTURE_COMPLETED_STATUS, STRUCTURE_NOT_START_STATUS
    status = r['current_status_of_the_site']
    if status in STRUCTURE_COMPLETED_STATUS:
        return COMPLETED
    if status in STRUCTURE_NOT_START_STATUS:
        return NOT_STARTED
    return IN_PROGRESS


def _structure_state(r):
    """State of an infrastructure (dashboard): completed, in progress, otherwise not started."""
    from cosomis.constants import STRUCTURE_COMPLETED_STATUS, STRUCTURE_IN_PROGRESS_STATUS
    status = r['current_status_of_the_site']
    if status in STRUCTURE_COMPLETED_STATUS:
        return COMPLETED
    if status in STRUCTURE_IN_PROGRESS_STATUS:
        return IN_PROGRESS
    return NOT_STARTED


def _is_late(r, today):
    return (r['expected_end_date_of_the_contract'] is not None and r['expected_end_date_of_the_contract'] < today
            and _structure_state(r) != COMPLETED)


def _split(rows):
    """(sub-projects, infrastructures) of `rows`; a sub-project's row is in both."""
    return [r for r in rows if r['is_subproject']], [r for r in rows if r['is_structure']]


def _percent_text(value):
    return f"{value} %" if value is not None else NOT_SPECIFIED


# -- Sub-projects and infrastructures -----------------------------------------------------------------------------
def _group_section(title, label, rows, key):
    """Sub-projects, infrastructures, amounts, beneficiaries and average progress per value of `key`."""
    groups = defaultdict(list)
    for r in rows:
        groups[key(r) or NOT_SPECIFIED].append(r)
    lines = []
    for name, items in sorted(groups.items(), key=lambda item: (-len(item[1]), item[0])):
        subprojects, structures = _split(items)
        lines.append([name, len(subprojects), len(structures),
                      amount(sum(r['estimated_cost'] or 0 for r in items)),
                      amount(sum(r['contract_amount_work_companies'] or 0 for r in items)),
                      _number(sum(_beneficiaries(r) for r in _beneficiary_rows(items))),
                      _percent_text(_average_progress(structures))])
    return _section(title, [label, _("Sub-projects"), _("Infrastructures"), _("Estimated cost"), _("Contract amount"),
                            _("Beneficiaries"), _("Average progress")], lines, numeric=range(1, 7))


def _states_section(subprojects, structures):
    """Completed / in progress / not started, for the sub-projects and for the infrastructures (dashboard cards)."""
    states = ((COMPLETED, _("Completed")), (IN_PROGRESS, _("In progress")), (NOT_STARTED, _("Not started")))
    by_subproject = Counter(_subproject_state(r) for r in subprojects)
    by_structure = Counter(_structure_state(r) for r in structures)
    lines = [[label, by_subproject[state], percent(by_subproject[state] / len(subprojects) if subprojects else 0),
              by_structure[state], percent(by_structure[state] / len(structures) if structures else 0)]
             for state, label in states]
    return _section(_("State of the sub-projects and infrastructures"),
                    [_("State"), _("Sub-projects"), _("Share"), _("Infrastructures"), _("Share")], lines,
                    numeric=range(1, 5))


def subprojects_summary(p):
    rows = _subproject_rows(p)
    subprojects, structures = _split(rows)
    today = timezone.localdate()
    subproject_states = Counter(_subproject_state(r) for r in subprojects)
    structure_states = Counter(_structure_state(r) for r in structures)
    kpis = [
        (_("Sub-projects"), len(subprojects)),
        (_("Infrastructures"), len(structures)),
        (_("Estimated cost"), amount(sum(r['estimated_cost'] or 0 for r in rows))),
        (_("Contract amount (works)"), amount(sum(r['contract_amount_work_companies'] or 0 for r in rows))),
        (_("Amount spent"), amount(sum(r['exact_amount_spent'] or 0 for r in rows))),
        (_("Beneficiaries"), _number(sum(_beneficiaries(r) for r in _beneficiary_rows(rows)))),
        (_("Average progress"), _percent_text(_average_progress(structures))),
        (_("Sub-projects completed"), subproject_states[COMPLETED]),
        (_("Infrastructures completed"), structure_states[COMPLETED]),
        (_("Late"), sum(1 for r in structures if _is_late(r, today))),
        (_("Villages"), len({r['location_subproject_realized_id'] for r in rows if r['location_subproject_realized_id']})),
    ]
    sections = [
        _states_section(subprojects, structures),
        _group_section(_("By sector"), _("Sector"), rows, lambda r: r['subproject_sector']),
        _group_section(_("By status"), _("Status"), rows, lambda r: r['current_status_of_the_site']),
        _group_section(_("By type of structure"), _("Type of structure"), rows, lambda r: r['type_of_subproject']),
        _group_section(_("By commune"), _("Commune"), rows, lambda r: r['commune']),
    ]
    if p.locality:
        sections.append(_group_section(_("By canton"), _("Canton"), rows, lambda r: r['canton']))
    return {'kpis': kpis, 'sections': sections}


def subprojects_list(p):
    rows = _subproject_rows(p)
    subprojects, structures = _split(rows)
    lines = [[_subproject_title(r), _code(r), r['type_of_subproject'] or NOT_SPECIFIED, _place(r),
              r['subproject_sector'] or NOT_SPECIFIED, r['current_status_of_the_site'] or NOT_SPECIFIED, _progress(r),
              amount(r['estimated_cost']), amount(r['contract_amount_work_companies'])] for r in rows]
    kpis = [(_("Sub-projects"), len(subprojects)),
            (_("Infrastructures"), len(structures)),
            (_("Estimated cost"), amount(sum(r['estimated_cost'] or 0 for r in rows))),
            (_("Contract amount (works)"), amount(sum(r['contract_amount_work_companies'] or 0 for r in rows)))]
    return {'kpis': kpis, 'sections': [_section(
        _("List of sub-projects and infrastructures"),
        [_("Sub-project"), _("No."), _("Structure"), _("Locality"), _("Sector"), _("Status"), _("Progress"),
         _("Estimated cost"), _("Contract amount")], lines, numeric=(6, 7, 8),
        widths=(3.2, 1.1, 2.2, 1.9, 1.4, 1.5, 1.1, 1.6, 1.6))]}


def subprojects_progress(p):
    rows = _subproject_rows(p)
    subprojects, structures = _split(rows)
    today = timezone.localdate()
    headers = [_("Structure"), _("Locality"), _("Company (works)"), _("Start of works"),
               _("Expected end"), _("Completion"), _("Provisional acceptance"), _("Progress"), _("Status")]

    def line(r):
        return [f"{_code(r)} {_structure(r)}", _place(r),
                r['name_of_the_awarded_company_works_companies'] or NOT_SPECIFIED,
                _date(r['launch_date_of_the_construction_site_in_the_village']),
                _date(r['expected_end_date_of_the_contract']), _date(r['work_completion_date']),
                _date(r['date_of_provisional_acceptance_of_work_contracts']), _progress(r),
                r['current_status_of_the_site'] or NOT_SPECIFIED]

    late = [r for r in structures if _is_late(r, today)]
    states = Counter(_structure_state(r) for r in structures)
    kpis = [(_("Sub-projects"), len(subprojects)), (_("Infrastructures"), len(structures)),
            (_("Infrastructures completed"), states[COMPLETED]),
            (_("Infrastructures in progress"), states[IN_PROGRESS]),
            (_("Infrastructures not started"), states[NOT_STARTED]),
            (_("Provisional acceptances"), sum(1 for r in structures if r['date_of_provisional_acceptance_of_work_contracts'])),
            (_("Late"), len(late)), (_("Average progress"), _percent_text(_average_progress(structures)))]
    widths = (3.0, 1.8, 1.6, 1.5, 1.5, 1.5, 1.5, 1.2, 1.4)
    return {'kpis': kpis, 'sections': [
        _states_section(subprojects, structures),
        _section(_("Late works (expected end passed, not completed)"), headers, [line(r) for r in late], numeric=(7,),
                 widths=widths),
        _section(_("Progress of the works"), headers, [line(r) for r in structures], numeric=(7,), widths=widths),
    ]}


def subprojects_contracts(p):
    rows = [r for r in _subproject_rows(p) if r['name_of_the_awarded_company_works_companies']
            or r['contract_amount_work_companies'] or r['contract_companies_amount_for_efme']]
    lines = [[f"{_code(r)} {_structure(r)}",
              r['name_of_the_awarded_company_works_companies'] or NOT_SPECIFIED,
              r['contract_number_of_work_companies'] or NOT_SPECIFIED, _date(r['date_signature_contract_work_companies']),
              amount(r['contract_amount_work_companies']), r['name_of_company_awarded_efme'] or NOT_SPECIFIED,
              amount(r['contract_companies_amount_for_efme']), amount(r['total_contract_amount_paid'])] for r in rows]
    companies = defaultdict(lambda: [0, 0])
    for r in rows:
        if r['name_of_the_awarded_company_works_companies']:
            company = companies[r['name_of_the_awarded_company_works_companies'].strip()]
            company[0] += 1
            company[1] += r['contract_amount_work_companies'] or 0
    by_company = [[name, count, amount(total)]
                  for name, (count, total) in sorted(companies.items(), key=lambda item: -item[1][1])]
    kpis = [(_("Infrastructures under contract"), len(rows)),
            (_("Works companies (ET)"), amount(sum(r['contract_amount_work_companies'] or 0 for r in rows))),
            (_("Furniture and equipment (EFME)"), amount(sum(r['contract_companies_amount_for_efme'] or 0 for r in rows))),
            (_("Works supervisors (CT)"), amount(sum(r['amount_of_the_contract_for_construction_supervisors'] or 0 for r in rows))),
            (_("SES controllers (CSES)"), amount(sum(r['amount_of_the_controllers_contract_in_SES'] or 0 for r in rows))),
            (_("Facilitators"), amount(sum(r['amount_of_the_facilitator_contract'] or 0 for r in rows))),
            (_("Total amount paid"), amount(sum(r['total_contract_amount_paid'] or 0 for r in rows)))]
    return {'kpis': kpis, 'sections': [
        _section(_("By works company"), [_("Company"), _("Infrastructures"), _("Amount")], by_company, numeric=(1, 2)),
        _section(_("Works contracts"), [_("Structure"), _("Company (works)"), _("Contract no."),
                                        _("Signature"), _("Works amount"), _("Company (EFME)"), _("EFME amount"),
                                        _("Total paid")], lines, numeric=(4, 6, 7),
                 widths=(3.2, 1.8, 1.6, 1.5, 1.6, 1.8, 1.5, 1.6)),
    ]}


def subprojects_beneficiaries(p):
    # One row per sub-project: the beneficiaries of an "Infrastructure" row repeat its sub-project's.
    principal = _beneficiary_rows(_subproject_rows(p))
    totals = {f: sum(r[f] or 0 for r in principal) for f in BENEFICIARY_FIELDS}
    total = sum(totals.values())
    women = totals['direct_beneficiaries_women'] + totals['indirect_beneficiaries_women']
    kpis = [(_("Direct beneficiaries (men)"), _number(totals['direct_beneficiaries_men'])),
            (_("Direct beneficiaries (women)"), _number(totals['direct_beneficiaries_women'])),
            (_("Indirect beneficiaries (men)"), _number(totals['indirect_beneficiaries_men'])),
            (_("Indirect beneficiaries (women)"), _number(totals['indirect_beneficiaries_women'])),
            (_("Total beneficiaries"), _number(total)), (_("Share of women"), percent(women / total if total else 0))]

    def by(title, label, key):
        groups = defaultdict(list)
        for r in principal:
            groups[key(r) or NOT_SPECIFIED].append(r)
        lines = []
        for name, items in sorted(groups.items()):
            values = [sum(r[field] or 0 for r in items) for field in BENEFICIARY_FIELDS]
            lines.append([name, len(items)] + [_number(v) for v in values] + [_number(sum(values))])
        return _section(title, [label, _("Sub-projects"), _("Direct men"), _("Direct women"), _("Indirect men"),
                                _("Indirect women"), _("Total")], lines, numeric=range(1, 7))

    return {'kpis': kpis, 'sections': [by(_("By sector"), _("Sector"), lambda r: r['subproject_sector']),
                                       by(_("By commune"), _("Commune"), lambda r: r['commune'])]}


# -- Administrative levels ----------------------------------------------------------------------------------------
class Levels:
    """Every administrative level (one query), the subset of the report's locality and the ancestors of a level."""

    def __init__(self, p):
        from administrativelevels.models import AdministrativeLevel
        self.rows = {r['id']: r for r in AdministrativeLevel.objects.values(*LEVEL_FIELDS)}
        # levels of the projects of the report (every level when no project is chosen) and of its waves
        project_ids = p.project_ids()
        queryset = AdministrativeLevel.objects.all()
        if project_ids:
            queryset = queryset.filter(administrative_levels_projects__in=project_ids)
        with_waves = bool(p.waves) and p.applies('wave')
        if with_waves:
            from process_manager.wave_filters import filter_administrative_levels, wave_scope
            queryset = filter_administrative_levels(queryset, wave_scope(wave_ids=p.wave_ids(),
                                                                         project_ids=project_ids))
        allowed = set(queryset.values_list('id', flat=True)) if project_ids or with_waves else None
        if p.locality:
            children = defaultdict(list)
            for r in self.rows.values():
                children[r['parent_id']].append(r['id'])
            ids, stack = set(), [p.locality.pk]
            while stack:
                current = stack.pop()
                if current not in ids:
                    ids.add(current)
                    stack.extend(children.get(current, []))
            self.ids = ids
        else:
            self.ids = set(self.rows)
        if allowed is not None:
            self.ids &= allowed
        # True when the levels are a part of all of them (locality, projects or waves chosen)
        self.restricted = bool(p.locality) or allowed is not None
        # True when a locality or waves are chosen (the facilitators of the projects are then those covering them)
        self.narrowed = bool(p.locality) or with_waves

    def of_type(self, level_type):
        return [self.rows[i] for i in self.ids if self.rows[i]['type'] == level_type]

    def ancestor(self, row, level_type):
        current = row
        while current is not None:
            if current['type'] == level_type:
                return current
            current = self.rows.get(current['parent_id'])
        return None

    def ancestor_name(self, row, level_type):
        ancestor = self.ancestor(row, level_type)
        return ancestor['name'] if ancestor else ''


def _area_status(value):
    from administrativelevels.models import AdministrativeLevel
    try:
        return AdministrativeLevel.AreaStatus(value).label if value else NOT_SPECIFIED
    except ValueError:
        return value


def _subprojects_by_village(p):
    """{village id: number of sub-projects located in it} for the report's project."""
    counts = Counter()
    for r in subprojects_of(p).filter(subproject_type_designation_id=SUBPROJECT).values('location_subproject_realized_id'):
        counts[r['location_subproject_realized_id']] += 1
    return counts


def _scope_cvds(levels, villages, cantons, p):
    from administrativelevels.models import CVD
    queryset = CVD.objects.select_related('geographical_unit__canton', 'headquarters_village', 'bank')
    if levels.restricted:
        cvd_ids = {v['cvd_id'] for v in villages if v['cvd_id']}
        queryset = queryset.filter(pk__in=cvd_ids) | queryset.filter(geographical_unit__canton_id__in=[c['id'] for c in cantons])
    return list(queryset.distinct().order_by('geographical_unit__canton__name', 'name'))


def administrative_summary(p):
    from administrativelevels.models import AdministrativeLevel as A, GeographicalUnit
    from administrativelevels.functions_profile import allocations

    levels = Levels(p)
    villages, cantons = levels.of_type(A.VILLAGE), levels.of_type(A.CANTON)
    cvds = _scope_cvds(levels, villages, cantons, p)
    units = list(GeographicalUnit.objects.filter(canton_id__in=[c['id'] for c in cantons]).values('id', 'canton_id'))
    by_village = _subprojects_by_village(p)
    alloc = allocations(_all_project_ids(p), [c['id'] for c in cantons], [c.pk for c in cvds])
    kpis = [(_("Regions"), len(levels.of_type(A.REGION))), (_("Prefectures"), len(levels.of_type(A.PREFECTURE))),
            (_("Communes"), len(levels.of_type(A.COMMUNE))), (_("Cantons"), len(cantons)), (_("Villages"), len(villages)),
            (_("CVDs"), len(cvds)), (_("Geographical units"), len(units)),
            (_("Villages without CVD"), sum(1 for v in villages if not v['cvd_id'])),
            (_("Sub-projects"), sum(by_village[v['id']] for v in villages)),
            (_("Allocations"), amount(max(alloc['levels'], alloc['cvds'])))]

    villages_by_canton = defaultdict(list)
    for v in villages:
        canton = levels.ancestor(v, A.CANTON)
        villages_by_canton[canton['id'] if canton else None].append(v)
    cvds_by_canton = Counter(c.geographical_unit.canton_id for c in cvds if c.geographical_unit_id)
    units_by_canton = Counter(u['canton_id'] for u in units)
    lines = []
    for canton in sorted(cantons, key=lambda c: (levels.ancestor_name(c, A.COMMUNE), c['name'])):
        items = villages_by_canton.get(canton['id'], [])
        lines.append([canton['name'], levels.ancestor_name(canton, A.COMMUNE), levels.ancestor_name(canton, A.PREFECTURE),
                      len(items), sum(1 for v in items if v['cvd_id']), cvds_by_canton[canton['id']],
                      units_by_canton[canton['id']], sum(by_village[v['id']] for v in items)])
    statuses = Counter(_area_status(v['area_status']) for v in villages)
    return {'kpis': kpis, 'sections': [
        _section(_("By canton"), [_("Canton"), _("Commune"), _("Prefecture"), _("Villages"), _("Villages with CVD"),
                                  _("CVDs"), _("Geographical units"), _("Sub-projects")], lines, numeric=range(3, 8)),
        _section(_("Villages by area status"), [_("Area status"), _("Villages"), _("Share")],
                 [[name, count, percent(count / len(villages))] for name, count in statuses.most_common()],
                 numeric=(1, 2)),
    ]}


def _village_lines(levels, villages, by_village, with_cvd=True):
    from administrativelevels.models import AdministrativeLevel as A, CVD
    cvd_names = dict(CVD.objects.filter(pk__in={v['cvd_id'] for v in villages if v['cvd_id']}).values_list('pk', 'name'))
    lines = []
    for v in sorted(villages, key=lambda v: (levels.ancestor_name(v, A.COMMUNE), levels.ancestor_name(v, A.CANTON), v['name'])):
        line = [v['name'], levels.ancestor_name(v, A.CANTON), levels.ancestor_name(v, A.COMMUNE),
                levels.ancestor_name(v, A.PREFECTURE)]
        if with_cvd:
            line.append(cvd_names.get(v['cvd_id'], NOT_SPECIFIED))
        line += [_area_status(v['area_status']), _yes_no(v['frontalier']), _yes_no(v['rural']), by_village[v['id']]]
        lines.append(line)
    return lines


def administrative_villages(p, without_cvd=False):
    from administrativelevels.models import AdministrativeLevel as A
    levels = Levels(p)
    villages = levels.of_type(A.VILLAGE)
    all_count = len(villages)
    if without_cvd:
        villages = [v for v in villages if not v['cvd_id']]
    by_village = _subprojects_by_village(p)
    headers = [_("Village"), _("Canton"), _("Commune"), _("Prefecture")] + ([] if without_cvd else [_("CVD")]) + [
        _("Area status"), _("Border"), _("Rural"), _("Sub-projects")]
    kpis = [(_("Villages"), all_count), (_("Villages without CVD"), len([v for v in levels.of_type(A.VILLAGE) if not v['cvd_id']])),
            (_("Border villages"), sum(1 for v in villages if v['frontalier'])),
            (_("Villages with a sub-project"), sum(1 for v in villages if by_village[v['id']]))]
    title = _("Villages without CVD") if without_cvd else _("List of villages")
    widths = (2.0, 1.8, 1.8, 1.8) + (() if without_cvd else (1.9,)) + (1.7, 1.1, 1.1, 1.3)
    return {'kpis': kpis, 'sections': [_section(title, headers, _village_lines(levels, villages, by_village, not without_cvd),
                                                numeric=(len(headers) - 1,), widths=widths)]}


def administrative_cvds(p):
    from administrativelevels.models import AdministrativeLevel as A
    levels = Levels(p)
    villages, cantons = levels.of_type(A.VILLAGE), levels.of_type(A.CANTON)
    cvds = _scope_cvds(levels, villages, cantons, p)
    villages_by_cvd = Counter(r['cvd_id'] for r in levels.rows.values() if r['type'] == A.VILLAGE and r['cvd_id'])
    lines = []
    for c in cvds:
        unit = c.geographical_unit
        bank = (str(c.bank) if c.bank_id else _("Yes")) if c.account_number else _("No")
        lines.append([c.name, c.unique_code or '', unit.canton.name if unit and unit.canton_id else NOT_SPECIFIED,
                      unit.unique_code if unit else NOT_SPECIFIED, villages_by_cvd[c.pk],
                      c.headquarters_village.name if c.headquarters_village_id else NOT_SPECIFIED,
                      ' '.join(x for x in (c.president_name_of_the_cvd, c.president_phone_of_the_cvd) if x) or NOT_SPECIFIED,
                      ' '.join(x for x in (c.treasurer_name_of_the_cvd, c.treasurer_phone_of_the_cvd) if x) or NOT_SPECIFIED,
                      bank])
    with_account = sum(1 for c in cvds if c.account_number)
    kpis = [(_("CVDs"), len(cvds)), (_("With a bank account"), with_account),
            (_("Without a bank account"), len(cvds) - with_account),
            (_("Villages covered"), sum(villages_by_cvd[c.pk] for c in cvds))]
    return {'kpis': kpis, 'sections': [_section(
        _("List of CVDs"), [_("CVD"), _("Code"), _("Canton"), _("Geographical unit"), _("Villages"), _("Headquarters"),
                            _("President"), _("Treasurer"), _("Bank account")], lines, numeric=(4,),
        widths=(2.2, 1.5, 1.6, 1.6, 1.2, 1.8, 2.2, 2.2, 1.4))]}


# -- Procurement --------------------------------------------------------------------------------------------------
def _orders(p):
    from procurement.models import SupplyOrder
    queryset = (SupplyOrder.objects.filter(subproject__in=subprojects_of(p).values('pk'))
                .select_related('subproject').prefetch_related('lines__delivery_lines', 'deliveries'))
    if p.year:
        queryset = queryset.filter(order_date__year=p.year)
    return list(queryset.order_by('order_date', 'reference'))


def procurement_orders(p):
    from procurement.models import SupplyOrder
    S = SupplyOrder.Status
    orders = _orders(p)
    lines, statuses, total, late = [], Counter(), Decimal('0'), 0
    for o in orders:
        status = o.status
        statuses[status] += 1
        total += o.amount
        late += o.is_late
        rate = o.delivery_rate
        label = o.get_status_display() + (f" ({_('late')})" if o.is_late else '')
        lines.append([o.reference, o.subject, str(o.subproject), o.supplier, _date(o.order_date),
                      _date(o.expected_delivery_date), amount(o.amount), f"{rate} %" if rate is not None else NOT_SPECIFIED,
                      label])
    kpis = [(_("Orders"), len(orders)), (_("Amount ordered"), amount(total)), (_("Received"), statuses[S.RECEIVED]),
            (_("Delivered, awaiting reception"), statuses[S.DELIVERED]),
            (_("Partially delivered"), statuses[S.PARTIALLY_DELIVERED]), (_("Awaiting delivery"), statuses[S.ORDERED]),
            (_("Late"), late), (_("Cancelled"), statuses[S.CANCELLED])]
    return {'kpis': kpis, 'sections': [_section(
        _("List of supply orders"), [_("Reference"), _("Subject"), _("Sub-project"), _("Supplier"), _("Order date"),
                                     _("Expected delivery"), _("Amount"), _("Delivered"), _("Status")],
        lines, numeric=(6, 7), widths=(1.6, 2.4, 2.6, 1.8, 1.5, 1.5, 1.7, 1.2, 1.8))]}


def procurement_suppliers(p):
    from procurement.models import SupplyOrder
    S = SupplyOrder.Status
    suppliers = defaultdict(lambda: {'orders': 0, 'amount': Decimal('0'), 'received': 0, 'open': 0, 'late': 0, 'cancelled': 0})
    for o in _orders(p):
        s = suppliers[(o.supplier or NOT_SPECIFIED).strip()]
        status = o.status
        s['orders'] += 1
        s['amount'] += o.amount
        s['received'] += status == S.RECEIVED
        s['cancelled'] += status == S.CANCELLED
        s['open'] += status not in (S.RECEIVED, S.CANCELLED)
        s['late'] += o.is_late
    lines = [[name, s['orders'], amount(s['amount']), s['received'], s['open'], s['late'], s['cancelled']]
             for name, s in sorted(suppliers.items(), key=lambda item: -item[1]['amount'])]
    kpis = [(_("Suppliers"), len(suppliers)), (_("Orders"), sum(s['orders'] for s in suppliers.values())),
            (_("Amount ordered"), amount(sum((s['amount'] for s in suppliers.values()), Decimal('0')))),
            (_("Late"), sum(s['late'] for s in suppliers.values()))]
    return {'kpis': kpis, 'sections': [_section(
        _("Situation by supplier"), [_("Supplier"), _("Orders"), _("Amount"), _("Received"), _("In progress"), _("Late"),
                                     _("Cancelled")], lines, numeric=range(1, 7))]}


def procurement_deliveries(p):
    from procurement.models import Delivery
    deliveries = list(Delivery.objects.filter(order__in=[o.pk for o in _orders(p)])
                      .select_related('order', 'received_by').order_by('delivery_date', 'pk'))
    lines = [[d.order.reference, d.order.supplier, _date(d.delivery_date), d.delivery_note or NOT_SPECIFIED,
              _date(d.reception_date) or _("Awaiting reception"),
              (d.received_by.get_full_name() or d.received_by.username) if d.received_by_id else NOT_SPECIFIED,
              d.reservations or ''] for d in deliveries]
    received = sum(1 for d in deliveries if d.reception_date)
    kpis = [(_("Deliveries"), len(deliveries)), (_("Received"), received),
            (_("Awaiting reception"), len(deliveries) - received),
            (_("With reservations"), sum(1 for d in deliveries if (d.reservations or '').strip()))]
    return {'kpis': kpis, 'sections': [_section(
        _("Deliveries and receptions"), [_("Order"), _("Supplier"), _("Delivery date"), _("Delivery note"),
                                         _("Reception"), _("Received by"), _("Reservations")], lines,
        widths=(1.8, 2.0, 1.5, 1.6, 1.6, 1.8, 3.2))]}


# -- Facilitators -------------------------------------------------------------------------------------------------
def _facilitators(p, levels):
    """[(facilitator, set of village ids)] of the report's project(s), covering the locality when one is chosen."""
    from assignments.models import AssignAdministrativeLevelToFacilitator
    from assignments.views_facilitators import _village_ids, facilitator_ids_in_scope
    from authentication.models import Facilitator

    project_ids = _all_project_ids(p)
    facilitators = list(Facilitator.objects.using('cdd').filter(
        develop_mode=False, training_mode=False, pk__in=facilitator_ids_in_scope(project_ids)).order_by('name', 'username'))
    assigned = defaultdict(set)
    for facilitator_id, village_id in AssignAdministrativeLevelToFacilitator.objects.filter(
            project_id__in=project_ids, activated=True).values_list('facilitator_id', 'administrative_level_id'):
        if str(facilitator_id).isdigit():
            assigned[int(facilitator_id)].add(village_id)
    result = []
    for f in facilitators:
        villages = (_village_ids(f) | assigned.get(f.pk, set())) & levels.ids
        if villages or not levels.narrowed:
            result.append((f, villages))
    return result


def _sex(facilitator):
    from assignments.views_facilitators import SEXES
    return str(SEXES.get((facilitator.sex or '').strip().upper()[:1], NOT_SPECIFIED))


def _type(facilitator):
    from assignments.views_facilitators import FACILITATOR_TYPES
    return str(FACILITATOR_TYPES.get(facilitator.facilitator_type, facilitator.facilitator_type or NOT_SPECIFIED))


def facilitators_list(p):
    from administrativelevels.models import AdministrativeLevel as A
    levels = Levels(p)
    rows = _facilitators(p, levels)
    lines = []
    for f, villages in rows:
        communes = sorted({levels.ancestor_name(levels.rows[v], A.COMMUNE) for v in villages if v in levels.rows} - {''})
        lines.append([f.name or f.username, f.code, _type(f), _sex(f), f.phone or '', f.email or '',
                      _("Active") if f.active else _("Inactive"), len(villages), ', '.join(communes)])
    kpis = [(_("Facilitators"), len(rows)), (_("Active"), sum(1 for f, _v in rows if f.active)),
            (_("Villages covered"), len(set().union(*[v for _f, v in rows])) if rows else 0)]
    return {'kpis': kpis, 'sections': [_section(
        _("List of facilitators"), [_("Name"), _("Code"), _("Type"), _("Sex"), _("Phone"), _("Email"), _("Status"),
                                    _("Villages"), _("Communes")], lines, numeric=(7,),
        widths=(2.4, 1.1, 1.8, 1.1, 1.6, 2.4, 1.2, 1.1, 2.6))]}


def facilitators_summary(p):
    from administrativelevels.models import AdministrativeLevel as A
    from assignments.views_facilitators import FACILITATOR_TYPES
    levels = Levels(p)
    rows = _facilitators(p, levels)
    village_ids = {v['id'] for v in levels.of_type(A.VILLAGE)}
    covered = set().union(*[v for _f, v in rows]) & village_ids if rows else set()
    male, female = str(_("Male")), str(_("Female"))
    kpis = [(_("Facilitators"), len(rows)),
            (_("Community facilitators"), sum(1 for f, _v in rows if f.facilitator_type == 'community_facilitator')),
            (_("Technical facilitators"), sum(1 for f, _v in rows if f.facilitator_type == 'technical_facilitator')),
            (_("Active"), sum(1 for f, _v in rows if f.active)), (_("Women"), sum(1 for f, _v in rows if _sex(f) == female)),
            (_("Men"), sum(1 for f, _v in rows if _sex(f) == male)), (_("Villages covered"), len(covered)),
            (_("Villages without facilitator"), len(village_ids - covered)),
            (_("Coverage rate"), percent(len(covered) / len(village_ids) if village_ids else 0))]

    by_type = []
    for code, label in list(FACILITATOR_TYPES.items()) + [(None, _("Other"))]:
        items = [f for f, _v in rows if (f.facilitator_type == code if code else f.facilitator_type not in FACILITATOR_TYPES)]
        if items or code:
            by_type.append([str(label), len(items), sum(1 for f in items if _sex(f) == male),
                            sum(1 for f in items if _sex(f) == female), sum(1 for f in items if f.active)])

    communes = defaultdict(lambda: {'villages': set(), 'covered': set(), 'facilitators': set()})
    for v in village_ids:
        commune = levels.ancestor(levels.rows[v], A.COMMUNE)
        communes[commune['id'] if commune else None]['villages'].add(v)
    for f, villages in rows:
        for v in villages & village_ids:
            commune = levels.ancestor(levels.rows[v], A.COMMUNE)
            entry = communes[commune['id'] if commune else None]
            entry['covered'].add(v)
            entry['facilitators'].add(f.pk)
    by_commune = []
    for commune_id, entry in communes.items():
        row = levels.rows.get(commune_id)
        by_commune.append([row['name'] if row else NOT_SPECIFIED, levels.ancestor_name(row, A.PREFECTURE) if row else '',
                           len(entry['facilitators']), len(entry['villages']), len(entry['covered']),
                           percent(len(entry['covered']) / len(entry['villages']) if entry['villages'] else 0)])
    by_commune.sort(key=lambda line: (line[1], line[0]))
    return {'kpis': kpis, 'sections': [
        _section(_("By type of facilitator"), [_("Type"), _("Facilitators"), _("Men"), _("Women"), _("Active")], by_type,
                 numeric=range(1, 5)),
        _section(_("Coverage by commune"), [_("Commune"), _("Prefecture"), _("Facilitators"), _("Villages"),
                                            _("Villages covered"), _("Coverage rate")], by_commune, numeric=range(2, 6)),
    ]}


def subprojects_photos(p, with_component_1_2=False):
    """Photos and coordinates of the structures: same figures as the Excel export
    /subprojects/export/excel-insufficient/ (subprojects.export.images_status), for the project and component chosen.
    `with_component_1_2` (report SP_PHOTOS_ALL): component 1.2 is kept, and the project counts with its child projects
    (COSO with FA-COSO and FA2-COSO)."""
    from dataclasses import replace
    from subprojects.export.images_status import images_status, detail_row

    if with_component_1_2:  # this report always takes the child projects (COSO with FA-COSO and FA2-COSO)
        p = replace(p, include_children=True)
    data = images_status(component=p.component, with_component_1_2=with_component_1_2, project_ids=_project_ids(p),
                         within=subprojects_of(p))
    labels = {
        "Total": _("Structures"),
        "Nombre d'ouvrages achevés": _("Completed structures"),
        "Nombre d'ouvrages en cours": _("Structures in progress"),
        "Nombre d'ouvrages achevés sans 3 images": _("Completed without 3 photos"),
        "Nombre d'ouvrages achevés avec 3 images": _("Completed with 3 photos"),
        "Nombre d'ouvrages en cours sans images": _("In progress without photos"),
        "Nombre d'ouvrages en cours avec images": _("In progress with photos"),
    }
    kpis = [(labels[label], value) for label, value in data['summary']]
    kpis.append((_("Completed without coordinates"), len(data['without_coordinates'])))
    detail_headers = [_("Region"), _("Prefecture"), _("Commune"), _("Canton"), _("Village"), _("Type of structure"),
                      _("Title"), _("Component")]
    widths = [2, 2, 2, 2, 2, 2.4, 4, 2]
    by_facilitator = [[r['name'], r['cantons'], r['completed'], r['without_photos'], percent(r['photos_rate']),
                       r['without_coordinates'], percent(r['coordinates_rate']), percent(r['global_rate'])]
                      for r in data['by_facilitator']]
    return {'kpis': kpis, 'sections': [
        _section(_("Completed structures without 3 photos"), detail_headers, list(map(detail_row, data['without_photos'])),
                 widths=widths),
        _section(_("Completed structures without coordinates"), detail_headers,
                 list(map(detail_row, data['without_coordinates'])), widths=widths),
        _section(_("Situation by technical facilitator"),
                 [_("TF"), _("Cantons"), _("Completed structures"), _("Without 3 photos"), _("With 3 photos (%)"),
                  _("Without coordinates"), _("With coordinates (%)"), _("Overall (%)")],
                 by_facilitator, numeric=range(1, 8)),
    ]}


BUILDERS = {
    T.SP_SUMMARY: subprojects_summary,
    T.SP_LIST: subprojects_list,
    T.SP_PROGRESS: subprojects_progress,
    T.SP_CONTRACTS: subprojects_contracts,
    T.SP_BENEFICIARIES: subprojects_beneficiaries,
    T.SP_PHOTOS: subprojects_photos,
    T.SP_PHOTOS_ALL: lambda p: subprojects_photos(p, with_component_1_2=True),
    T.ADM_SUMMARY: administrative_summary,
    T.ADM_VILLAGES: administrative_villages,
    T.ADM_NO_CVD: lambda p: administrative_villages(p, without_cvd=True),
    T.ADM_CVD: administrative_cvds,
    T.PROC_ORDERS: procurement_orders,
    T.PROC_SUPPLIERS: procurement_suppliers,
    T.PROC_DELIVERIES: procurement_deliveries,
    T.FAC_SUMMARY: facilitators_summary,
    T.FAC_LIST: facilitators_list,
}


def compute(p):
    return BUILDERS[p.report_type](p)

from datetime import date, datetime

from django.db.models import Case, CharField, F, OuterRef, Q, Subquery, Value, When
from django.utils.functional import Promise

from cosomis.constants import (
    STRUCTURE_COMPLETED_STATUS, STRUCTURE_IN_PROGRESS_STATUS, STRUCTURE_NOT_START_STATUS,
    NOT_APPROVED_BY_CORA_RANKING, IN_PROGRESS_RANKING, ABANDONED_RANKING, INTERRUPTED_RANKING,
    RESUME_IN_PROGRESS_RANKING, COMPLETED_RANKING, RECEPTION_TECHNICAL_RANKING, PROVISIONAL_RECEPTION_RANKING,
    FINAL_RECEPTION_RANKING,
)

# Annotation lue par tous les comptages par statut des tableaux de bord (ORM : `site_status__in`, SQL brut :
# colonne `site_status` de la sous-requête) : statut du site à la date de référence, ou le statut actuel.
SITE_STATUS = 'site_status'


def _parse_fr_date(value):
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), "%d/%m/%Y").date()
    except ValueError:
        return None


def dashboard_dates(request):
    """(start_date, end_date, reference_date) des filtres de dates. reference_date = date de la « photo » :
    la date de fin, ou aujourd'hui si seule la date de début est donnée ; None sans date."""
    start_date = _parse_fr_date(request.GET.get('start_date'))
    end_date = _parse_fr_date(request.GET.get('end_date'))
    if start_date and end_date and start_date > end_date:
        start_date, end_date = end_date, start_date
    reference_date = (end_date or date.today()) if (start_date or end_date) else None
    return start_date, end_date, reference_date


def site_status_at(reference_date):
    """Statut du site à `reference_date`, reconstitué depuis la dernière étape commencée au plus tard ce jour-là
    (même ordre que Subproject.get_subproject_steps, mêmes libellés que l'API des étapes qui tient à jour
    current_status_of_the_site). NULL si l'ouvrage n'avait encore aucune étape à cette date."""
    from subprojects.models import SubprojectStep
    rank = Subquery(SubprojectStep.objects.filter(
        subproject=OuterRef('pk'), begin__lte=reference_date,
    ).order_by('-begin', '-created_date', '-ranking').values('ranking')[:1])
    # Rangs décimaux (6.1, 10.1...) : comparaisons par intervalles, pas d'égalité sur des flottants.
    return Case(
        When(Q(rank_at_date__gte=NOT_APPROVED_BY_CORA_RANKING - 0.05, rank_at_date__lt=NOT_APPROVED_BY_CORA_RANKING + 0.05),
             then=Value('Non approuvé par le CORA')),
        When(rank_at_date__lt=IN_PROGRESS_RANKING, then=Value('Identifié')),
        When(rank_at_date__lt=ABANDONED_RANKING, then=Value('En cours')),
        When(rank_at_date__lt=INTERRUPTED_RANKING, then=Value('Abandon')),
        When(rank_at_date__lt=RESUME_IN_PROGRESS_RANKING - 0.05, then=Value('Arrêt')),
        When(rank_at_date__lt=COMPLETED_RANKING, then=Value('Remise en cours')),
        When(rank_at_date__lt=RECEPTION_TECHNICAL_RANKING, then=Value('Achevé')),
        When(rank_at_date__lt=PROVISIONAL_RECEPTION_RANKING, then=Value('Réception technique')),
        # 13 Réception provisoire et 14 Remise à la communauté : « Réception provisoire » (comme l'API des étapes).
        When(rank_at_date__lt=FINAL_RECEPTION_RANKING, then=Value('Réception provisoire')),
        When(rank_at_date__gte=FINAL_RECEPTION_RANKING, then=Value('Réception définitive')),
        default=Value(None), output_field=CharField(),
    ), rank


def annotate_site_status(subprojects, reference_date):
    """`subprojects` annoté de `site_status` : statut à `reference_date`, ou statut actuel sans date."""
    if reference_date is None:
        return subprojects.annotate(**{SITE_STATUS: F('current_status_of_the_site')})
    status, rank = site_status_at(reference_date)
    return subprojects.annotate(rank_at_date=rank).annotate(**{SITE_STATUS: status})


def filter_dashboard_subprojects(subprojects, request):
    """`subprojects` filtered by the subproject filters of the dashboards in the
    query string: status (id_subproject_step[]), dates (start_date, end_date,
    dd/mm/yyyy), component, sector, type of structure and works type. The
    "show for all projects" choice (all_projects[]) is applied by
    Subproject.objects.get_objects_by_general_filtre().

    Dates : « situation à la date de fin ».
    - date de fin (seule ou avec la date de début) : chaque ouvrage prend son statut à cette date (dernière étape
      commencée au plus tard ce jour-là) ; les ouvrages sans aucune étape à cette date (pas encore existants) sont
      écartés ;
    - date de début : écarte les ouvrages déjà achevés avant elle ; avec le statut « Achevé », donne donc les
      ouvrages achevés pendant la période ; seule, la situation est celle d'aujourd'hui ;
    - sans date : statut actuel (current_status_of_the_site), comme avant.
    Le statut retenu est l'annotation `site_status`, lue aussi par tous les comptages par statut."""
    from subprojects.models import SubprojectStep
    from subprojects.models import Component

    def get_list(name):
        return [elt for elt in request.GET.getlist(name) if elt]

    subproject_sectors = get_list('id_subproject_sectors[]')
    subproject_types = get_list('id_subproject_types[]')
    works_type_of_subprojects = get_list('id_works_type_of_subproject[]')
    subproject_steps = get_list('id_subproject_step[]')
    components_names = get_list('id_components[]')
    start_date, end_date, reference_date = dashboard_dates(request)

    subprojects = annotate_site_status(subprojects, reference_date)
    if reference_date is not None:
        subprojects = subprojects.filter(**{f'{SITE_STATUS}__isnull': False})
    if start_date:
        completed_on = Subquery(SubprojectStep.objects.filter(
            subproject=OuterRef('pk'), ranking__gte=COMPLETED_RANKING,
        ).order_by('begin').values('begin')[:1])
        subprojects = subprojects.annotate(completed_on=completed_on).filter(
            Q(completed_on__isnull=True) | Q(completed_on__gte=start_date))

    if subproject_steps:
        q = Q()
        if 'not_started' in subproject_steps:
            q |= Q(**{f'{SITE_STATUS}__in': STRUCTURE_NOT_START_STATUS})
        if 'in_progress' in subproject_steps:
            q |= Q(**{f'{SITE_STATUS}__in': STRUCTURE_IN_PROGRESS_STATUS})
        if 'completed' in subproject_steps:
            q |= Q(**{f'{SITE_STATUS}__in': STRUCTURE_COMPLETED_STATUS})
        subprojects = subprojects.filter(q)

    if components_names:
        subprojects = subprojects.filter(
            component_id__in=Component.expand_names(components_names))

    if subproject_sectors:
        subprojects = subprojects.filter(subproject_sector__in=subproject_sectors)

    if subproject_types:
        subprojects = subprojects.filter(type_of_subproject__in=subproject_types)

    if works_type_of_subprojects:
        subprojects = subprojects.filter(works_type__in=works_type_of_subprojects)

    return subprojects


def sum_dict_value(d: dict, limit, pair=None,_type_data=int):
    _sum = 0
    for k, v in d.items():
        if str(k).isdigit() and v and str(v).replace('.','',1).replace(',','',1).isdigit() and k < limit:
            if str(k).isdigit() and pair == True and (k+1)%2 == 0:
                _sum += _type_data(float(v))
            elif str(k).isdigit() and pair == False and (k+1)%2 != 0:
                _sum += _type_data(float(v))
            elif pair == None:
                _sum += _type_data(float(v))
        elif not str(k).isdigit() and v and str(v).replace('.','',1).replace(',','',1).isdigit():
            _sum += _type_data(float(v))
    return _sum


def _plain_text(value):
    if isinstance(value, Promise):
        return str(value)
    if isinstance(value, tuple):
        return tuple(_plain_text(v) for v in value)
    return value


def plain_summary_tables(*tables):
    """Turn the translated (lazy) texts of summary tables ({'datas': {column:
    {row: value}}, 'values': [...], 'headers': ...}, rendered by
    components/summary_table.html) into plain strings, in place. The template
    compares every column name several times per cell and a lazy string is
    translated again at each comparison: thousands of translations per table.
    The rendered text is the same."""
    for table in tables:
        if not isinstance(table, dict):
            continue
        datas = table.get('datas')
        if isinstance(datas, dict):
            for column_values in datas.values():
                if isinstance(column_values, dict):
                    for row, value in column_values.items():
                        column_values[row] = _plain_text(value)
            table['datas'] = {_plain_text(column): column_values for column, column_values in datas.items()}
        headers = table.get('headers')
        if isinstance(headers, dict):
            table['headers'] = {key: [_plain_text(column) for column in columns] for key, columns in headers.items()}
        if 'title' in table:
            table['title'] = _plain_text(table['title'])

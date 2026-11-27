"""Filtre « Vagues » des listes, de la carte et des tableaux de bord.

Une vague couvre les niveaux administratifs qui lui sont liés pour un projet (AdministrativeLevelWave, en pratique
des cantons). Pour les vagues choisies et les projets affichés (projet courant, ou tous les projets quand « Afficher
pour tous projets » est coché) :
- un niveau administratif est retenu s'il est lié à la vague, s'il est en dessous (villages d'un canton de la
  vague) ou au-dessus (commune, préfecture, région qui contiennent un canton de la vague) ;
- un CVD, s'il est rattaché à un village couvert (village siège ou village membre) ;
- une unité géographique, si son canton ou l'un de ses villages est couvert ;
- un sous-projet / une infrastructure, si son village (ou, pour une piste, son canton) est couvert.

Paramètres de requête : `wave` (formulaires des listes) ou `wave[]` (requêtes AJAX des tableaux de bord et de la
carte). Une vague sans niveau pour les projets affichés ne donne aucun résultat.
"""
from django.db.models import Q

WAVE_PARAMS = ('wave', 'wave[]')
DEPTH = 4  # village -> canton -> commune -> préfecture -> région


def selected_wave_ids(request):
    if not hasattr(getattr(request, 'GET', None), 'getlist'):  # pas de requête, ou GET factice (dict)
        return []
    values = []
    for name in WAVE_PARAMS:
        values += request.GET.getlist(name)
    return sorted({int(value) for value in values if str(value).isdigit()})


def page_project_ids(request):
    """Projets affichés : « tous les projets » (`all_projects[]` des tableaux de bord, `include_all_projects` des
    listes) ou le projet courant ; [] = sans restriction (visiteur non connecté)."""
    session = getattr(request, 'session', None) or {}
    all_projects = [v for v in request.GET.getlist('all_projects[]') or request.GET.getlist('all_projects') if v]
    if len(all_projects) >= 2:
        return [int(v) for v in all_projects if str(v).isdigit()]
    if request.GET.get('include_all_projects') in ('1', 1) and session.get('tree_structure_projects_ids'):
        return list(session.get('tree_structure_projects_ids'))
    return [session['project_id']] if session.get('project_id') else []


def wave_level_ids(wave_ids, project_ids):
    from process_manager.models import AdministrativeLevelWave

    rows = AdministrativeLevelWave.objects.filter(wave_id__in=wave_ids)
    if project_ids:
        rows = rows.filter(project_id__in=project_ids)
    return set(rows.values_list('administrative_level_id', flat=True))


def in_or_under_q(ids, prefix=''):
    """Q des niveaux administratifs (atteints par `prefix`) égaux à l'un des `ids` ou situés en dessous."""
    path = f'{prefix}__' if prefix else ''
    query = Q(**{f'{path}id__in': ids})
    for depth in range(1, DEPTH + 1):
        query |= Q(**{f'{path}{"parent__" * depth}id__in': ids})
    return query


class WaveScope:
    def __init__(self, wave_ids, project_ids):
        self.wave_ids = list(wave_ids)
        self.project_ids = list(project_ids)
        self.level_ids = wave_level_ids(self.wave_ids, self.project_ids)

    def covered_levels(self):
        """Niveaux liés aux vagues et leurs descendants."""
        from administrativelevels.models import AdministrativeLevel
        return AdministrativeLevel.objects.filter(in_or_under_q(self.level_ids)).values('id')

    def ancestor_ids(self):
        from administrativelevels.models import AdministrativeLevel
        fields = ['parent__' * depth + 'id' for depth in range(1, DEPTH + 1)]
        ids = set()
        for row in AdministrativeLevel.objects.filter(id__in=self.level_ids).values_list(*fields):
            ids.update(value for value in row if value)
        return ids

    def administrative_levels_q(self, prefix=''):
        path = f'{prefix}__' if prefix else ''
        return in_or_under_q(self.level_ids, prefix) | Q(**{f'{path}id__in': self.ancestor_ids()})


def wave_scope(request=None, wave_ids=None, project_ids=None):
    """WaveScope des vagues choisies, ou None si aucune vague n'est choisie."""
    wave_ids = selected_wave_ids(request) if wave_ids is None else wave_ids
    if not wave_ids:
        return None
    return WaveScope(wave_ids, page_project_ids(request) if project_ids is None else project_ids)


def filter_administrative_levels(queryset, scope):
    return queryset if scope is None else queryset.filter(scope.administrative_levels_q())


def filter_villages(queryset, scope):
    """Villages couverts seulement (sans les niveaux au-dessus)."""
    return queryset if scope is None else queryset.filter(id__in=scope.covered_levels())


def filter_cvds(queryset, scope):
    if scope is None:
        return queryset
    covered = scope.covered_levels()
    from administrativelevels.models import CVD
    return queryset.filter(pk__in=CVD.objects.filter(
        Q(headquarters_village__in=covered) | Q(administrativelevel__in=covered)).values('pk'))


def filter_geographical_units(queryset, scope):
    if scope is None:
        return queryset
    covered = scope.covered_levels()
    from administrativelevels.models import GeographicalUnit
    return queryset.filter(pk__in=GeographicalUnit.objects.filter(
        Q(canton__in=covered) | Q(administrativelevel__in=covered)).values('pk'))


def filter_subprojects(queryset, scope):
    if scope is None:
        return queryset
    covered = scope.covered_levels()
    from subprojects.models import Subproject
    return queryset.filter(pk__in=Subproject.objects.filter(
        Q(location_subproject_realized__in=covered) | Q(canton__in=covered)).values('pk'))


def wave_choices(project_ids=None):
    """[(id, libellé)] des vagues qui ont des niveaux pour ces projets (toutes si aucun projet)."""
    from process_manager.models import Wave
    waves = Wave.objects.all()
    if project_ids:
        waves = waves.filter(administrativelevelwave__project_id__in=project_ids)
    return [(wave.id, str(wave)) for wave in waves.distinct().order_by('number')]


def wave_badge(request):
    """Badge « Vagues : ... » des filtres actifs d'une liste, ou None."""
    from django.utils.translation import gettext
    from process_manager.models import Wave
    ids = selected_wave_ids(request)
    if not ids:
        return None
    return {'label': gettext('Waves'),
            'value': ', '.join(str(wave) for wave in Wave.objects.filter(id__in=ids).order_by('number'))}

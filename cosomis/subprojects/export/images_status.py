"""Situation des photos et des coordonnées des ouvrages, pour un projet et une composante (ou tous).

Utilisée par l'export Excel /subprojects/export/excel-insufficient/ et par le rapport « Situation des photos et
coordonnées des ouvrages » de la page Rapports, pour que les deux donnent les mêmes chiffres.

Règles (celles de l'export d'origine) :
- ouvrages = sous-projets et infrastructures actifs ; sans composante choisie, ceux de la COMPOSANTE 1.2 (1.2a, 1.2b)
  sont écartés ; une composante choisie compte avec ses sous-composantes ;
- photo d'un ouvrage achevé : fichier (hors .pdf et .doc) dont l'étape, le nom ou la description parle d'achèvement ou
  de réception ; d'un ouvrage en cours : idem avec « en cours » ;
- un ouvrage achevé est en règle avec au moins 3 photos d'achèvement, et avec des coordonnées (latitude et longitude
  non nulles) ;
- situation par FT : ouvrages achevés situés dans les villages de stabilisation du FT (ou leur canton).

Variante « incluant 1.2 » (`with_component_1_2=True`, rapport SP_PHOTOS_ALL) : la COMPOSANTE 1.2 n'est pas écartée, et
le projet choisi compte avec ses projets fils (COSO → FA-COSO, FA2-COSO).
"""
from django.db.models import Count, Q

from cosomis.constants import (STRUCTURE_COMPLETED_ALL_STATUS, STRUCTURE_COMPLETED_STATUS,
                               STRUCTURE_IN_PROGRESS_ALL_STATUS, STRUCTURE_IN_PROGRESS_STATUS)

EXCLUDED_COMPONENT_IDS = [3, 4, 5]  # COMPOSANTE 1.2, COMPOSANTE 1.2a, COMPOSANTE 1.2b
MIN_COMPLETED_PHOTOS = 3
LOCATION_COLUMNS = ["Région", "Préfecture", "Commune", "Canton", "Village"]
DETAIL_COLUMNS = LOCATION_COLUMNS + ["Type ouvrage", "Intitulé", "Composante"]
LOCATION_ORDER = (
    "location_subproject_realized__parent__parent__parent__parent__name",
    "location_subproject_realized__parent__parent__parent__name",
    "location_subproject_realized__parent__parent__name",
    "location_subproject_realized__parent__name",
    "location_subproject_realized__name",
)
LOCATION_RELATED = ('location_subproject_realized__parent__parent__parent__parent', 'canton__parent__parent__parent',
                    'component')


def _photo_filter(statuses, all_statuses):
    query = (Q(subprojectfile__subproject_step__wording__in=statuses) | Q(subprojectfile__name__in=statuses)
             | Q(subprojectfile__description__in=statuses))
    for word in all_statuses:
        query |= (Q(subprojectfile__subproject_step__wording__icontains=word) | Q(subprojectfile__name__icontains=word)
                  | Q(subprojectfile__description__icontains=word))
    return query & ~Q(subprojectfile__url__icontains=".pdf") & ~Q(subprojectfile__url__icontains=".doc")


def project_family_ids(project):
    """Le projet et tous ses projets fils (parent → enfants, sur toute la profondeur)."""
    from subprojects.models import Project

    ids, frontier = {project.pk}, [project.pk]
    while frontier:
        frontier = [pk for pk in Project.objects.filter(parent_id__in=frontier).values_list('pk', flat=True)
                    if pk not in ids]
        ids.update(frontier)
    return sorted(ids)


def structures(project=None, component=None, with_component_1_2=False, project_ids=None, within=None):
    """Ouvrages actifs de la sélection (une ligne par ouvrage). `project_ids` remplace `project` (plusieurs projets,
    déjà élargis à leurs fils si besoin) ; `within` : ouvrages déjà filtrés (rapports : localité, vagues, secteur...)."""
    from subprojects.models import Subproject

    if within is not None:
        within = within.values('pk')
    if project_ids is None:
        project_ids = (project_family_ids(project) if with_component_1_2 else [project.pk]) if project else []
    if with_component_1_2:
        queryset = Subproject.objects.get_actifs(project_ids)
        if within is not None:
            queryset = queryset.filter(pk__in=within)
        if component is not None:
            queryset = queryset.filter(component_id__in=component.self_and_descendant_ids)
        return Subproject.objects.filter(pk__in=queryset.values('pk'))
    queryset = Subproject.objects.get_actifs(project_ids)
    if within is not None:
        queryset = queryset.filter(pk__in=within)
    if component is not None:
        component_ids = component.self_and_descendant_ids
        queryset = queryset.filter(component_id__in=component_ids)
        excluded = [pk for pk in EXCLUDED_COMPONENT_IDS if pk not in component_ids]
    else:
        excluded = EXCLUDED_COMPONENT_IDS
    queryset = queryset.exclude(component_id__in=excluded)
    return Subproject.objects.filter(pk__in=queryset.values('pk'))


def without_coordinates_q():
    return (Q(latitude__isnull=True) | Q(latitude=0) | Q(longitude__isnull=True) | Q(longitude=0))


def location_names(subproject):
    """[région, préfecture, commune, canton, village] ; une piste rurale n'a que son canton."""
    village = subproject.location_subproject_realized
    level = village.parent if village else subproject.canton
    names = [village.name if village else '']
    for _i in range(4):
        names.insert(0, level.name if level else '')
        level = level.parent if level else None
    return names


def detail_row(subproject):
    return location_names(subproject) + [subproject.type_of_subproject_id or '',
                                         subproject.full_title_of_approved_subproject or '',
                                         subproject.component.name if subproject.component else '']


def _ratio(part, total):
    return part / total if total else 0


def images_status(project=None, component=None, with_component_1_2=False, project_ids=None, within=None):
    """{'summary': [(libellé, nombre)], 'without_photos': [Subproject], 'without_coordinates': [Subproject],
    'by_facilitator': [{'name', 'cantons', 'completed', 'without_photos', 'photos_rate', 'without_coordinates',
    'coordinates_rate', 'global_rate'}]} ; les taux sont des fractions (0 à 1)."""
    from administrativelevels.models import AdministrativeLevel
    from authentication.models import Facilitator

    base = structures(project, component, with_component_1_2, project_ids, within)
    completed = base.filter(current_status_of_the_site__in=STRUCTURE_COMPLETED_STATUS)
    in_progress = base.filter(current_status_of_the_site__in=STRUCTURE_IN_PROGRESS_STATUS)
    completed_photos = completed.annotate(photo_count=Count(
        'subprojectfile', filter=_photo_filter(STRUCTURE_COMPLETED_STATUS, STRUCTURE_COMPLETED_ALL_STATUS), distinct=True))
    in_progress_photos = in_progress.annotate(photo_count=Count(
        'subprojectfile', filter=_photo_filter(STRUCTURE_IN_PROGRESS_STATUS, STRUCTURE_IN_PROGRESS_ALL_STATUS),
        distinct=True))
    without_photos = completed_photos.filter(photo_count__lt=MIN_COMPLETED_PHOTOS)
    without_coordinates = completed.filter(without_coordinates_q())

    summary = [
        ("Total", base.count()),
        ("Nombre d'ouvrages achevés", completed.count()),
        ("Nombre d'ouvrages en cours", in_progress.count()),
        ("Nombre d'ouvrages achevés sans 3 images", without_photos.count()),
        ("Nombre d'ouvrages achevés avec 3 images", completed_photos.filter(photo_count__gte=MIN_COMPLETED_PHOTOS).count()),
        ("Nombre d'ouvrages en cours sans images", in_progress_photos.filter(photo_count=0).count()),
        ("Nombre d'ouvrages en cours avec images", in_progress_photos.filter(photo_count__gt=0).count()),
    ]

    by_facilitator = []
    for facilitator in Facilitator.objects.using('cdd').filter(facilitator_type='technical_facilitator', active=True):
        ids = list(set(facilitator.stabilization_administrative_ids or []))
        in_area = (Q(location_subproject_realized__id__in=ids) | Q(location_subproject_realized__parent__id__in=ids)
                   | Q(canton__id__in=ids))
        count = completed.filter(in_area).count()
        lacking_photos = without_photos.filter(in_area).count()
        lacking_coordinates = without_coordinates.filter(in_area).count()
        by_facilitator.append({
            'name': facilitator.name,
            'cantons': len(set(AdministrativeLevel.objects.filter(id__in=ids).values_list('parent_id', flat=True))),
            'completed': count,
            'without_photos': lacking_photos,
            'photos_rate': _ratio(count - lacking_photos, count),
            'without_coordinates': lacking_coordinates,
            'coordinates_rate': _ratio(count - lacking_coordinates, count),
            'global_rate': _ratio(((count - lacking_photos) + (count - lacking_coordinates)) / 2, count),
        })

    def listed(queryset):
        return list(queryset.select_related(*LOCATION_RELATED).order_by(*LOCATION_ORDER, 'id'))

    return {'summary': summary, 'without_photos': listed(without_photos),
            'without_coordinates': listed(without_coordinates), 'by_facilitator': by_facilitator}

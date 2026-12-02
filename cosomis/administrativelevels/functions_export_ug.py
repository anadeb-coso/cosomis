"""Export des Unités géographiques (UG) avec tous leurs attributs (UG, CVD, villages) en Excel/CSV.

Une ligne par village de chaque UG. Les colonnes « Région … Unité géographique » reprennent celles du canevas
d'import des UG et CVD (functions_import_ug_cvd.TEMPLATE_HEADERS) : le fichier exporté peut être corrigé puis
réimporté. Un CVD sans village, ou une UG sans CVD ni village, donne une ligne sans village.

Périmètre : `administrative_levels_ids` (niveaux choisis et leurs descendants, du projet courant) ; un village n'est
exporté que s'il est dans ce périmètre ; une UG/un CVD sans village l'est si son canton est dans ce périmètre.

Facilitateurs (uniquement si demandé, case à cocher du modal d'export), par village :
- FC affecté : affectation active (MIS, `AssignAdministrativeLevelToFacilitator`) du village sur le projet courant ;
  s'il y en a plusieurs (données anciennes), la plus ancienne, c'est-à-dire l'affectation initiale ;
- FC / FT stabilisé : facilitateur actif (hors comptes de test et de formation) dont le champ CDD
  `stabilization_administrative_ids` contient le village. CDD ne date pas les stabilisations : quand plusieurs
  facilitateurs du même type sont stabilisés dans le village, le dernier est celui dont la fiche a été modifiée le
  plus récemment (`updated_date`), puis le plus récemment créé (id).
"""
import os
from collections import defaultdict
from datetime import datetime
from sys import platform

import pandas as pd
from django.db import connections
from django.db.models import Q

from administrativelevels.functions_facilitators import TECHNICAL, active_facilitators
from administrativelevels.functions_supervisors import SUPERVISOR_COLUMNS, supervisor_cells, village_supervisors
from administrativelevels.models import CVD, AdministrativeLevel, GeographicalUnit
from assignments.models import AssignAdministrativeLevelToFacilitator
from authentication.models import Facilitator

COLUMNS = (
    'Région', 'Id Région', 'Préfecture', 'Id Préfecture', 'Commune', 'Id Commune', 'Canton', 'Id Canton',
    'Village/Quartier', 'Id Village', 'CVD', 'Siège CVD', 'Unité géographique',
    'Id UG', 'Code UG', 'Description UG', 'Nombre de CVD de l\'UG', 'Nombre de villages de l\'UG',
    'Id CVD', 'Code CVD', 'N° CVD dans le canton', 'Village siège du CVD', 'Description CVD',
    'Banque', 'Code banque', 'Code guichet', 'N° de compte', 'RIB',
    'Nom du président du CVD', 'Tél du président du CVD', 'Nom du trésorier du CVD', 'Tél du trésorier du CVD',
    'Nom du secrétaire du CVD', 'Tél du secrétaire du CVD',
    'Village frontalier (1=oui, 0=non)', 'Localité (rural=1, urbain=0)', 'Statut de la zone', 'Latitude', 'Longitude',
    'Village sans UG renseignée (1=oui)',
) + SUPERVISOR_COLUMNS  # SZ actuellement dans le village (functions_supervisors)

# Colonnes ajoutées après « Unité géographique » quand les facilitateurs sont demandés.
FACILITATOR_COLUMNS = {
    'assigned': ('FC affecté (projet courant)', 'Contact du FC affecté', 'Adresse mail du FC affecté'),
    'community': ('FC stabilisé (dernier)', 'Contact du FC stabilisé', 'Adresse mail du FC stabilisé'),
    'technical': ('FT stabilisé (dernier)', 'Contact du FT stabilisé', 'Adresse mail du FT stabilisé'),
}


def export_columns(with_facilitators=False):
    if not with_facilitators:
        return list(COLUMNS)
    index = COLUMNS.index('Unité géographique') + 1
    extra = [column for columns in FACILITATOR_COLUMNS.values() for column in columns]
    return list(COLUMNS[:index]) + extra + list(COLUMNS[index:])


def _updated_dates(facilitator_ids):
    """{id: updated_date} (colonne CDD absente du modèle Facilitator, lue directement)."""
    if not facilitator_ids:
        return {}
    with connections['cdd'].cursor() as cursor:
        cursor.execute("SELECT id, updated_date FROM authentication_facilitator WHERE id = ANY(%s)", [list(facilitator_ids)])
        return dict(cursor.fetchall())


def village_facilitators(village_ids, project_id):
    """{village id: {'assigned': Facilitator, 'community': Facilitator, 'technical': Facilitator}} (clé absente s'il
    n'y en a pas) ; règles dans la docstring du module."""
    village_ids = set(village_ids)
    result = {village_id: {} for village_id in village_ids}
    if not village_ids:
        return result

    if project_id:
        assigns = (AssignAdministrativeLevelToFacilitator.objects
                   .filter(administrative_level_id__in=village_ids, activated=True,
                           project_id__in=project_id if isinstance(project_id, (list, tuple, set)) else [project_id])
                   .order_by('created_date', 'id').values_list('administrative_level_id', 'facilitator_id'))
        first_assign = {}
        for village_id, facilitator_id in assigns:
            if str(facilitator_id).isdigit():
                first_assign.setdefault(village_id, int(facilitator_id))
        facilitators = {f.pk: f for f in Facilitator.objects.using('cdd').filter(pk__in=set(first_assign.values()))}
        for village_id, facilitator_id in first_assign.items():
            if facilitator_id in facilitators:
                result[village_id]['assigned'] = facilitators[facilitator_id]

    candidates = []
    for facilitator in active_facilitators():
        stabilized = {int(v) for v in facilitator.stabilization_administrative_ids or [] if str(v).isdigit()} & village_ids
        if stabilized:
            candidates.append((facilitator, stabilized))
    updated = _updated_dates({f.pk for f, _ids in candidates})
    best = {}  # (village id, type) -> rang du facilitateur retenu
    for facilitator, stabilized in candidates:
        key = 'technical' if facilitator.facilitator_type == TECHNICAL else 'community'
        date = updated.get(facilitator.pk)
        rank = (date is not None, date.timestamp() if date else 0, facilitator.pk)
        for village_id in stabilized:
            if (village_id, key) not in best or rank > best[(village_id, key)]:
                best[(village_id, key)] = rank
                result[village_id][key] = facilitator
    return result


def facilitator_cells(facilitators):
    row = {}
    for key, (name_column, phone_column, email_column) in FACILITATOR_COLUMNS.items():
        facilitator = facilitators.get(key)
        row[name_column] = (facilitator.name or facilitator.username) if facilitator else None
        row[phone_column] = facilitator.phone if facilitator else None
        row[email_column] = facilitator.email if facilitator else None
    return row


def canton_path(canton):
    """[(nom, id)] région, préfecture, commune, canton (None si absent)."""
    levels = []
    level = canton
    while level is not None and len(levels) < 4:
        levels.insert(0, level)
        level = level.parent
    levels = [None] * (4 - len(levels)) + levels
    return [(lvl.name, lvl.pk) if lvl else (None, None) for lvl in levels]


def get_geographical_units_rows(administrative_levels_ids, with_facilitators=False, project_id=None):
    ids = set(administrative_levels_ids)
    villages = list(
        AdministrativeLevel.objects.filter(id__in=ids, type='Village')
        .filter(Q(geographical_unit__isnull=False) | Q(cvd__isnull=False))
        .select_related('geographical_unit', 'cvd')
    )
    unit_ids = {v.geographical_unit_id or v.cvd.geographical_unit_id for v in villages}
    units = (
        GeographicalUnit.objects.filter(Q(id__in=unit_ids) | Q(canton_id__in=ids))
        .select_related('canton__parent__parent__parent')
    )
    cvds_by_unit = defaultdict(list)
    for cvd in CVD.objects.filter(geographical_unit__in=units).select_related('bank', 'headquarters_village').order_by('name'):
        cvds_by_unit[cvd.geographical_unit_id].append(cvd)
    villages_by_unit = defaultdict(list)
    for village in villages:
        villages_by_unit[village.geographical_unit_id or village.cvd.geographical_unit_id].append(village)

    facilitators = village_facilitators([v.pk for v in villages], project_id) if with_facilitators else {}
    supervisors = village_supervisors([v.pk for v in villages])

    rows = []
    for unit in units:
        path = canton_path(unit.canton)
        unit_cvds = cvds_by_unit.get(unit.id, [])
        unit_villages = sorted(villages_by_unit.get(unit.id, []),
                               key=lambda v: ((v.cvd.name if v.cvd else ''), v.name))
        cvds_by_id = {c.id: c for c in unit_cvds}
        lines = [(v.cvd, v) for v in unit_villages]
        cvds_with_villages = {v.cvd_id for v in unit_villages}
        if unit.canton_id in ids:
            lines += [(c, None) for c in unit_cvds if c.id not in cvds_with_villages]
            if not lines:
                lines = [(None, None)]
        for cvd, village in lines:
            cvd = cvds_by_id.get(cvd.id, cvd) if cvd else None
            row = {}
            for (name, pk), (label, id_label) in zip(path, (('Région', 'Id Région'), ('Préfecture', 'Id Préfecture'),
                                                            ('Commune', 'Id Commune'), ('Canton', 'Id Canton'))):
                row[label], row[id_label] = name, pk
            row.update({
                'Village/Quartier': village.name if village else None,
                'Id Village': village.pk if village else None,
                'CVD': cvd.name if cvd else None,
                'Siège CVD': ('OUI' if cvd and cvd.headquarters_village_id == village.pk else 'NON') if village and cvd else None,
                'Unité géographique': unit.attributed_number_in_canton,
                'Id UG': unit.pk,
                'Code UG': unit.unique_code,
                'Description UG': unit.description,
                'Nombre de CVD de l\'UG': len(unit_cvds),
                'Nombre de villages de l\'UG': len(unit_villages),
                'Id CVD': cvd.pk if cvd else None,
                'Code CVD': cvd.unique_code if cvd else None,
                'N° CVD dans le canton': cvd.attributed_number_in_canton if cvd else None,
                'Village siège du CVD': cvd.headquarters_village.name if cvd and cvd.headquarters_village else None,
                'Description CVD': cvd.description if cvd else None,
                'Banque': str(cvd.bank) if cvd and cvd.bank else None,
                'Code banque': cvd.bank_code if cvd else None,
                'Code guichet': cvd.guichet_code if cvd else None,
                'N° de compte': cvd.account_number if cvd else None,
                'RIB': cvd.rib if cvd else None,
                'Nom du président du CVD': cvd.president_name_of_the_cvd if cvd else None,
                'Tél du président du CVD': cvd.president_phone_of_the_cvd if cvd else None,
                'Nom du trésorier du CVD': cvd.treasurer_name_of_the_cvd if cvd else None,
                'Tél du trésorier du CVD': cvd.treasurer_phone_of_the_cvd if cvd else None,
                'Nom du secrétaire du CVD': cvd.secretary_name_of_the_cvd if cvd else None,
                'Tél du secrétaire du CVD': cvd.secretary_phone_of_the_cvd if cvd else None,
                'Village frontalier (1=oui, 0=non)': int(village.frontalier) if village else None,
                'Localité (rural=1, urbain=0)': int(village.rural) if village else None,
                'Statut de la zone': str(village.get_area_status_display()) if village and village.area_status else None,
                'Latitude': float(village.latitude) if village and village.latitude is not None else None,
                'Longitude': float(village.longitude) if village and village.longitude is not None else None,
                'Village sans UG renseignée (1=oui)': (0 if village.geographical_unit_id else 1) if village else None,
            })
            row.update(supervisor_cells(supervisors.get(village.pk) if village else None))
            if with_facilitators:
                row.update(facilitator_cells(facilitators.get(village.pk, {}) if village else {}))
            rows.append(row)

    rows.sort(key=lambda r: (r['Région'] or '', r['Préfecture'] or '', r['Commune'] or '', r['Canton'] or '',
                             r['Unité géographique'] or 0, r['CVD'] or '', r['Village/Quartier'] or ''))
    return rows


def get_geographical_units_under_file_excel_or_csv(file_type, administrative_levels_ids, with_facilitators=False,
                                                   project_id=None) -> str:
    """Écrit le fichier dans media/<type>/geographical_units/ et renvoie son chemin relatif à MEDIA_ROOT.
    `with_facilitators` : ajoute les colonnes FC affecté / FC stabilisé / FT stabilisé (projet `project_id`)."""
    file_type = 'csv' if file_type == 'csv' else 'excel'
    frame = pd.DataFrame(get_geographical_units_rows(administrative_levels_ids, with_facilitators, project_id),
                         columns=export_columns(with_facilitators))
    folder = file_type + "/geographical_units"
    os.makedirs("media/" + folder, exist_ok=True)
    stamp = datetime.today().strftime("%Y%m%d_%H%M%S")
    if file_type == 'csv':
        file_path = folder + "/geographical_units_" + stamp + ".csv"
        frame.to_csv("media/" + file_path, index=False, encoding='utf-8-sig', sep=';')
    else:
        file_path = folder + "/geographical_units_" + stamp + ".xlsx"
        frame.to_excel("media/" + file_path, index=False, sheet_name='UG')
    return file_path.replace("/", "\\\\") if platform == "win32" else file_path

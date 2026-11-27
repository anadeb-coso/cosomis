"""SZ (superviseur) actuellement dans un village, pour les exports des niveaux administratifs, des CVD et des UG.

Un SZ est un utilisateur actif du groupe CDD « Supervisor » ; ses villages sont ceux de sa fiche de localités CDD
(table authentication_userlocalities : village_ids et additional_village_ids). Quand plusieurs SZ couvrent un même
village, le dernier est celui dont la fiche de localités a été mise à jour le plus récemment (updated_at), puis le
plus récemment créé (id de l'utilisateur).
"""
from django.contrib.auth import get_user_model
from django.db import connections

SUPERVISOR_GROUP = 'Supervisor'
SUPERVISOR_COLUMNS = ('SZ (dernier)', 'Adresse mail du SZ')

_LOCALITIES_SQL = """
    SELECT l.user_id, l.village_ids, l.additional_village_ids, l.updated_at
    FROM authentication_userlocalities l
    JOIN auth_user u ON u.id = l.user_id AND u.is_active
    JOIN auth_user_groups ug ON ug.user_id = u.id
    JOIN auth_group g ON g.id = ug.group_id AND g.name = %s
"""


def _ids(values):
    return {int(v) for v in values or [] if str(v).isdigit()}


def village_supervisors(village_ids):
    """{village id: User} du dernier SZ de chaque village (village absent s'il n'a pas de SZ)."""
    village_ids = set(village_ids)
    if not village_ids:
        return {}
    with connections['cdd'].cursor() as cursor:
        cursor.execute(_LOCALITIES_SQL, [SUPERVISOR_GROUP])
        rows = cursor.fetchall()
    best = {}  # village id -> (rang, user id)
    for user_id, villages, additional, updated_at in rows:
        if isinstance(villages, str) or isinstance(additional, str):  # jsonb lu comme texte
            import json
            villages = json.loads(villages) if isinstance(villages, str) else villages
            additional = json.loads(additional) if isinstance(additional, str) else additional
        rank = (updated_at is not None, updated_at.timestamp() if updated_at else 0, user_id)
        for village_id in (_ids(villages) | _ids(additional)) & village_ids:
            if village_id not in best or rank > best[village_id][0]:
                best[village_id] = (rank, user_id)
    users = get_user_model().objects.using('cdd').in_bulk({user_id for _rank, user_id in best.values()})
    return {village_id: users[user_id] for village_id, (_rank, user_id) in best.items() if user_id in users}


def supervisor_name(user):
    return (user.get_full_name() or user.username) if user else None


def supervisor_cells(user):
    """{colonne: valeur} des colonnes SZ d'une ligne d'export."""
    name_column, email_column = SUPERVISOR_COLUMNS
    return {name_column: supervisor_name(user), email_column: (user.email or None) if user else None}


def cvd_supervisor_cells(villages, supervisors):
    """Colonnes SZ d'une ligne par CVD : les SZ de ses villages (village siège d'abord), sans doublon."""
    users = []
    for village in villages:
        user = supervisors.get(village.pk)
        if user and user not in users:
            users.append(user)
    name_column, email_column = SUPERVISOR_COLUMNS
    return {name_column: "; ".join(supervisor_name(u) for u in users) or None,
            email_column: "; ".join(u.email for u in users if u.email) or None}

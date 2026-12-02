"""Suppression d'un niveau administratif, d'un CVD ou d'une unité géographique, avec l'aperçu de tout ce qu'elle
entraîne.

Ces modèles sont supprimés réellement (ils n'ont pas de suppression logique). L'aperçu et la suppression passent par
le collecteur de Django (`NestedObjects`, celui de l'admin) : il suit toutes les cascades, dans toutes les
applications, exactement comme le fera la suppression. Exemples de cascades peu visibles : supprimer un village
supprime le CVD dont il est le siège (et les sous-projets de ce CVD) ; supprimer un canton supprime ses villages, ses
unités géographiques et leurs CVD.

Cas particulier : les modèles à suppression logique (`SoftDeleteMixin`, ex. allocations et comptes financiers)
cachent leurs lignes déjà supprimées au collecteur ; ces lignes pointent pourtant toujours vers l'objet supprimé et
bloqueraient la suppression (clé étrangère). Elles sont donc traitées à part : supprimées réellement (CASCADE) ou
détachées (SET_NULL).
"""
from itertools import chain

from django.contrib.admin.utils import NestedObjects
from django.db import DEFAULT_DB_ALIAS, models, transaction

from administrativelevels.models import AdministrativeLevel
from cosomis.models_base import SoftDeleteMixin

SAMPLE_SIZE = 30


def _label(model, plural=True):
    return str(model._meta.verbose_name_plural if plural else model._meta.verbose_name)


def describe(instance):
    """Libellé lisible ; pour une ligne de liaison (table M2M), l'objet de l'autre côté de la liaison."""
    meta = instance._meta
    if meta.auto_created:
        return " ↔ ".join(str(getattr(instance, f.name)) for f in meta.fields if isinstance(f, models.ForeignKey))
    if isinstance(instance, AdministrativeLevel):
        parent = instance.parent
        return f"{instance.type} {instance.name}" + (f" ({parent.name})" if parent is not None else "")
    try:
        return instance.get_name() if hasattr(instance, 'get_name') else str(instance)
    except Exception:
        return f"{_label(instance.__class__, plural=False)} #{instance.pk}"


def _soft_deleted_dependents(collector):
    """Lignes déjà supprimées logiquement qui pointent vers les objets à supprimer : [(queryset, 'delete'|'detach',
    champ)]."""
    found = []
    for model, instances in collector.data.items():
        pks = [obj.pk for obj in instances]
        for rel in model._meta.related_objects:
            related_model = rel.related_model
            if rel.many_to_many or not (isinstance(related_model, type) and issubclass(related_model, SoftDeleteMixin)):
                continue
            queryset = related_model.all_objects.filter(is_deleted=True, **{f"{rel.field.name}__in": pks})
            if not queryset.exists():
                continue
            if rel.on_delete is models.CASCADE:
                found.append((queryset, 'delete', rel.field))
            elif rel.on_delete is models.SET_NULL:
                found.append((queryset, 'detach', rel.field))
            else:
                found.append((queryset, 'protect', rel.field))
    return found


def _collect(obj):
    collector = NestedObjects(using=DEFAULT_DB_ALIAS)
    collector.collect([obj])
    return collector


def _field_updates(collector):
    """[(champ, [lots d'instances])] des objets détachés (SET_NULL...), quelle que soit la version de Django :
    - Django 4.2+ : field_updates = {(champ, valeur): [lots (querysets ou listes)]} ;
    - Django 4.1 (serveur) : field_updates = {modèle: {(champ, valeur): {instances}}}.
    Lire la forme 4.2 sous Django 4.1 levait un TypeError : erreur 500 sur les pages de suppression."""
    updates = []
    for key, value in collector.field_updates.items():
        if isinstance(key, tuple):  # Django 4.2+
            updates.append((key[0], value))
        else:  # Django 4.1
            for (field, _value), instances in value.items():
                updates.append((field, [instances]))
    return updates


def deletion_preview(obj):
    """Tout ce que supprimer `obj` entraîne, pour la page de confirmation."""
    collector = _collect(obj)

    deleted, links = [], []
    for model, instances in collector.model_objs.items():
        instances = [i for i in instances if not (i.__class__ is obj.__class__ and i.pk == obj.pk)]
        if not instances:
            continue
        entry = {
            'label': _label(model),
            'count': len(instances),
            'sample': sorted(describe(i) for i in instances[:SAMPLE_SIZE * 4])[:SAMPLE_SIZE],
        }
        (links if model._meta.auto_created else deleted).append(entry)

    detached = []
    for field, batches in _field_updates(collector):
        instances = {i.pk: i for i in chain.from_iterable(batches)}
        if instances:
            detached.append({
                'label': _label(field.model),
                'field': str(field.verbose_name),
                'count': len(instances),
                'sample': sorted(describe(i) for i in list(instances.values())[:SAMPLE_SIZE * 4])[:SAMPLE_SIZE],
            })

    soft_deleted = [{
        'label': _label(queryset.model), 'field': str(field.verbose_name), 'action': action, 'count': queryset.count(),
    } for queryset, action, field in _soft_deleted_dependents(collector)]

    protected = sorted(describe(p) for p in collector.protected)

    deleted.sort(key=lambda e: -e['count'])
    return {
        'deleted': deleted,
        'deleted_total': sum(e['count'] for e in deleted),
        'links': links,
        'links_total': sum(e['count'] for e in links),
        'detached': detached,
        'detached_total': sum(e['count'] for e in detached),
        'soft_deleted': soft_deleted,
        'protected': protected,
        'can_delete': not protected and not any(e['action'] == 'protect' for e in soft_deleted),
    }


def delete_with_cascade(obj):
    """Supprime `obj` et sa cascade ; retourne le nombre d'objets supprimés par modèle (`Model.delete()`)."""
    with transaction.atomic():
        collector = _collect(obj)
        for queryset, action, field in _soft_deleted_dependents(collector):
            if action == 'delete':
                queryset._raw_delete(queryset.db)
            elif action == 'detach':
                queryset.update(**{field.name: None})
        return obj.delete()

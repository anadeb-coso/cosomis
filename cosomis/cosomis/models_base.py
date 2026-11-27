from django.db import models
from django.db.models.query import ModelIterable
from django.utils.translation import gettext_lazy as _
import datetime
import threading
from cosomis.base_functions import model_to_full_dict, format_value


class ExternalIdMixin(models.Model):
    """Reference ID (the workbook's own `ID_xxx` column value) for models covered
    by `financial/management/commands/import_disbursement_workbook.py` - lets a
    later re-import of the same workbook match and update an existing row instead
    of creating a duplicate. Stays None for a record created directly in the app
    (never backfilled from the app's own primary key)."""

    external_id = models.CharField(max_length=50, null=True, blank=True, unique=True, verbose_name=_("External ID"))

    class Meta:
        abstract = True


class SoftDeleteManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(is_deleted=False)


class SoftDeleteMixin(models.Model):
    """Replaces a real DB delete with an `is_deleted` flag, so "deleting" an object
    never destroys its BaseModel.users_involved history - the deletion itself just
    becomes one more diffed save() entry in that same history (see
    `BaseModel.users_history`), and the row + its history stay queryable via
    `all_objects` even once soft-deleted.

    `objects` (the default manager) excludes soft-deleted rows everywhere in the
    app (list pages, dropdowns, dashboards, exports, related-object lookups -
    `Meta.base_manager_name` below makes this the base manager too, so reverse-FK
    access like `parent.child_set.all()` is filtered the same way)."""

    is_deleted = models.BooleanField(default=False, verbose_name=_("Deleted"))

    objects = SoftDeleteManager()
    all_objects = models.Manager()

    class Meta:
        abstract = True
        base_manager_name = 'objects'

    def soft_delete(self, user=None):
        self.is_deleted = True
        self.save(user=user)
        for child in list(self._cascade_related_objects()):
            child.soft_delete(user=user)

    def cascade_preview(self):
        """Read-only counterpart of soft_delete()'s cascade walk: every related
        object that deleting this one would also soft-delete, recursively -
        used to list the full deletion footprint on the delete confirmation
        page before anything is actually touched."""
        collected = []
        for child in self._cascade_related_objects():
            collected.append(child)
            collected.extend(child.cascade_preview())
        return collected

    def _cascade_related_objects(self):
        """Yields the direct children a real on_delete=models.CASCADE delete
        would remove - restricted to related models that are themselves
        soft-deletable (only those can carry an is_deleted flag). Introspected
        from the FK metadata, so any new CASCADE relationship between two
        SoftDeleteMixin models (e.g. DisbursementRequest ->
        DisbursementRequestValidation/Disbursement -> SupportingDocument) is
        covered automatically, with no per-model list to maintain."""
        for related in self._meta.related_objects:
            if related.on_delete is not models.CASCADE:
                continue
            related_model = related.related_model
            if not (isinstance(related_model, type) and issubclass(related_model, SoftDeleteMixin)):
                continue
            manager = getattr(self, related.get_accessor_name(), None)
            if manager is None or not hasattr(manager, 'all'):
                continue
            yield from manager.all()

    def delete(self, using=None, keep_parents=False):
        """Any direct .delete() call (formsets, admin actions, future code)
        becomes a soft delete too, so nothing can bypass the history-preserving
        path by calling delete() instead of soft_delete(). Prefer soft_delete()
        directly when a user is available, so the action is attributed."""
        self.soft_delete()


# Create your models here.
class BaseModel(models.Model):
    created_date = models.DateTimeField(auto_now_add = True, blank=True, null=True)
    updated_date = models.DateTimeField(auto_now = True, blank=True, null=True)
    create_by_user = models.JSONField(blank=True, null=True)
    update_by_user = models.JSONField(blank=True, null=True)
    delete_by_user = models.JSONField(blank=True, null=True)
    users_involved = models.JSONField(blank=True, null=True)

    class Meta:
        abstract = True
    
    def save_and_return_object(self, user=None, force_insert=False, force_update=False, using=None, update_fields=None):
        return self.users_history(user, force_insert, force_update, using, update_fields)
    
    def save(self, force_insert=False, force_update=False, using=None, update_fields=None, user=None):
        self.users_history(user, force_insert, force_update, using, update_fields)


    
    def users_history(self, user, force_insert=False, force_update=False, using=None, update_fields=None):
        """
        Save users stories
        user_json = {
            "type": "facilitator", # or user
            "date": self.updated_date,
            "data_changed": {"attr": (old_data, new_data)},
            "data": self
        }

        """
        
        user_json = (user if type(user) is dict else model_to_full_dict(user)) if user else {'type': None}
        self_json = model_to_full_dict(self)
        
        db_data_json, diffs, users_involved = None, None, None
        if self.id:
            db_data = self.__class__.objects.get(id=self.id)
            users_involved = db_data.users_involved if db_data.users_involved else []
            db_data_json = model_to_full_dict(db_data)
            diffs = {
                field: (format_value(db_data_json[field]), format_value(self_json[field]))
                for field in db_data_json
                if field not in [
                    'users_involved', 'update_by_user', 'created_date', 'updated_date', 'create_by_user'
                ] and db_data_json[field] != self_json[field]
            }
            
        if diffs == None or diffs:
            
            if user_json.get('last_name'):
                user_json['type'] = "user"
            elif user_json.get('no_sql_user'):
                user_json['type'] = "facilitator"
            # else:
            #     user_json['type'] = "facilitator"
            
            if db_data_json:
                user_json['data_updated_date'] = datetime.datetime.now().isoformat()
                user_json['data_changed'] = diffs
            else:
                user_json['data_created_date'] = datetime.datetime.now().isoformat()
                user_json['data'] = self_json

            if not users_involved:
                users_involved = self.users_involved if self.users_involved else []
                
            if self.created_date == self.updated_date:
                self.create_by_user = user_json
                
            self.update_by_user = user_json
            
            users_involved.append(user_json)

            self.users_involved = format_value(users_involved)

            if 'is_deleted' in self_json and self_json['is_deleted']:
                self.delete_by_user = user_json
            
            super().save(force_insert, force_update, using, update_fields)
        else:
            pass
            
        return self


_m2m_history_snapshots = threading.local()


def _m2m_field_name(instance, sender):
    """Which of instance's own ManyToManyFields is backed by `sender` (the
    m2m_changed signal's through model) - lets the receiver below log the
    change under the right field name/verbose_name."""
    for field in instance._meta.many_to_many:
        if field.remote_field.through is sender:
            return field.name
    return None


def _track_m2m_history(sender, instance, action, reverse, **kwargs):
    """Makes every ManyToManyField change on every BaseModel - on any app's
    model, not just the ones that call record_m2m_change() by hand - show up
    in the "History" panel the same way a concrete field edit does.

    Needed because BaseModel.users_history() only runs from save(), and a
    ManyToManyField is never touched by save() - form.save_m2m(),
    field.set()/.add()/.remove()/.clear() all write directly to the through
    table. Connected once, at import time, on the model_base module - every
    model file imports BaseModel from here, so this always loads before any
    m2m edit can happen.

    Only the forward direction (reverse=False) is handled: every
    form.save_m2m() in this codebase (the actual source of M2M writes here)
    edits the field from its owning model, never via the reverse accessor -
    handling reverse=True too would need locating the reverse relation
    descriptor instead of instance._meta.many_to_many, for a case that does
    not occur in practice here.
    """
    if reverse or not isinstance(instance, BaseModel):
        return
    field_name = _m2m_field_name(instance, sender)
    if field_name is None:
        return

    key = (sender, instance.pk)
    if action in ('pre_add', 'pre_remove', 'pre_clear'):
        snapshots = getattr(_m2m_history_snapshots, 'data', None)
        if snapshots is None:
            snapshots = {}
            _m2m_history_snapshots.data = snapshots
        if key not in snapshots:
            snapshots[key] = list(getattr(instance, field_name).values_list('pk', flat=True))
    elif action in ('post_add', 'post_remove', 'post_clear'):
        snapshots = getattr(_m2m_history_snapshots, 'data', {})
        old_pks = snapshots.pop(key, [])
        from cosomis.middleware import get_current_user
        from cosomis.base_functions import record_m2m_change
        record_m2m_change(instance, field_name, old_pks, user=get_current_user())


models.signals.m2m_changed.connect(_track_m2m_history)


class CustomQuerySet(models.QuerySet):
    
    def get_objects_by_general_filtre(self, request, attrs, *args, **kwargs):
        # The model is known without fetching a row (this used to run first()
        # twice per call); an empty queryset stays empty once filtered, so the
        # result is the same.
        if issubclass(self._iterable_class, ModelIterable):
            model_name = self.model.__name__
        else:
            first = self.first()
            model_name = first.__class__.__name__ if first else None
        if model_name in ["Phase", "Activity", "Task"]:
            return self.get_process_manager_actifs(request, attrs, *args, **kwargs)
        elif model_name in ["AdministrativeLevel"]:
            return self.get_adl_actifs(request, attrs, *args, **kwargs)
        return self.filter()
    
    def get_adl_actifs(self, request, attrs, *args, **kwargs):
        if attrs:
            return self.filter(**attrs)
        from process_manager.wave_filters import filter_administrative_levels, wave_scope
        queryset = self.filter()
        if request and request.user and request.user.is_authenticated:
            queryset = self.filter(
                administrative_levels_projects__in=[request.session.get('project_id')]
            )
        return filter_administrative_levels(queryset, wave_scope(request))  # filtre « Vagues » (wave / wave[])
    
    def get_process_manager_actifs(self, request, attrs, *args, **kwargs):
        if attrs:
            if 'cycle_id' in attrs:
                attrs['cycles__in'] = [attrs.get('cycle_id')]
                del attrs['cycle_id']
            return self.filter(**attrs)
        elif request and request.user and request.user.is_authenticated:
            return self.filter(project_id=request.session.get('project_id'), cycles__in=[request.session.get('cycle_id')])
        return self.filter()
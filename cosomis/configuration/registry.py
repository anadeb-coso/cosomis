"""Generic framework of the "Management and settings" screens: lists with search, filters, sorting, pagination and
Excel/PDF export, creation, update, deletion and change history.

Each module is a subclass of `ManagedModel` registered with `@register` (see configuration/modules.py): model,
columns, form fields, filters, searched fields, and the lists of choices of its form."""
import datetime
from collections import OrderedDict
from decimal import Decimal

from django import forms
from django.db import models
from django.forms import modelform_factory
from django.utils import timezone
from django.utils.translation import gettext, gettext_lazy as _

REGISTRY = OrderedDict()

HISTORY_FIELDS = ('create_by_user', 'update_by_user', 'delete_by_user', 'users_involved', 'is_deleted', 'external_id',
                  'created_date', 'updated_date')


def register(cls):
    REGISTRY[cls.slug] = cls()
    return cls


class ManagedModel:
    slug = None
    model = None
    group = _("Other settings")
    icon = 'fa-list'
    description = ''
    # List columns: field names, or (label, function(object)).
    columns = ()
    # Form fields (None: every editable field except the history ones).
    fields = None
    filters = ()
    search = ()
    ordering = None
    per_page = 50
    creatable = True
    deletable = True
    # {form field: function() -> queryset} to restrict a list of choices (e.g. cantons only).
    choices = {}
    # Translated labels for models and fields without a verbose_name of their own (Django then shows the
    # technical name, which can't be translated): {field: label}, and the model names.
    labels = {}
    verbose_name = None
    verbose_name_plural = None

    # ------------------------------------------------------------------ labels
    @property
    def title(self):
        return str(self.verbose_name or self.model._meta.verbose_name).capitalize()

    @property
    def title_plural(self):
        return str(self.verbose_name_plural or self.model._meta.verbose_name_plural).capitalize()

    def label(self, name):
        if name in self.labels:
            return str(self.labels[name])
        return str(self.model._meta.get_field(name).verbose_name).capitalize()

    # -------------------------------------------------------------------- data
    def queryset(self):
        return self.model._default_manager.all()

    def effective_columns(self):
        if self.columns:
            return self.columns
        return [f.name for f in self.model._meta.fields if f.name not in HISTORY_FIELDS and f.name != 'id'][:8]

    # -------------------------------------------------------------------- form
    def form_fields(self):
        if self.fields is not None:
            return list(self.fields)
        return [f.name for f in self.model._meta.get_fields()
                if getattr(f, 'editable', False) and not f.auto_created and f.name not in HISTORY_FIELDS
                and (f.concrete or f.many_to_many)]

    def form_class(self):
        return modelform_factory(self.model, fields=self.form_fields())

    def prepare_form(self, form, instance=None):
        """Same widgets everywhere, restricted lists of choices, key names that are used locked."""
        for name, field in form.fields.items():
            if name in self.labels:
                field.label = self.labels[name]
            if name in self.choices and isinstance(field, forms.ModelChoiceField):
                queryset = self.choices[name]()
                current = getattr(instance, f'{name}_id', None) if instance is not None and not isinstance(
                    field, forms.ModelMultipleChoiceField) else None
                if current:  # the current value stays in the list
                    queryset = (queryset | field.queryset.model._default_manager.filter(pk=current)).distinct()
                field.queryset = queryset
            widget = field.widget
            if isinstance(field, forms.DateTimeField):
                field.widget = forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M')
                field.input_formats = ['%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M']
            elif isinstance(field, forms.DateField):
                field.widget = forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')
            elif isinstance(widget, forms.Textarea):
                widget.attrs.setdefault('rows', 3)
            elif isinstance(field, (forms.DecimalField, forms.FloatField)):
                widget.attrs.setdefault('step', 'any')
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs['class'] = 'form-check-input'
            elif isinstance(field.widget, (forms.ClearableFileInput, forms.FileInput)):
                field.widget.attrs['class'] = 'form-control-file'
            else:
                field.widget.attrs['class'] = f"{field.widget.attrs.get('class', '')} form-control".strip()

        # A reference list kept by its text in other tables (e.g. Subproject.subproject_sector -> SubprojectSector.name)
        # can't be renamed while it is used: the database refuses it (foreign key on the text).
        if instance is not None and instance.pk:
            for name, count in self.used_keys(instance).items():
                if name in form.fields and count:
                    form.fields[name].disabled = True
                    form.fields[name].help_text = gettext(
                        "Used by %(count)s record(s): it can't be renamed. Create a new value instead.") % {'count': count}
        return form

    def used_keys(self, instance):
        """{field: number of rows pointing to the instance by this field} for the foreign keys on a field other
        than the primary key."""
        used = {}
        for relation in self.model._meta.related_objects:
            field = getattr(relation, 'field', None)
            if relation.many_to_many or field is None:
                continue
            target = field.target_field.name
            if target == self.model._meta.pk.name:
                continue
            count = relation.related_model._base_manager.filter(**{field.name: instance}).count()
            used[target] = used.get(target, 0) + count
        return used


def _field(model, column):
    try:
        return model._meta.get_field(column)
    except Exception:
        return None


def column_label(module, column):
    if isinstance(column, tuple):
        return column[0]
    return module.label(column)


def cell(obj, column):
    """(displayed value, raw value) of a declared column."""
    if isinstance(column, tuple):
        value = column[1](obj)
        return value, value
    field = obj._meta.get_field(column)
    if field.many_to_many:
        value = ', '.join(str(o) for o in getattr(obj, column).all())
        return value, value
    value = getattr(obj, column)
    if field.choices:
        return getattr(obj, f'get_{column}_display')(), value
    if isinstance(field, models.BooleanField):
        return ((gettext('Yes') if value else gettext('No')) if value is not None else ''), value
    if value is None:
        return '', None
    if isinstance(value, (Decimal, float)):
        shown = f"{value:,.2f}".replace(',', ' ').replace('.', ',')
        return (shown[:-3] if shown.endswith(',00') else shown), value
    if isinstance(value, datetime.datetime):
        return timezone.localtime(value).strftime('%d/%m/%Y %H:%M') if timezone.is_aware(value) else value.strftime(
            '%d/%m/%Y %H:%M'), value
    if isinstance(value, datetime.date):
        return value.strftime('%d/%m/%Y'), value
    return value, value


def export_value(obj, column):
    """Excel cell: numbers and dates kept as such, the rest as text."""
    shown, raw = cell(obj, column)
    field = None if isinstance(column, tuple) else _field(obj.__class__, column)
    if field is not None and (field.choices or isinstance(field, models.BooleanField)):
        return str(shown)
    if isinstance(raw, datetime.datetime):
        return timezone.localtime(raw).replace(tzinfo=None) if timezone.is_aware(raw) else raw
    if isinstance(raw, (int, float, Decimal, datetime.date)) and not isinstance(raw, bool):
        return raw
    return '' if shown is None else str(shown)

"""Generic "Management and settings" views, driven by the modules of configuration/modules.py.
Superusers and members of the Configurator group only (configuration.access)."""
from io import BytesIO

from django import forms
from django.contrib import messages
from django.contrib.admin.utils import NestedObjects
from django.core.paginator import Paginator
from django.db import DEFAULT_DB_ALIAS, IntegrityError, models, transaction
from django.db.models import ProtectedError, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext, gettext_lazy as _

from configuration.access import configurator_required
from configuration.registry import REGISTRY, cell, column_label, export_value
from cosomis.models_base import BaseModel, SoftDeleteMixin

PDF_MAX_ROWS = 5000
EXCEL_MAX_ROWS = 50000


def _module(slug):
    from configuration import modules  # noqa: F401  (registers the modules)
    module = REGISTRY.get(slug)
    if module is None:
        raise Http404
    return module


def _next(request, default):
    url = request.POST.get('next') or request.GET.get('next')
    if url and url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()}):
        return url
    return default


def _context(**kwargs):
    return dict(active_level1='configuration', **kwargs)


@configurator_required
def home(request):
    from configuration import modules
    groups = {}
    for module in REGISTRY.values():
        groups.setdefault(str(module.group), []).append({
            'title': module.title_plural, 'icon': module.icon, 'description': module.description,
            'url': reverse('configuration:list', args=[module.slug]), 'count': module.queryset().count(),
        })
    for group, title, url_name, icon, description in modules.LINKS:
        try:
            url = reverse(url_name)
        except NoReverseMatch:
            continue
        groups.setdefault(str(group), []).append({'title': title, 'icon': icon, 'description': description, 'url': url,
                                                  'external': True})
    return render(request, 'configuration/home.html', _context(title=gettext("Management and settings"), groups=groups))


class FiltersForm(forms.Form):
    q = forms.CharField(required=False, label=_("Search"))

    def __init__(self, data, module, **kwargs):
        super().__init__(data, **kwargs)
        if not module.search:
            del self.fields['q']
        for name in module.filters:
            field = module.model._meta.get_field(name)
            label = module.label(name)
            if field.choices:
                self.fields[name] = forms.ChoiceField(choices=[('', gettext('All'))] + list(field.flatchoices),
                                                      required=False, label=label)
            elif isinstance(field, models.BooleanField):
                self.fields[name] = forms.ChoiceField(
                    choices=[('', gettext('All')), ('1', gettext('Yes')), ('0', gettext('No'))], required=False,
                    label=label)
            elif field.is_relation:
                self.fields[name] = forms.ModelChoiceField(
                    queryset=field.related_model._default_manager.all(), required=False, label=label,
                    empty_label=gettext('All'))
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control form-control-sm'


def _filter(request, module):
    queryset = module.queryset()
    form = FiltersForm(request.GET or None, module)
    if form.is_valid():
        q = form.cleaned_data.get('q')
        if q and module.search:
            condition = Q()
            for name in module.search:
                condition |= Q(**{f'{name}__icontains': q})
            queryset = queryset.filter(condition)
        for name in module.filters:
            value = form.cleaned_data.get(name)
            if value in (None, ''):
                continue
            if isinstance(module.model._meta.get_field(name), models.BooleanField):
                value = value == '1'
            queryset = queryset.filter(**{name: value})
    field_names = {f.name for f in module.model._meta.fields}
    related = [c for c in module.effective_columns() if isinstance(c, str) and c in field_names
               and module.model._meta.get_field(c).is_relation]
    if related:
        queryset = queryset.select_related(*related)
    if issubclass(module.model, BaseModel):  # the JSON history of each row is big and useless here
        queryset = queryset.defer('users_involved', 'create_by_user', 'update_by_user', 'delete_by_user')
    sort = request.GET.get('sort')
    if sort and sort.lstrip('-') in field_names:
        queryset = queryset.order_by(sort, 'pk')
    else:
        sort = None
        queryset = queryset.order_by(module.ordering, 'pk') if module.ordering else queryset.order_by('-pk')
    return form, queryset.distinct(), sort


def _filter_criteria(form):
    if not form.is_valid():
        return ''
    return ', '.join(f"{form.fields[name].label} : {value}" for name, value in form.cleaned_data.items()
                     if value not in (None, ''))


def _export_excel(module, queryset):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet(''.join(c for c in str(module.title_plural) if c not in '[]:*?/\\')[:31])
    columns = module.effective_columns()
    headers = [str(column_label(module, c)) for c in columns]
    for i, header in enumerate(headers, start=1):
        sheet.column_dimensions[get_column_letter(i)].width = max(len(header) + 4, 16)
    cells = []
    for header in headers:
        header_cell = WriteOnlyCell(sheet, value=header)
        header_cell.font = Font(bold=True)
        cells.append(header_cell)
    sheet.append(cells)
    for obj in queryset[:EXCEL_MAX_ROWS]:
        sheet.append([export_value(obj, c) for c in columns])
    buffer = BytesIO()
    workbook.save(buffer)
    response = HttpResponse(buffer.getvalue(),
                            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = f'attachment; filename="{module.slug}_{timezone.localdate():%Y%m%d}.xlsx"'
    return response


def _export_pdf(module, queryset, form):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    columns = module.effective_columns()
    styles = getSampleStyleSheet()
    text = ParagraphStyle('c', parent=styles['Normal'], fontSize=7, leading=8.5)
    header = ParagraphStyle('h', parent=text, textColor=colors.white, fontName='Helvetica-Bold')
    rows = [[Paragraph(escape(str(column_label(module, c))), header) for c in columns]]
    count = 0
    for obj in queryset[:PDF_MAX_ROWS]:
        rows.append([Paragraph(escape(str(cell(obj, c)[0] if cell(obj, c)[0] is not None else '')), text)
                     for c in columns])
        count += 1
    printed = timezone.localtime()

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont('Helvetica', 7)
        canvas.setFillColor(colors.grey)
        canvas.drawString(1.2 * cm, 0.8 * cm, gettext("COSO MIS — %(title)s — printed on %(date)s") % {
            'title': module.title_plural, 'date': printed.strftime('%d/%m/%Y %H:%M')})
        canvas.drawRightString(doc.pagesize[0] - 1.2 * cm, 0.8 * cm, gettext("Page %(page)s") % {'page': doc.page})
        canvas.restoreState()

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=1.2 * cm, rightMargin=1.2 * cm,
                            topMargin=1.2 * cm, bottomMargin=1.4 * cm, title=str(module.title_plural))
    criteria = _filter_criteria(form)
    summary = gettext("%(count)s item(s)") % {'count': count}
    if criteria:
        summary += ' — ' + criteria
    if count >= PDF_MAX_ROWS:
        summary += ' ' + gettext("(limited to the first %(count)s)") % {'count': PDF_MAX_ROWS}
    blue = colors.HexColor('#1f4e79')
    table = Table(rows, colWidths=[(landscape(A4)[0] - 2.4 * cm) / max(len(columns), 1)] * len(columns), repeatRows=1)
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), blue), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f2f6fa')]),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#c9d3dd'))]))
    doc.build([Paragraph(escape(str(module.title_plural)),
                         ParagraphStyle('t', parent=styles['Title'], textColor=blue, fontSize=14)),
               Paragraph(escape(summary), ParagraphStyle('s', parent=styles['Normal'], fontSize=8,
                                                         textColor=colors.grey)),
               Spacer(1, 6), table], onFirstPage=footer, onLaterPages=footer)
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="{module.slug}_{timezone.localdate():%Y%m%d}.pdf"'
    return response


@configurator_required
def list_view(request, slug):
    module = _module(slug)
    form, queryset, sort = _filter(request, module)
    if request.GET.get('export') == 'xlsx':
        return _export_excel(module, queryset)
    if request.GET.get('export') == 'pdf':
        return _export_pdf(module, queryset, form)
    page = Paginator(queryset, module.per_page).get_page(request.GET.get('page'))
    columns = module.effective_columns()
    field_names = {f.name for f in module.model._meta.fields}
    headers = [{'label': column_label(module, c), 'sort': c if isinstance(c, str) and c in field_names else None}
               for c in columns]
    rows = [{'object': obj, 'values': [cell(obj, c)[0] for c in columns],
             'history': issubclass(module.model, BaseModel)} for obj in page.object_list]
    params = request.GET.copy()
    for name in ('page', 'export', 'sort'):
        params.pop(name, None)
    return render(request, 'configuration/list.html', _context(
        title=module.title_plural, module=module, form=form, page=page, headers=headers, rows=rows, sort=sort,
        params=params.urlencode()))


def _save(request, module, instance=None):
    creating = instance is None
    form = module.form_class()(request.POST or None, request.FILES or None, instance=instance)
    module.prepare_form(form, instance)
    default = reverse('configuration:list', args=[module.slug])
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                obj = form.save(commit=False)
                if isinstance(obj, BaseModel):
                    obj.save(user=request.user)  # change history (users_involved)
                else:
                    obj.save()
                form.save_m2m()
        except IntegrityError:
            messages.error(request, gettext("The record could not be saved: a value is already used or still "
                                            "referenced elsewhere."))
        else:
            messages.success(request, (gettext("%(title)s created: %(object)s") if creating else
                                       gettext("%(title)s saved: %(object)s")) % {'title': module.title, 'object': obj})
            if request.POST.get('_add_another'):
                return redirect(reverse('configuration:create', args=[module.slug]))
            return redirect(_next(request, default))
    return render(request, 'configuration/form.html', _context(
        title=(gettext("New: %(title)s") if creating else gettext("Update: %(title)s")) % {
            'title': str(module.title).lower()},
        module=module, form=form, object=instance, next=_next(request, ''), cancel=_next(request, default),
        history=instance is not None and isinstance(instance, BaseModel)))


@configurator_required
def create(request, slug):
    module = _module(slug)
    if not module.creatable:
        raise Http404
    return _save(request, module)


@configurator_required
def update(request, slug, pk):
    module = _module(slug)
    return _save(request, module, get_object_or_404(module.queryset(), pk=pk))


def _deletion_preview(obj):
    """(soft delete, [(label, count)] of what goes with it, protected objects)."""
    if isinstance(obj, SoftDeleteMixin):
        counts = {}
        for child in obj.cascade_preview():
            label = str(child._meta.verbose_name_plural).capitalize()
            counts[label] = counts.get(label, 0) + 1
        return True, sorted(counts.items()), []
    collector = NestedObjects(using=DEFAULT_DB_ALIAS)
    collector.collect([obj])
    counts = [(str(model._meta.verbose_name_plural).capitalize(), len(instances))
              for model, instances in collector.model_objs.items()
              if not model._meta.auto_created and instances and not (model is obj.__class__ and len(instances) == 1)]
    return False, sorted(counts), sorted(str(p) for p in collector.protected)[:50]


@configurator_required
def delete(request, slug, pk):
    module = _module(slug)
    if not module.deletable:
        raise Http404
    obj = get_object_or_404(module.queryset(), pk=pk)
    default = reverse('configuration:list', args=[slug])
    soft, cascade, protected = _deletion_preview(obj)
    if request.method == 'POST' and not protected:
        label = str(obj)
        try:
            with transaction.atomic():
                if soft:
                    obj.soft_delete(user=request.user)
                else:
                    obj.delete()
        except (ProtectedError, IntegrityError):
            messages.error(request, gettext("Deletion impossible: “%(object)s” is still used.") % {'object': label})
        else:
            messages.success(request, gettext("Deleted: %(object)s") % {'object': label})
        next_url = _next(request, default)
        return redirect(default if f'/{pk}/' in next_url else next_url)
    return render(request, 'configuration/delete.html', _context(
        title=gettext("Confirm the deletion"), module=module, object=obj, soft=soft, cascade=cascade,
        protected=protected, next=_next(request, default)))


def _readable(model, name, value):
    """History value: label of a choice, related object by its name."""
    try:
        field = model._meta.get_field(name)
    except Exception:
        return value
    if value in (None, ''):
        return '—'
    if isinstance(value, bool):
        return gettext('Yes') if value else gettext('No')
    if field.choices:
        return dict(field.flatchoices).get(value, value)
    if field.is_relation and not field.many_to_many and field.related_model is not None:
        target = field.target_field.name
        related = field.related_model._base_manager.filter(**{target: value}).first()
        return str(related) if related is not None else value
    return value


@configurator_required
def history(request, slug, pk):
    module = _module(slug)
    if not issubclass(module.model, BaseModel):
        raise Http404
    obj = get_object_or_404(module.model._base_manager, pk=pk)
    entries = []
    for entry in reversed(obj.users_involved or []):
        if not isinstance(entry, dict):
            continue
        author = ' '.join(filter(None, (entry.get('first_name'), entry.get('last_name')))) or entry.get('email') \
            or entry.get('username') or gettext('System / data import')
        changes = []
        for name, values in (entry.get('data_changed') or {}).items():
            before, after = (list(values) + [None, None])[:2] if isinstance(values, (list, tuple)) else (None, values)
            try:
                label = module.label(name)
            except Exception:
                label = name
            changes.append({'field': label, 'before': _readable(module.model, name, before),
                            'after': _readable(module.model, name, after)})
        if 'data_changed' in entry:
            action = gettext('Deletion') if (entry.get('data_changed') or {}).get('is_deleted', [None, None])[-1] is True \
                else gettext('Update')
        else:
            action = gettext('Creation')
        entries.append({'date': (entry.get('data_updated_date') or entry.get('data_created_date') or '')[:16].replace(
            'T', ' '), 'author': author, 'action': action, 'changes': changes})
    return render(request, 'configuration/history.html', _context(
        title=gettext("History: %(object)s") % {'object': obj}, module=module, object=obj, entries=entries,
        back=_next(request, reverse('configuration:list', args=[slug]))))

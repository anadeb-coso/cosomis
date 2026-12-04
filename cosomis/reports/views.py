"""Reports page: predefined reports (financial, sub-projects and infrastructures, administrative levels,
procurement, facilitators), on-demand generator (PDF, Word or Excel), photo gallery albums (Word or PDF)
and periodic report templates sent by email."""
from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.translation import gettext, gettext_lazy as _
from django.views import generic
from django.views.decorators.http import require_POST

from administrativelevels.functions_gallery import CYCLE_FILTER_KEYS, filter_params, scope_from_params

from administrativelevels.models import AdministrativeLevel
from administrativelevels.views_gallery import GalleryView
from financial.models.funding import Funding
from reports.financial_reports import (ReportParameters, ReportType, excel, grouped_report_choices, pdf, report_category,
                                       report_filters, STATUSES)
from reports.gallery_export import (ALL, DEFAULT_LIMIT, LIMIT_CHOICES, MEETINGS, WORKS, GalleryParameters,
                                    RENDERERS as GALLERY_RENDERERS)
from reports.word_report import word
from financial.models.report_template import ReportTemplate
from reports.sending import send
from subprojects.models import Component, Project, Subproject, SubprojectSector, SubprojectType
from process_manager.models import Wave

CONTENT_TYPES = {
    'pdf': 'application/pdf',
    'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
}
RENDERERS = {'pdf': pdf, 'docx': word, 'xlsx': excel}
MANAGER_GROUPS = ('Accountant', 'Evaluator', 'Admin')


def can_manage_templates(user):
    return user.is_authenticated and (user.is_superuser or user.groups.filter(name__in=MANAGER_GROUPS).exists())


def _file_response(content, name, file_format):
    response = HttpResponse(content, content_type=CONTENT_TYPES[file_format])
    disposition = 'inline' if file_format == 'pdf' else 'attachment'
    response['Content-Disposition'] = f'{disposition}; filename="{name}.{file_format}"'
    return response


def _with_form_control(form):
    for field in form.fields.values():
        if not isinstance(field.widget, (forms.CheckboxInput, forms.CheckboxSelectMultiple)):
            field.widget.attrs['class'] = 'form-control'


GEO_KEYS = ('village', 'canton', 'commune', 'prefecture', 'region')  # finest first
# Gallery filters the album form has no field for (sector and type of structure are form fields).
ALBUM_EXTRA_FILTER_KEYS = ('works_type', 'component', 'status', 'step') + CYCLE_FILTER_KEYS + ('q',)

DESIGNATIONS = [('', _("All")), ('Subproject', _("Sub-projects")), ('Infrastructure', _("Infrastructures"))]


def _reference_choices(model):
    return [('', gettext("All"))] + list(model.choices(empty=False))


class LocalityMixin:
    """Region > prefecture > commune > canton > village lists (rendered by reports/_locality.html, filled in
    the browser): the finest level chosen is the locality of the report."""

    def add_locality_fields(self):
        for key in GEO_KEYS:
            self.fields[key] = forms.IntegerField(required=False, widget=forms.HiddenInput)

    def clean_locality(self):
        for key in GEO_KEYS:
            if self.cleaned_data.get(key):
                level = AdministrativeLevel.objects.filter(pk=self.cleaned_data[key]).first()
                if level is None:
                    raise forms.ValidationError(gettext("The locality chosen no longer exists."))
                return level
        return None


class ComponentChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, component):
        return f"{component} ({component.project})" if component.project_id else str(component)


class ReportForm(LocalityMixin, forms.Form):
    report_type = forms.ChoiceField(label=_("Report"))
    projects = forms.ModelMultipleChoiceField(Project.objects.all().order_by('name'), required=False,
                                              label=_("IDA projects"), help_text=_("None chosen: every project."))
    include_children = forms.BooleanField(required=False, label=_("Include the child projects"))
    waves = forms.ModelMultipleChoiceField(Wave.objects.all().order_by('number'), required=False, label=_("Waves"))
    status = forms.ChoiceField(required=False, label=_("Status of the structures"))
    funding = forms.ModelChoiceField(Funding.objects.all().order_by('label'), required=False, label=_("Credit / Grant"),
                                     empty_label=_("All"))
    component = ComponentChoiceField(Component.objects.select_related('project').order_by('project__name', 'name'),
                                     required=False, label=_("Component"), empty_label=_("All"))
    sector = forms.ChoiceField(required=False, label=_("Sector"))
    subproject_type = forms.ChoiceField(required=False, label=_("Type of structure"))
    designation = forms.ChoiceField(choices=DESIGNATIONS, required=False, label=_("Sub-projects / infrastructures"))
    year = forms.IntegerField(required=False, min_value=2000, max_value=2100, label=_("Year"))
    title = forms.CharField(required=False, label=_("Title (optional)"))
    format = forms.ChoiceField(choices=[('pdf', 'PDF'), ('docx', 'Word'), ('xlsx', 'Excel')], label=_("Format"))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['report_type'].choices = grouped_report_choices()
        self.fields['status'].choices = [('', gettext("All"))] + [(code, label) for code, label in STATUSES.items()]
        self.fields['sector'].choices = _reference_choices(SubprojectSector)
        self.fields['subproject_type'].choices = _reference_choices(SubprojectType)
        self.add_locality_fields()
        _with_form_control(self)
        self.fields['include_children'].widget.attrs['class'] = 'form-check-input'

    def clean(self):
        data = super().clean()
        data['locality'] = self.clean_locality()
        return data

    def parameters(self):
        d = self.cleaned_data
        return ReportParameters(report_type=d['report_type'], title=d['title'], projects=list(d['projects']),
                                include_children=d['include_children'], funding=d['funding'], year=d['year'],
                                locality=d['locality'], sector=d['sector'] or '',
                                subproject_type=d['subproject_type'] or '', designation=d['designation'] or '',
                                component=d['component'], waves=list(d['waves']), status=d['status'] or '')


class GalleryForm(forms.Form):
    """Photo album (Word / PDF). The locality can also be a CVD or a geographical unit (`cvd`, `unit`, `level`
    parameters of the Gallery page, read with scope_from_params)."""
    source = forms.ChoiceField(choices=[(ALL, _("All photos")), (WORKS, _("Infrastructures")),
                                        (MEETINGS, _("Community meetings"))], label=_("Photos"), required=False)
    project = forms.ModelChoiceField(Project.objects.all().order_by('name'), required=False, label=_("IDA project"),
                                     empty_label=_("All"))
    sector = forms.ChoiceField(required=False, label=_("Sector"))
    subproject_type = forms.ChoiceField(required=False, label=_("Type of structure"))
    designation = forms.ChoiceField(choices=DESIGNATIONS, required=False, label=_("Sub-projects / infrastructures"))
    subproject = forms.IntegerField(required=False, widget=forms.HiddenInput)
    year = forms.IntegerField(required=False, min_value=2000, max_value=2100, label=_("Year"))
    limit = forms.TypedChoiceField(choices=[(n, n) for n in LIMIT_CHOICES], coerce=int, initial=DEFAULT_LIMIT,
                                   required=False, label=_("Maximum number of photos"))
    title = forms.CharField(required=False, label=_("Title (optional)"))
    format = forms.ChoiceField(choices=[('docx', 'Word'), ('pdf', 'PDF')], label=_("Format"))

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('auto_id', 'gallery_%s')  # same page as ReportForm: distinct HTML ids, same parameter names
        super().__init__(*args, **kwargs)
        self.fields['sector'].choices = _reference_choices(SubprojectSector)
        self.fields['subproject_type'].choices = _reference_choices(SubprojectType)
        _with_form_control(self)

    def clean_subproject(self):
        pk = self.cleaned_data.get('subproject')
        if not pk:
            return None
        subproject = Subproject.objects.filter(pk=pk).first()
        if subproject is None:
            raise forms.ValidationError(gettext("The sub-project chosen no longer exists."))
        return subproject

    def parameters(self):
        d = self.cleaned_data
        return GalleryParameters(source=d['source'] or ALL, scope=scope_from_params(self.data), project=d['project'],
                                 sector=d['sector'] or '', subproject_type=d['subproject_type'] or '',
                                 designation=d['designation'] or '', subproject=d['subproject'], year=d['year'],
                                 limit=d['limit'] or DEFAULT_LIMIT, title=d['title'],
                                 # Extra filters and search of the Gallery page ("More filters"), passed on by its
                                 # Word / PDF buttons.
                                 filters=filter_params(self.data, ALBUM_EXTRA_FILTER_KEYS))


class ReportTemplateForm(forms.ModelForm):
    class Meta:
        model = ReportTemplate
        fields = ['title', 'report_type', 'project', 'funding', 'year', 'introduction', 'recipient_mention', 'signatory',
                  'periodicity', 'file_format', 'language', 'recipients', 'other_emails', 'is_active']
        widgets = {'introduction': forms.Textarea(attrs={'rows': 3}), 'other_emails': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['recipients'].queryset = get_user_model().objects.filter(is_active=True).exclude(email='').order_by(
            'first_name', 'last_name')
        self.fields['recipients'].label_from_instance = lambda u: f"{u.get_full_name() or u.username} <{u.email}>"
        _with_form_control(self)

    def clean_other_emails(self):
        value = self.cleaned_data.get('other_emails') or ''
        validator = forms.EmailField()
        for line in value.splitlines():
            if line.strip():
                validator.clean(line.strip())
        return value


def _geo_selects(params):
    """Region > ... > Village lists preset with the locality of the parameters (same as the Gallery page)."""
    scope = scope_from_params({key: params.get(key) for key in GEO_KEYS})
    return GalleryView().geo_selects(scope)


def _render_home(request, form, gallery_form):
    manager = can_manage_templates(request.user)
    groups = []
    for code, label in ReportType.choices:
        category = report_category(code)
        if not groups or groups[-1]['category'] != category:
            groups.append({'category': category, 'label': category.label, 'types': []})
        groups[-1]['types'].append((code, label))
    return render(request, 'reports/reports.html', {
        'title': gettext("Reports"),
        'active_level1': 'reports',
        'breadcrumb': [{'url': '', 'title': gettext("Reports")}],
        'form': form,
        'gallery_form': gallery_form,
        'report_geo_selects': _geo_selects(form.data if form.is_bound else {}),
        'gallery_geo_selects': _geo_selects(gallery_form.data if gallery_form.is_bound else {}),
        'type_groups': groups,
        'type_filters': {code: list(report_filters(code)) for code, _label in ReportType.choices},
        'templates': ReportTemplate.objects.prefetch_related('recipients') if manager else None,
    })


@login_required
def reports_home(request):
    form = ReportForm(request.GET or None)
    if request.GET and form.is_valid():
        d = form.cleaned_data
        content = RENDERERS[d['format']](form.parameters())
        return _file_response(content, f"rapport_{d['report_type'].lower()}_{timezone.localdate():%Y%m%d}", d['format'])
    return _render_home(request, form, GalleryForm(initial={'limit': DEFAULT_LIMIT}))


@login_required
def gallery_export(request):
    """Photo album of the selection, in Word or PDF (also linked from the Gallery page with its filters)."""
    form = GalleryForm(request.GET or None)
    if request.GET and form.is_valid():
        d = form.cleaned_data
        content = GALLERY_RENDERERS[d['format']](form.parameters())
        return _file_response(content, f"galerie_photos_{timezone.localdate():%Y%m%d}", d['format'])
    return _render_home(request, ReportForm(), form)


class TemplateManagerMixin(LoginRequiredMixin, UserPassesTestMixin):
    model = ReportTemplate
    form_class = ReportTemplateForm
    template_name = 'reports/report_template_form.html'
    success_url = reverse_lazy('rapports:home')

    def test_func(self):
        return can_manage_templates(self.request.user)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['active_level1'] = 'reports'
        ctx['breadcrumb'] = [{'url': reverse_lazy('rapports:home'), 'title': gettext("Reports")},
                             {'url': '', 'title': self.page_title}]
        ctx['title'] = self.page_title
        return ctx

    def form_valid(self, form):
        self.object = form.save(commit=False)
        self.object.save_and_return_object(self.request.user)
        form.save_m2m()
        messages.success(self.request, gettext("The report template has been saved."))
        return redirect(self.success_url)


class ReportTemplateCreateView(TemplateManagerMixin, generic.CreateView):
    page_title = _("New report template")


class ReportTemplateUpdateView(TemplateManagerMixin, generic.UpdateView):
    page_title = _("Edit report template")


def _template_or_404(request, pk):
    if not can_manage_templates(request.user):
        raise Http404
    return get_object_or_404(ReportTemplate, pk=pk)


@login_required
def preview_template(request, pk):
    template = _template_or_404(request, pk)
    file_format = request.GET.get('format') if request.GET.get('format') in RENDERERS else 'pdf'
    content = RENDERERS[file_format](ReportParameters.from_template(template))
    return _file_response(content, f"apercu_{template.pk}", file_format)


@login_required
@require_POST
def send_template(request, pk):
    template = _template_or_404(request, pk)
    try:
        count = send(template, request.user)
    except Exception as error:
        messages.error(request, gettext("Sending failed: {error}").format(error=error))
    else:
        if count:
            messages.success(request, gettext("Report sent to {count} recipient(s).").format(count=count))
        else:
            messages.warning(request, gettext("No recipient is set for this template."))
    return redirect('rapports:home')


@login_required
@require_POST
def delete_template(request, pk):
    _template_or_404(request, pk).delete()
    messages.success(request, gettext("The report template has been deleted."))
    return redirect('rapports:home')

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.widgets import FilteredSelectMultiple
from django.utils.translation import gettext_lazy as _

from administrativelevels.models import AdministrativeLevel
from process_manager.models import Wave, AdministrativeLevelWave, PeriodWave


class AdministrativeLevelChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, level):
        return f"{_(level.type)} : {level}"


class AdministrativeLevelWaveAddForm(forms.ModelForm):
    """Ajout en une fois : un Projet, une Vague et plusieurs niveaux administratifs -> une ligne
    AdministrativeLevelWave par niveau (le modèle reste un niveau par ligne, cf. unique_together)."""

    administrative_levels = AdministrativeLevelChoiceField(
        queryset=AdministrativeLevel.objects.select_related('parent').order_by('type', 'name'),
        widget=FilteredSelectMultiple(_("Administrative levels"), is_stacked=False),
        label=_("Administrative levels"),
    )

    class Meta:
        model = AdministrativeLevelWave
        fields = ['project', 'wave', 'administrative_levels', 'begin', 'end', 'description']

    def clean(self):
        cleaned_data = super().clean()
        project, wave, levels = cleaned_data.get('project'), cleaned_data.get('wave'), cleaned_data.get('administrative_levels')
        if project and wave and levels:
            existing_ids = set(AdministrativeLevelWave.objects.filter(
                project=project, wave=wave, administrative_level__in=levels
            ).values_list('administrative_level_id', flat=True))
            self.existing_levels = [level for level in levels if level.id in existing_ids]
            self.new_levels = [level for level in levels if level.id not in existing_ids]
            if not self.new_levels:
                raise forms.ValidationError(_("All the selected administrative levels are already in this wave for this project."))
        return cleaned_data

    def validate_unique(self):
        """Doublons traités dans clean() (les niveaux déjà présents sont ignorés)."""


@admin.register(AdministrativeLevelWave)
class AdministrativeLevelWaveAdmin(admin.ModelAdmin):
    list_display = ('administrative_level', 'wave', 'project', 'begin', 'end')
    list_filter = ('project', 'wave', 'administrative_level__type')
    search_fields = ('administrative_level__name', 'administrative_level__parent__name')
    list_select_related = ('administrative_level__parent', 'wave', 'project')

    def get_form(self, request, obj=None, **kwargs):
        if obj is None:  # ajout : plusieurs niveaux ; modification : une ligne, formulaire habituel
            kwargs['form'] = AdministrativeLevelWaveAddForm
        return super().get_form(request, obj, **kwargs)

    def save_model(self, request, obj, form, change):
        if change:
            return super().save_model(request, obj, form, change)
        values = {field: form.cleaned_data.get(field) for field in ('project', 'wave', 'begin', 'end', 'description')}
        created = []
        for level in form.new_levels:
            line = obj if not created else AdministrativeLevelWave(**values)
            line.administrative_level = level
            line.save(user=request.user)
            created.append(level)
        if len(created) > 1:
            messages.success(request, _("%(count)s administrative levels added to the wave: %(names)s") % {
                'count': len(created), 'names': ", ".join(str(level) for level in created)})
        if form.existing_levels:
            messages.warning(request, _("Already in this wave for this project, ignored: %(names)s") % {
                'names': ", ".join(str(level) for level in form.existing_levels)})


admin.site.register([Wave, PeriodWave])

"""Modules of "Management and settings".

- `@register` modules: settings lists without a screen of their own, managed by the generic screens.
- LINKS: settings that already have their own screens elsewhere in the application (projects, IDA categories,
  components, fundings, banks, accounts, report templates): the home page links to them instead of repeating them."""
from django.utils.translation import gettext_lazy as _

from administrativelevels.models import AdministrativeLevel
from configuration.registry import ManagedModel, register
from process_manager.models import AdministrativeLevelWave, PeriodWave, Wave
from subprojects.models import (
    Cycle, Financier, Step, SubprojectSector, SubprojectType, SubprojectTypeDesignation, SubprojectTypeRegroup, WorksType,
)

STRUCTURES = _("Structures and subprojects")
CYCLE = _("Projects and investment cycle")


def cantons():
    return AdministrativeLevel.objects.filter(type='Canton').select_related('parent')


# ======================================================== Structures and subprojects
@register
class SectorsModule(ManagedModel):
    slug, model = 'sectors', SubprojectSector
    group, icon = STRUCTURES, 'fa-th-large'
    columns = ('name', 'name_fr', 'color', (_("Types of structure"), lambda o: o.subprojecttype_set.count()))
    labels = {'name_fr': _("Name in French")}
    search = ('name', 'name_fr')
    ordering = 'name'


@register
class StructureTypesModule(ManagedModel):
    slug, model = 'structure-types', SubprojectType
    group, icon = STRUCTURES, 'fa-building'
    columns = ('name', 'name_fr', 'sector', 'beneficiary_sector', 'regroup', 'estimated_cost', 'unit',
               'donation_certificate')
    filters = ('sector', 'beneficiary_sector', 'regroup', 'donation_certificate')
    labels = {'name_fr': _("Name in French")}
    search = ('name', 'name_fr', 'old_name')
    ordering = 'name'


@register
class StructureTypeRegroupsModule(ManagedModel):
    slug, model = 'structure-type-regroups', SubprojectTypeRegroup
    group, icon = STRUCTURES, 'fa-object-group'
    columns = ('name', (_("Types of structure"), lambda o: o.subproject_types.count()))
    search = ('name',)
    ordering = 'name'


@register
class WorksTypesModule(ManagedModel):
    slug, model = 'works-types', WorksType
    group, icon = STRUCTURES, 'fa-wrench'
    columns = ('name',)
    search = ('name',)
    ordering = 'name'


@register
class DesignationsModule(ManagedModel):
    slug, model = 'designations', SubprojectTypeDesignation
    group, icon = STRUCTURES, 'fa-tag'
    columns = ('name',)
    search = ('name',)
    ordering = 'name'


@register
class StepsModule(ManagedModel):
    slug, model = 'steps', Step
    group, icon = STRUCTURES, 'fa-list-ol'
    columns = ('ranking', 'wording', 'percent', 'has_levels', 'color', 'next_steps')
    filters = ('has_levels',)
    verbose_name, verbose_name_plural = _("Step"), _("Steps")
    labels = {'next_steps': _("Next steps")}
    search = ('wording', 'description')
    ordering = 'ranking'


# ===================================================== Projects and investment cycle
@register
class FinanciersModule(ManagedModel):
    slug, model = 'financiers', Financier
    group, icon = CYCLE, 'fa-university'
    columns = ('name', 'description')
    verbose_name, verbose_name_plural = _("Financier"), _("Financiers")
    labels = {'name': _("Name"), 'description': _("Description")}
    search = ('name', 'description')
    ordering = 'name'


@register
class CyclesModule(ManagedModel):
    slug, model = 'cycles', Cycle
    group, icon = CYCLE, 'fa-refresh'
    columns = ('name', 'project', 'order', 'description')
    fields = ('name', 'project', 'order', 'description')  # its villages are chosen in the investment cycle screens
    filters = ('project',)
    verbose_name, verbose_name_plural = _("Cycle"), _("Cycles")
    labels = {'name': _("Name"), 'project': _("Project"), 'order': _("Display order"), 'description': _("Description")}
    search = ('name', 'description')
    ordering = 'order'


@register
class WavesModule(ManagedModel):
    slug, model = 'waves', Wave
    group, icon = CYCLE, 'fa-signal'
    columns = ('number', 'description', (_("Cantons"), lambda o: o.administrativelevelwave_set.count()))
    verbose_name, verbose_name_plural = _("Wave"), _("Waves")
    search = ('description',)
    ordering = 'number'


@register
class PeriodWavesModule(ManagedModel):
    slug, model = 'period-waves', PeriodWave
    group, icon = CYCLE, 'fa-calendar'
    columns = ('project', 'wave', 'part', 'begin', 'end', 'description')
    fields = ('project', 'wave', 'part', 'begin', 'end', 'description')
    filters = ('project', 'wave')
    verbose_name, verbose_name_plural = _("Wave period"), _("Wave periods")
    search = ('description',)
    ordering = 'begin'


@register
class AdministrativeLevelWavesModule(ManagedModel):
    slug, model = 'wave-cantons', AdministrativeLevelWave
    group, icon = CYCLE, 'fa-map-marker'
    columns = ('project', 'wave', 'administrative_level', 'begin', 'end')
    filters = ('project', 'wave')
    verbose_name, verbose_name_plural = _("Canton of a wave"), _("Cantons of the waves")
    labels = {'administrative_level': _("Canton")}
    search = ('administrative_level__name', 'description')
    ordering = 'administrative_level__name'
    choices = {'administrative_level': cantons}


# Settings with their own screens: (group, title, URL name, icon, description)
LINKS = (
    (CYCLE, _("IDA projects"), 'financial:project_ida_list', 'fa-briefcase', _("Projects, sub-projects and financiers")),
    (CYCLE, _("IDA categories"), 'financial:category_list', 'fa-folder-open', ''),
    (CYCLE, _("Components"), 'financial:component_list', 'fa-sitemap', _("Components and sub-components")),
    (_("Finance"), _("Fundings"), 'financial:funding_list', 'fa-money', _("IDA credits and grants")),
    (_("Finance"), _("Banks"), 'financial:bank_list', 'fa-bank', ''),
    (_("Finance"), _("Accounts"), 'financial:account_list', 'fa-credit-card', _("Accounts of the actors")),
    (_("Finance"), _("Report templates"), 'rapports:home', 'fa-file-text', _("Reports sent automatically")),
)

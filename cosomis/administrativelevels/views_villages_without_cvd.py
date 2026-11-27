"""Villages sans CVD : liste des villages (`AdministrativeLevel` de type Village) dont le champ `cvd` est vide,
filtrable par projet (projet courant, un autre projet de l'utilisateur, ou tous les projets) et par niveau
administratif, comme la liste des niveaux administratifs."""
from django.db.models import Q
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _

from administrativelevels.models import AdministrativeLevel
from administrativelevels.views import AdministrativeLevelsListView
from cosomis.datatables import DatatableColumn
from cosomis.services import get_user_projects
from process_manager.wave_filters import filter_villages, wave_badge, wave_scope
from subprojects.models import Project

ALL_PROJECTS = 'all'


class VillagesWithoutCvdListView(AdministrativeLevelsListView):
    template_name = 'villages_without_cvd_list.html'
    title = _('Villages without CVD')
    breadcrumb = [
        {'url': reverse_lazy('administrativelevels:cvds_list'), 'title': _('CVD')},
        {'url': '', 'title': title},
    ]
    datatable_row_template = 'datatable/village_without_cvd_row.html'

    def get_type(self):
        return AdministrativeLevel.VILLAGE

    # ------------------------------------------------------------------ projet
    def get_user_projects(self):
        if not hasattr(self, '_user_projects'):
            self._user_projects = list(Project.objects.filter(
                name__in=[name for _id, name in get_user_projects(self.request.user)]).order_by('name'))
        return self._user_projects

    def get_selected_project(self):
        """'all' (tous les projets) ou l'id du projet choisi ; par défaut le projet courant."""
        value = self.request.GET.get('project') or str(self.request.session.get('project_id') or ALL_PROJECTS)
        if value == ALL_PROJECTS:
            return ALL_PROJECTS
        allowed = {str(p.id) for p in self.get_user_projects()} | {str(self.request.session.get('project_id'))}
        if value in allowed or self.request.user.is_superuser:
            return value
        return str(self.request.session.get('project_id') or ALL_PROJECTS)

    def filter_by_project(self, queryset):
        selected = self.get_selected_project()
        if selected != ALL_PROJECTS:
            return queryset.filter(administrative_levels_projects__id=selected)
        if self.request.user.is_superuser:
            return queryset  # tous les villages, y compris ceux liés à aucun projet
        return queryset.filter(administrative_levels_projects__in=self.get_user_projects())

    def wave_project_ids(self):
        """Projets dont les vagues comptent : le projet choisi, ou tous ceux de l'utilisateur."""
        selected = self.get_selected_project()
        if selected != ALL_PROJECTS:
            return [int(selected)]
        return [p.id for p in self.get_user_projects()]

    # ------------------------------------------------------------------ tableau
    def get_datatable_columns(self):
        return self.get_hierarchy_columns() + [
            DatatableColumn(_('Geographical unit'), 'geographical_unit__unique_code'),
            DatatableColumn(_('Projects')),
            DatatableColumn(_('Action'), switchable=False),
        ]

    def get_datatable_queryset(self):
        villages = self.filter_by_project(
            AdministrativeLevel.objects.filter(type=AdministrativeLevel.VILLAGE, cvd__isnull=True))

        ids = []
        for name in ('village', 'canton', 'commune', 'prefecture', 'region'):  # le niveau le plus fin choisi
            ids = [i for i in self.request.GET.getlist(name, []) if i and i != 'All']
            if ids:
                break
        if ids:
            villages = villages.filter(
                Q(id__in=ids) | Q(parent__id__in=ids) | Q(parent__parent__id__in=ids)
                | Q(parent__parent__parent__id__in=ids) | Q(parent__parent__parent__parent__id__in=ids)
            )

        search = self.request.GET.get('search')
        if search and search != 'All':
            villages = villages.filter(name__icontains=search.upper())
        villages = filter_villages(villages, wave_scope(self.request, project_ids=self.wave_project_ids()))

        return villages.distinct().select_related(
            'parent__parent__parent__parent', 'geographical_unit').prefetch_related('administrative_levels_projects')

    def get_datatable_row_context(self, obj):
        ctx = super().get_datatable_row_context(obj)
        ctx['projects'] = sorted(p.name for p in obj.administrative_levels_projects.all())
        return ctx

    # ------------------------------------------------------------------ page
    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        selected = self.get_selected_project()
        projects = self.get_user_projects()
        current_id = self.request.session.get('project_id')
        if current_id and all(p.id != current_id for p in projects):
            projects = [p for p in Project.objects.filter(id=current_id)] + projects

        ctx['projects_choices'] = projects
        ctx['selected_project'] = selected
        ctx['all_projects_value'] = ALL_PROJECTS
        ctx['reset_url'] = reverse_lazy('administrativelevels:villages_without_cvd')

        selected_name = _('All projects') if selected == ALL_PROJECTS else next(
            (p.name for p in projects if str(p.id) == selected), selected)
        ctx['filter_badges'] = [{'label': _('Project'), 'value': selected_name}] + [
            badge for badge in ctx.get('filter_badges', []) if badge.get('label') != _('Show for all projects')]
        if wave_badge(self.request) and wave_badge(self.request) not in ctx['filter_badges']:
            ctx['filter_badges'].append(wave_badge(self.request))
        return ctx

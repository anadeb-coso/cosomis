"""{% export_scope_fields %} : listes « Projets » et « Vagues » du modal « Exporter le fichier » des niveaux
administratifs, des CVD et des UG (administrativelevels.functions_export_scope)."""
from django import template

from administrativelevels.functions_export_scope import PROJECTS_PARAM, WAVES_PARAM, export_project_choices
from process_manager.wave_filters import wave_choices

register = template.Library()


@register.inclusion_tag('components/export_scope_fields.html', takes_context=True)
def export_scope_fields(context):
    request = context.get('request')
    projects = export_project_choices(request)
    current_id = request.session.get('project_id')
    return {
        'projects': projects, 'current_project_id': current_id,
        'waves': wave_choices([project.pk for project in projects]),
        'projects_param': PROJECTS_PARAM, 'waves_param': WAVES_PARAM,
    }

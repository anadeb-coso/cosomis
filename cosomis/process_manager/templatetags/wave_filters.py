"""{% wave_filter_select %} : liste « Vagues » des filtres (process_manager.wave_filters) ;
{% wave_filter_ajax %} : ajoute les vagues choisies (wave[]) aux requêtes AJAX GET de la page (tableaux de bord, carte)."""
from django import template

from process_manager.wave_filters import selected_wave_ids, wave_choices

register = template.Library()


def _session_project_ids(request):
    session = getattr(request, 'session', None) or {}
    ids = list(session.get('tree_structure_projects_ids') or [])
    if session.get('project_id') and session['project_id'] not in ids:
        ids.append(session['project_id'])
    return ids


@register.inclusion_tag('process_manager/wave_filter_select.html', takes_context=True)
def wave_filter_select(context, name='wave', css_class=''):
    """Liste à choix multiple des vagues des projets de l'utilisateur ; garde le choix de la requête."""
    request = context.get('request')
    return {'name': name, 'css_class': css_class, 'choices': wave_choices(_session_project_ids(request)),
            'selected': selected_wave_ids(request)}


@register.inclusion_tag('process_manager/wave_filter_ajax.html')
def wave_filter_ajax():
    return {}

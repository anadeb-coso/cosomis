"""Périmètre des exports des niveaux administratifs, des CVD et des UG (modal « Exporter le fichier ») : projets et
vagues choisis en plus des niveaux.

- Projets (`export_projects`) : ceux sur lesquels l'utilisateur travaille (liaison du DCC,
  cosomis.services.get_user_projects ; tous pour un superutilisateur). Aucun projet choisi : le projet courant.
  Un projet non autorisé envoyé à la main est ignoré.
- Vagues (`export_waves`, process_manager.wave_filters) : aucune vague = pas de filtre ; sinon seuls les niveaux
  couverts par ces vagues pour les projets choisis (et les niveaux au-dessus), les CVD et les UG de ces niveaux.
"""
from cosomis.services import get_user_projects
from subprojects.models import Project

PROJECTS_PARAM = 'export_projects'
WAVES_PARAM = 'export_waves'


def export_project_choices(request):
    """Projets proposés à l'export, par nom."""
    projects = Project.objects.all()
    if not request.user.is_superuser:
        projects = projects.filter(name__in={name for _id, name in get_user_projects(request.user)})
    return list(projects.order_by('name'))


def _ids(values):
    return sorted({int(value) for value in values if str(value).isdigit()})


def export_project_ids(request):
    """Projets choisis (autorisés seulement), sinon le projet courant."""
    chosen = _ids(request.POST.getlist(PROJECTS_PARAM))
    if chosen:
        allowed = {project.pk for project in export_project_choices(request)}
        chosen = [pk for pk in chosen if pk in allowed]
        if chosen:
            return chosen
    project_id = request.session.get('project_id')
    return [project_id] if project_id else []


def export_wave_ids(request):
    return _ids(request.POST.getlist(WAVES_PARAM))

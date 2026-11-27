"""Export Excel de la situation des photos et coordonnées des ouvrages (subprojects.export.images_status).

Filtres facultatifs de l'URL : `project` (id, ou `project_name`) et `component` (id) ; sans filtre, tous les projets
et toutes les composantes. Le même tableau est disponible sur la page Rapports (PDF, Word ou Excel)."""
from django.http import HttpResponse
from openpyxl import Workbook
from openpyxl.utils import get_column_letter

from subprojects.export.images_status import DETAIL_COLUMNS, detail_row, images_status
from subprojects.models import Component, Project

FACILITATOR_COLUMNS = [
    "FT", "Nombre de Cantons (de stabilisation + additionnel)", "Nombre d'ouvrages achevés",
    "Nombre d'ouvrages achevés sans 3 images achevées", "Pourcentage d'ouvrages achevés avec 3 images achevées",
    "Nombre d'ouvrages achevés sans coords", "Pourcentage d'ouvrages achevés avec coords", "Pourcentage global",
]


def _by_id(model, value):
    return model.objects.filter(pk=value).first() if str(value or '').isdigit() else None


def selection_from_request(request):
    """(projet, composante) de la requête ; None = tous."""
    project = _by_id(Project, request.GET.get("project"))
    if project is None and request.GET.get("project_name"):
        project = Project.objects.filter(name=request.GET["project_name"]).first()
    return project, _by_id(Component, request.GET.get("component"))


def _percent(rate):
    return round(rate * 100, 2)


def _sheet(workbook, title, columns, rows, first=False):
    sheet = workbook.active if first else workbook.create_sheet(title=title)
    sheet.title = title
    sheet.append(columns)
    for row in rows:
        sheet.append(row)
    for col in range(1, len(columns) + 1):
        sheet.column_dimensions[get_column_letter(col)].width = 25
    return sheet


def images_status_workbook(project=None, component=None):
    data = images_status(project, component)
    workbook = Workbook()
    _sheet(workbook, "Status des Images des ouvrages", [label for label, _value in data['summary']],
           [[value for _label, value in data['summary']]], first=True)
    _sheet(workbook, "Villages_ouvrages sans 3 images", DETAIL_COLUMNS, map(detail_row, data['without_photos']))
    _sheet(workbook, "Villages_ouvrages sans coords", DETAIL_COLUMNS, map(detail_row, data['without_coordinates']))
    _sheet(workbook, "Situation par FT", FACILITATOR_COLUMNS, [
        [r['name'], r['cantons'], r['completed'], r['without_photos'], _percent(r['photos_rate']),
         r['without_coordinates'], _percent(r['coordinates_rate']), _percent(r['global_rate'])]
        for r in data['by_facilitator']])
    return workbook


def insufficient_subprojects_status_to_excel(request):
    project, component = selection_from_request(request)
    response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = 'attachment; filename="export_subprojects_images_status.xlsx"'
    images_status_workbook(project, component).save(response)
    return response

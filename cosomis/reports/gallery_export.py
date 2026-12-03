"""Photo gallery exported as a Word or PDF album, on the COSO/MFB letterhead.

Two sources, the same as the "Gallery" menu (administrativelevels.functions_gallery):
- "Infrastructures": photos of the sub-projects and their structures (SubprojectFile), filterable by project,
  locality (region ... village, CVD, geographical unit), sector, type of structure, designation (sub-projects /
  infrastructures) and sub-project;
- "Community meetings": photos attached to the tasks of the investment cycle (meetings, assemblies...), read
  from the facilitators' CouchDB databases; they need a locality.

The album is organised by source > locality > sub-project (or task), two photos per row with their caption.
Photos are downloaded in parallel, reduced (1400 px, JPEG) and turned upright (EXIF) before being inserted;
a photo that cannot be read (deleted file, unsupported format) is skipped and counted."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from io import BytesIO
from xml.sax.saxutils import escape

from django.utils import timezone
from django.utils.translation import gettext as _

from reports.financial_reports import GREEN, GREY

ALL = 'all'
MEETINGS = 'cycle'
WORKS = 'works'
LIMIT_CHOICES = (50, 100, 200, 400)
DEFAULT_LIMIT = 200
DOWNLOAD_WORKERS = 8
MAX_PIXELS = 1400


@dataclass
class GalleryParameters:
    source: str = ALL
    scope: object = None  # administrativelevels.functions_gallery.Scope, None = everywhere
    project: object = None
    sector: str = ''
    subproject_type: str = ''
    designation: str = ''
    subproject: object = None
    year: int = None
    limit: int = DEFAULT_LIMIT
    title: str = ''
    notes: list = field(default_factory=list)
    # Extra filters of the Gallery page (administrativelevels.functions_gallery: works_type, component, status,
    # step, phase, activity, task) and its search (q).
    filters: dict = field(default_factory=dict)

    def criteria(self):
        items = [self.scope.label if self.scope is not None else _("All localities"),
                 _("Project: {value}").format(value=self.project) if self.project else _("All projects")]
        if self.subproject:
            items.append(_("Sub-project: {value}").format(value=self.subproject))
        if self.sector:
            items.append(_("Sector: {value}").format(value=self.sector))
        if self.subproject_type:
            items.append(_("Type: {value}").format(value=self.subproject_type))
        if self.designation:
            items.append(_("Sub-projects") if self.designation == 'Subproject' else _("Infrastructures"))
        if self.year:
            items.append(_("Year: {value}").format(value=self.year))
        items += [f"{label} : {value}" for label, value in self.filter_labels()]
        return " · ".join(str(i) for i in items)

    def filter_labels(self):
        """[(label, value)] of the extra filters, for the criteria of the album."""
        from subprojects.models import Component
        labels = {'works_type': _("Works type"), 'component': _("Component"), 'status': _("Status"),
                  'step': _("Step"), 'phase': _("Phase"), 'activity': _("Activity"), 'task': _("Task"),
                  'q': _("Search")}
        statuses = {'not_started': _("Not started"), 'in_progress': _("In progress"), 'completed': _("Completed")}
        result = []
        for key, label in labels.items():
            value = self.filters.get(key)
            if not value:
                continue
            if key == 'component':
                value = Component.objects.filter(pk=value).values_list('name', flat=True).first() or value
            elif key == 'status':
                value = statuses.get(value, value)
            elif key == 'q':
                value = f"« {value} »"
            result.append((label, value))
        return result

    def display_title(self):
        return self.title or _("Photo gallery")

    @property
    def has_infrastructure_filters(self):
        return bool(self.subproject or self.sector or self.subproject_type or self.designation
                    or any(self.filters.get(key) for key in ('works_type', 'component', 'status', 'step')))

    @property
    def has_cycle_filters(self):
        return any(self.filters.get(key) for key in ('phase', 'activity', 'task'))


# -- Photos ---------------------------------------------------------------------------------------------------------
def _project_ids(p):
    from subprojects.models import Project
    return [p.project.pk] if p.project else list(Project.objects.values_list('pk', flat=True))


def _works_photos(p):
    from administrativelevels.functions_gallery import works_files
    filters = {}
    if p.sector:
        filters['subproject_sector_id'] = p.sector
    if p.subproject_type:
        filters['type_of_subproject_id'] = p.subproject_type
    if p.subproject:
        # The sub-project and its structures (same as its files page).
        from subprojects.models import Subproject
        filters['pk__in'] = [p.subproject.pk] + list(
            Subproject.objects.filter(link_to_subproject=p.subproject).values_list('pk', flat=True))
    if p.designation:
        # The sub-projects, or every structure (the sub-projects' own rows included), as in the reports.
        from reports.operational_reports import designation_q
        from subprojects.models import Subproject
        ids = Subproject.objects.filter(designation_q(p.designation)).values_list('pk', flat=True)
        filters['pk__in'] = [pk for pk in filters['pk__in'] if pk in set(ids)] if 'pk__in' in filters else list(ids)
    from django.db.models import Q
    from administrativelevels.functions_gallery import works_filters
    extra_q, file_filters = works_filters(p.filters)
    photos = [f for f in works_files(p.scope, [p.project.pk] if p.project else [], p.filters.get('q') or '',
                                     subproject_filters=Q(**filters) & extra_q, file_filters=file_filters)
              if f['kind'] == 'image']
    if p.year:
        photos = [f for f in photos if f['sort_date'] and f['sort_date'].year == p.year]
    photos.sort(key=lambda f: (f['canton'].lower(), f['place'].lower(), f['context'].lower(), str(f['sort_date'] or '')))
    for f in photos:
        f['chapter'] = WORKS
        f['group'] = (f"{f['canton']} › {f['place']}" if f['canton'] and f['canton'] != f['place'] else f['place']) \
            or _("Locality not specified")
        f['subgroup'] = f['context'] or _("Sub-project not specified")
        f['caption'] = " · ".join(x for x in (f['name'], f['date']) if x)
    return photos


def _meeting_photos(p):
    from administrativelevels.functions_gallery import cycle_files, filter_cycle_files
    photos = [f for f in filter_cycle_files(cycle_files(p.scope, _project_ids(p)), p.filters) if f['kind'] == 'image']
    search = (p.filters.get('q') or '').lower()
    if search:  # same search as the Gallery page
        photos = [f for f in photos if search in ' '.join([f['name'], f['context'], f['place'], f['phase'],
                                                            f['activity']]).lower()]
    if p.year:
        photos = [f for f in photos if str(f['sort_date']).startswith(str(p.year))]
    for f in photos:
        f['chapter'] = MEETINGS
        f['group'] = f['place'] or _("Locality not specified")
        f['subgroup'] = " — ".join(x for x in (f['phase'], f['activity'], f['context']) if x) or _("Activity not specified")
        f['caption'] = " · ".join(x for x in (f['name'], f['date']) if x)
    return photos


def collect(p):
    """Photos of the selection, in album order, limited to `p.limit` (the reason is added to `p.notes`)."""
    photos = []
    if p.source in (ALL, WORKS) and not (p.source == ALL and p.has_cycle_filters):
        photos += _works_photos(p)
    elif p.source == ALL:
        p.notes.append(_("Infrastructure photos are left out: the filters chosen concern the investment cycle."))
    if p.source in (ALL, MEETINGS):
        if p.scope is None:
            p.notes.append(_("Community meeting photos are only included when a locality is chosen."))
        elif p.source == ALL and p.has_infrastructure_filters:
            p.notes.append(_("Community meeting photos are left out: the filters chosen concern the infrastructures."))
        else:
            photos += _meeting_photos(p)
    if len(photos) > p.limit:
        p.notes.append(_("Only the first {limit} photos out of {total} are included: narrow the filters to see the "
                         "others.").format(limit=p.limit, total=len(photos)))
        photos = photos[:p.limit]
    return photos


def fetch(url):
    """(JPEG bytes, width, height) of a photo, upright and reduced; None if it cannot be read. Only the S3 bucket
    of the platform and Kobo are read (never an arbitrary URL)."""
    import requests
    from PIL import Image, ImageOps

    from administrativelevels.functions_gallery import KOBO_PREFIX, is_allowed_url
    if not is_allowed_url(url):
        return None
    try:
        headers = None
        if url.startswith(KOBO_PREFIX):
            from reports.subprojects.views_docx import KOBO_HEADERS
            headers = KOBO_HEADERS
        response = requests.get(url, headers=headers, timeout=30)
        response.raise_for_status()
        image = ImageOps.exif_transpose(Image.open(BytesIO(response.content))).convert('RGB')
        image.thumbnail((MAX_PIXELS, MAX_PIXELS))
        output = BytesIO()
        image.save(output, format='JPEG', quality=80, optimize=True)
        return output.getvalue(), image.width, image.height
    except Exception as exc:  # noqa: BLE001 - one unreadable photo must not break the album
        print(f"[gallery export] photo skipped {url}: {exc}")
        return None


def download(photos):
    """Adds 'image' (bytes, width, height) to each photo; returns the photos that could be read."""
    if not photos:
        return []
    with ThreadPoolExecutor(max_workers=min(DOWNLOAD_WORKERS, len(photos))) as pool:
        for photo, image in zip(photos, pool.map(fetch, [f['url'] for f in photos])):
            photo['image'] = image
    return [f for f in photos if f['image']]


def chapters(photos):
    """[(chapter title, [(group, [(subgroup, [photos])])])] in the order of the photos."""
    titles = {WORKS: _("Infrastructures"), MEETINGS: _("Community meetings (investment cycle)")}
    result = []
    for photo in photos:
        if not result or result[-1][0] != titles[photo['chapter']]:
            result.append((titles[photo['chapter']], []))
        groups = result[-1][1]
        if not groups or groups[-1][0] != photo['group']:
            groups.append((photo['group'], []))
        subgroups = groups[-1][1]
        if not subgroups or subgroups[-1][0] != photo['subgroup']:
            subgroups.append((photo['subgroup'], []))
        subgroups[-1][1].append(photo)
    return result


def prepare(p):
    photos = collect(p)
    selected = len(photos)
    photos = download(photos)
    if len(photos) < selected:
        p.notes.append(_("{count} photo(s) could not be read (file missing or format not supported) and are left "
                         "out.").format(count=selected - len(photos)))
    return photos


def _fit(width, height, max_width, max_height):
    ratio = min(max_width / width, max_height / height)
    return width * ratio, height * ratio


# -- Word -----------------------------------------------------------------------------------------------------------
def word(p):
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt, RGBColor

    from reports.word_report import new_document

    photos = prepare(p)
    green, dark = RGBColor.from_string(GREEN.lstrip('#')), RGBColor.from_string(GREY.lstrip('#'))
    document = new_document()

    def text(content, size=9, bold=False, color=None, align=None, before=0, after=4):
        paragraph = document.add_paragraph()
        paragraph.paragraph_format.space_before, paragraph.paragraph_format.space_after = Pt(before), Pt(after)
        if align is not None:
            paragraph.alignment = align
        run = paragraph.add_run(str(content))
        run.bold, run.font.size = bold, Pt(size)
        if color is not None:
            run.font.color.rgb = color
        return paragraph

    def heading(content, level):
        paragraph = document.add_heading(level=level)
        run = paragraph.add_run(str(content))
        run.font.color.rgb = green if level < 3 else dark
        run.font.size = Pt({1: 14, 2: 11.5, 3: 10}[level])
        paragraph.paragraph_format.keep_with_next = True

    text('', after=6)
    text(p.display_title(), size=16, bold=True, color=green, align=WD_ALIGN_PARAGRAPH.CENTER, after=2)
    text(p.criteria(), color=dark, align=WD_ALIGN_PARAGRAPH.CENTER, after=2)
    text(_("{count} photo(s) — generated on {now:%d/%m/%Y %H:%M}").format(count=len(photos), now=timezone.localtime()),
         color=dark, align=WD_ALIGN_PARAGRAPH.CENTER, after=8)
    for note in p.notes:
        text(f"• {note}", size=8.5, color=dark)
    if not photos:
        text(_("No photo for this selection."), before=12)

    column, max_height = 8.4, 6.6  # cm (17.4 cm of text width, two columns)
    for chapter, groups in chapters(photos):
        heading(chapter, 1)
        for group, subgroups in groups:
            heading(group, 2)
            for subgroup, items in subgroups:
                heading(subgroup, 3)
                for start in range(0, len(items), 2):
                    pair = items[start:start + 2]
                    table = document.add_table(rows=1, cols=2)
                    table.alignment = WD_TABLE_ALIGNMENT.CENTER
                    table.autofit = False
                    for index, photo in enumerate(pair):
                        cell = table.rows[0].cells[index]
                        cell.width = Cm(column + 0.3)
                        data, width, height = photo['image']
                        w, h = _fit(width, height, column, max_height)
                        paragraph = cell.paragraphs[0]
                        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        paragraph.add_run().add_picture(BytesIO(data), width=Cm(w), height=Cm(h))
                        caption = cell.add_paragraph()
                        caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        caption.paragraph_format.space_after = Pt(6)
                        run = caption.add_run(photo['caption'])
                        run.font.size, run.font.color.rgb = Pt(7.5), dark

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


# -- PDF ------------------------------------------------------------------------------------------------------------
def pdf(p):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from reports.financial_reports import pdf_page_callbacks

    photos = prepare(p)
    green, dark = colors.HexColor(GREEN), colors.HexColor(GREY)
    styles = getSampleStyleSheet()
    title = ParagraphStyle('t', parent=styles['Title'], textColor=green, fontSize=16, spaceAfter=2)
    subtitle = ParagraphStyle('st', parent=styles['Normal'], textColor=dark, fontSize=9, alignment=1)
    note = ParagraphStyle('n', parent=styles['Normal'], textColor=dark, fontSize=8.5)
    h1 = ParagraphStyle('h1', parent=styles['Heading1'], textColor=green, fontSize=14, spaceBefore=12, spaceAfter=4)
    h2 = ParagraphStyle('h2', parent=styles['Heading2'], textColor=green, fontSize=11.5, spaceBefore=8, spaceAfter=3)
    h3 = ParagraphStyle('h3', parent=styles['Heading3'], textColor=dark, fontSize=10, spaceBefore=6, spaceAfter=3)
    caption = ParagraphStyle('c', parent=styles['Normal'], textColor=dark, fontSize=7.5, leading=9, alignment=1)

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm, topMargin=1.5 * cm,
                            bottomMargin=3.4 * cm, title=str(p.display_title()), author="COSO")
    column, max_height = 8.4 * cm, 6.6 * cm
    elements = [Spacer(1, 3.7 * cm), Paragraph(escape(str(p.display_title())), title),
                Paragraph(escape(p.criteria()), subtitle),
                Paragraph(escape(_("{count} photo(s) — generated on {now:%d/%m/%Y %H:%M}").format(
                    count=len(photos), now=timezone.localtime())), subtitle), Spacer(1, 6)]
    elements += [Paragraph(escape(f"• {n}"), note) for n in p.notes]
    if not photos:
        elements += [Spacer(1, 12), Paragraph(escape(_("No photo for this selection.")), note)]

    for chapter, groups in chapters(photos):
        elements.append(Paragraph(escape(chapter), h1))
        for group, subgroups in groups:
            group_heading = Paragraph(escape(group), h2)
            for subgroup, items in subgroups:
                headings = ([group_heading] if group_heading else []) + [Paragraph(escape(subgroup), h3)]
                group_heading = None
                for start in range(0, len(items), 2):
                    cells = []
                    for photo in items[start:start + 2]:
                        data, width, height = photo['image']
                        w, h = _fit(width, height, column, max_height)
                        cells.append([Image(BytesIO(data), width=w, height=h), Paragraph(escape(photo['caption']), caption)])
                    cells += [''] * (2 - len(cells))
                    table = Table([cells], colWidths=[column + 0.3 * cm] * 2)
                    table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                                               ('BOTTOMPADDING', (0, 0), (-1, -1), 8)]))
                    # The headings stay on the page of their first row of photos.
                    elements.append(KeepTogether(headings + [table]) if headings else table)
                    headings = []

    on_first_page, on_later_pages = pdf_page_callbacks()
    doc.build(elements, onFirstPage=on_first_page, onLaterPages=on_later_pages)
    return buffer.getvalue()


RENDERERS = {'docx': word, 'pdf': pdf}

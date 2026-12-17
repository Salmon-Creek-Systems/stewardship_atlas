"""Help pages and manuals: audience and section tags, the help index, and
link checking.

Every documents/help/*.md page starts with a `# Title` line, an audience tag on
the second line and a section tag on the third:

    # Share a View or a Pin
    <!-- audience: user -->
    <!-- section: sharing -->

The tags are HTML comments, so the Markdown stays plain and the rendered page
shows nothing. The audience decides which consoles list a page; the section
decides where it is listed, on the help index and in the console. Audiences:

    user       anyone viewing an atlas (webmap, 3D view, downloads, photos)
    admin      an atlas maintainer (editing, layers, refresh, build, publish)
    developer  platform work; normally lives in documents/developers_guide.md

Sections:

    viewing    looking at the atlas: the maps, the 3D view, printed map books
    managing   working with a dataset's content and configuration
    sharing    getting data out to others: share links, publish, export, federation

The manuals (documents/user_manual.md, documents/admin_manual.md) are the
connective tissue: short narrative sections that link into the help pages
rather than repeating them. In-app `?` links point at a help page, or at a
manual section when no single page covers the screen.

Stdlib-only so it is testable without the server's dependencies.
"""

import re
import unicodedata
from pathlib import Path

AUDIENCES = ('user', 'admin', 'developer')

# Index and console headings for each section, in display order.
SECTIONS = ('viewing', 'managing', 'sharing')
SECTION_HEADINGS = {
    'viewing': 'Viewing Datasets',
    'managing': 'Managing Datasets',
    'sharing': 'Sharing and Publishing Datasets',
}
# Where a page with a missing or unknown section tag is listed, so a bad tag
# never hides a page (the docs tests still fail on it).
OTHER_HEADING = 'Other'

# Public URL prefixes the rendered docs are served under.
HELP_URL_PREFIX = '/local/documents/help/'
DOCS_URL_PREFIX = '/local/documents/'
MANUALS = ('user_manual', 'admin_manual')

# The help page behind each webedit page's "?" (keyed by its action).
EDIT_PAGE_HELP = {
    'create': 'draw_vector',
    'annotate': 'editing_layer_data',
    'reshape': 'reshape_feature',
}


def help_url(stem, anchor=None):
    """Served URL of a help page, optionally at a heading anchor."""
    return f'{HELP_URL_PREFIX}{stem}.html' + (f'#{anchor}' if anchor else '')


_AUDIENCE_RE = re.compile(r'^<!--\s*audience:\s*([a-z]+)\s*-->\s*$')
_SECTION_RE = re.compile(r'^<!--\s*section:\s*([a-z]+)\s*-->\s*$')


def read_help_page(path):
    """Parse one help page: {'stem', 'title', 'audience', 'section', 'url'}.

    `audience` and `section` are None when their tag is missing or names an
    unknown value; the docs tests treat that as an error. The renderer treats a
    missing audience as 'user' and lists a missing section under 'Other'.
    """
    path = Path(path)
    lines = path.read_text(encoding='utf-8').splitlines()
    first = lines[0] if lines else ''
    title = first[2:].strip() if first.startswith('# ') else path.stem
    audience = None
    if len(lines) > 1:
        m = _AUDIENCE_RE.match(lines[1].strip())
        if m and m.group(1) in AUDIENCES:
            audience = m.group(1)
    section = None
    if len(lines) > 2:
        m = _SECTION_RE.match(lines[2].strip())
        if m and m.group(1) in SECTIONS:
            section = m.group(1)
    return {
        'stem': path.stem,
        'title': title,
        'audience': audience,
        'section': section,
        'url': f'{HELP_URL_PREFIX}{path.stem}.html',
    }


def read_help_pages(help_dir):
    """Every help page in a directory, sorted by title."""
    pages = [read_help_page(p) for p in Path(help_dir).glob('*.md')]
    return sorted(pages, key=lambda p: p['title'].lower())


def group_by_section(pages, audiences=AUDIENCES):
    """[(heading, [page, ...]), ...] in SECTIONS order, then 'Other'.

    Only pages for the given audiences are included; an untagged page counts
    as 'user'. Pages keep their order (read_help_pages sorts by title), and
    empty groups are left out.
    """
    visible = [p for p in pages if (p['audience'] or 'user') in audiences]
    groups = []
    for section in SECTIONS:
        members = [p for p in visible if p['section'] == section]
        if members:
            groups.append((SECTION_HEADINGS[section], members))
    others = [p for p in visible if p['section'] not in SECTIONS]
    if others:
        groups.append((OTHER_HEADING, others))
    return groups


def use_case_groups(pages, audiences, atlas=None):
    """The console's help list: [{'name': heading, 'cases': [{'name', 'uri'}]}].

    With `atlas`, links carry ?atlas=, which fills in a page's ATLASNAME
    addresses (templates/js/help_atlas.js).
    """
    query = f'?atlas={atlas}' if atlas else ''
    return [
        {'name': heading,
         'cases': [{'name': p['title'], 'uri': p['url'] + query} for p in members]}
        for heading, members in group_by_section(pages, audiences)
    ]


def help_index_content(pages, manual_links):
    """HTML body of help/index.html: the manuals, then every page by section.

    `manual_links` is [(title, href), ...]; page hrefs are relative to help/.
    """
    parts = []
    if manual_links:
        items = '\n'.join(f'        <li><a href="{href}">{t}</a></li>' for t, href in manual_links)
        parts.append(f'        <h2>Manuals</h2>\n        <ul>\n{items}\n        </ul>')
    for heading, members in group_by_section(pages):
        items = '\n'.join(f'        <li><a href="{p["stem"]}.html">{p["title"]}</a></li>'
                          for p in members)
        parts.append(f'        <h2>{heading}</h2>\n        <ul>\n{items}\n        </ul>')
    return '\n' + '\n'.join(parts) + '\n'


# ── Link checking (used by the docs tests) ───────────────────────────────────

def slugify(value, separator='-'):
    """Heading anchor, matching Python-Markdown's toc extension default."""
    value = unicodedata.normalize('NFKD', value).encode('ascii', 'ignore').decode('ascii')
    value = re.sub(r'[^\w\s-]', '', value).strip().lower()
    return re.sub(r'[{}\s]+'.format(separator), separator, value)


def heading_anchors(md_text):
    """Anchors the toc extension would give each Markdown heading."""
    anchors = set()
    for line in md_text.splitlines():
        m = re.match(r'^#{1,6}\s+(.*?)\s*#*\s*$', line)
        if m:
            anchors.add(slugify(re.sub(r'[*_`]', '', m.group(1))))
    return anchors


def markdown_links(md_text):
    """Relative link targets in a Markdown doc: [(path, anchor_or_None), ...]."""
    links = []
    for target in re.findall(r'\]\(([^)\s]+)\)', md_text):
        if '://' in target or target.startswith(('mailto:', '/')):
            continue
        path, _, anchor = target.partition('#')
        links.append((path, anchor or None))
    return links


# A help link baked into a template or Python string: the help page or manual
# URL, optionally with an anchor.
_SERVED_LINK_RE = re.compile(
    r'/local/documents/(help/)?([a-z0-9_]+)\.html(?:#([a-z0-9_-]+))?')


def served_doc_links(text):
    """Doc URLs referenced in a template: [(kind, stem, anchor), ...].

    kind is 'help' for help/*.html, 'doc' for documents/*.html (manuals,
    about, contact, and help/index).
    """
    return [('help' if m.group(1) else 'doc', m.group(2), m.group(3))
            for m in _SERVED_LINK_RE.finditer(text)]

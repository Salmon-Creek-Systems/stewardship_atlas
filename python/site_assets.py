"""Site-wide web assets — everything the consoles fetch from /local/.

The stylesheets, help pages, manuals and the about/contact pages are derived
from this repo and are the same for every atlas, so they are built once and
published to the root of the outlets bucket rather than regenerated as a side
effect of materializing an atlas (#181).

They used to be written into ``{atlas}/staging/local/``, which is a symlink to
the shared data directory for *every* atlas — so one copy existed and the last
atlas to materialize decided whose name appeared in the site's help pages, and
where its Home button pointed. ``templates/help.html`` carries no atlas name
now, which is what makes a single published copy correct for everyone.

Import-light on purpose: no boto3, and ``markdown`` is imported inside the
renderer, so the planning half imports (and tests) on a bare environment. The
S3 half lives in ``scripts/publish_site_assets.py``.
"""

import logging
import re
import shutil
from pathlib import Path

import help_docs
import release_notes

logger = logging.getLogger(__name__)

# The URL prefix nginx serves from /root/data today and the key prefix the
# outlets bucket serves at the distribution root. Renaming it to something that
# does not claim to be local is #182.
SITE_PREFIX = 'local'

# Only the two console stylesheets are linked by absolute /local/ URL; every
# other stylesheet is copied into the outlet directory that uses it.
CSS_FILES = ('console.css', 'console_new.css')

# The default `logo` for every atlas (atlas.py, default_atlas_config.json).
LOGO_FILE = 'scs-smallgrass1.png'

MANUALS = ('user_manual', 'admin_manual')
SITE_PAGES = ('about', 'contact')
LOGIN_REQUIRED_PAGE = 'auth/login-required.html'   # key local/auth/login-required.html
# The site's landing page; the distribution serves it at / (viewer_request.js).
LANDING_PAGE = 'index.html'                        # key local/index.html
# The create page, served at /create (viewer_request.js), and the stylesheets
# it links by absolute /local/css/ URL.
CREATE_PAGE = 'create/index.html'                  # key local/create/index.html
CREATE_PAGE_CSS = ('map.css', 'shared_controls.css')
# Scripts every page links by absolute /local/js/ URL.
SITE_JS = ('auth_link.js',                         # Log in / Log out (console_new.html, overlook.html)
           'version_badge.js',                     # the top bar's version badge (same pages)
           'shared_utils.js',                      # the create page's Go to parser (create_atlas.html)
           'help_atlas.js')                        # live per-atlas links in help pages (help.html)
HELP_IMAGE_SUFFIXES = ('.jpg', '.png')
# The site icon (scripts/make_favicon.py). Browsers ask for /favicon.ico and
# /apple-touch-icon.png at the root; viewer_request.js serves them from /local/.
FAVICON_FILES = ('favicon.svg', 'favicon.ico', 'apple-touch-icon.png')
# STAC Browser, built by scripts/build_stac_browser.sh into templates/stac_browser/
# and served at /local/stac/: the console's Data section opens it on an atlas's
# published STAC catalog. VERSION records the build and isn't published.
STAC_BROWSER_DIR = 'stac_browser'
STAC_BROWSER_PATH = 'stac'


def site_key(relative_posix: str) -> str:
    """The S3 key an output path is published at."""
    return f"{SITE_PREFIX}/{relative_posix.lstrip('/')}"


def doc_title(md_text: str, default: str) -> str:
    """A markdown document's title — its first heading, else the default."""
    first = md_text.splitlines()[0] if md_text else ''
    return first.replace('# ', '') if first.startswith('#') else default


def render_styled_doc(md_text: str, help_template: str, title: str = None) -> str:
    """Render one markdown doc to a styled HTML page using the help template.

    Rewrites intra-doc relative '.md' links to '.html' (so links between the
    rendered pages resolve), and enables tables + header anchors so in-page
    '#section' links work. Returns the full styled HTML string.
    """
    import markdown
    if title is None:
        title = doc_title(md_text, 'Document')
    html_content = markdown.markdown(md_text, extensions=['tables', 'toc'])
    # rewrite relative markdown links (skip absolute URLs containing a scheme)
    html_content = re.sub(
        r'href="([^":]+?)\.md(#[^"]*)?"',
        lambda m: f'href="{m.group(1)}.html{m.group(2) or ""}"',
        html_content)
    return help_template.format(title=title, content=html_content)


def plan_site_assets(repo_root) -> list:
    """What publishing the site would write, as a list of entries.

    Each entry is ``{'path', 'kind', 'source', 'required'}`` where ``path`` is
    relative to the site root (so ``site_key(path)`` is its S3 key) and ``kind``
    is 'copy', 'render' or 'index'. Pure: reads first lines for titles, renders
    nothing, and needs no markdown.
    """
    repo_root = Path(repo_root)
    templates = repo_root / 'templates'
    documents = repo_root / 'documents'
    entries = []

    for name in CSS_FILES:
        entries.append({'path': f'css/{name}', 'kind': 'copy',
                        'source': templates / 'css' / name, 'required': True})
    entries.append({'path': LOGO_FILE, 'kind': 'copy',
                    'source': templates / LOGO_FILE, 'required': True})
    # CloudFront's page for every 403: a private page without a login cookie
    # (task 6). The distribution's error response names this key.
    entries.append({'path': LOGIN_REQUIRED_PAGE, 'kind': 'copy',
                    'source': templates / 'login_required.html', 'required': True})
    entries.append({'path': LANDING_PAGE, 'kind': 'copy',
                    'source': documents / 'html' / 'index.html', 'required': True})
    entries.append({'path': CREATE_PAGE, 'kind': 'copy',
                    'source': templates / 'create_atlas.html', 'required': True})
    for name in CREATE_PAGE_CSS:
        entries.append({'path': f'css/{name}', 'kind': 'copy',
                        'source': templates / 'css' / name, 'required': True})
    for name in SITE_JS:
        entries.append({'path': f'js/{name}', 'kind': 'copy',
                        'source': templates / 'js' / name, 'required': True})
    for name in FAVICON_FILES:
        entries.append({'path': name, 'kind': 'copy',
                        'source': templates / 'favicon' / name, 'required': True})

    # STAC Browser: index.html is required, so a checkout without the build
    # can't publish a site whose Data links lead nowhere.
    stac_dir = templates / STAC_BROWSER_DIR
    entries.append({'path': f'{STAC_BROWSER_PATH}/index.html', 'kind': 'copy',
                    'source': stac_dir / 'index.html', 'required': True})
    if stac_dir.is_dir():
        for source in sorted(stac_dir.rglob('*')):
            relative = source.relative_to(stac_dir).as_posix()
            if source.is_file() and relative not in ('index.html', 'VERSION'):
                entries.append({'path': f'{STAC_BROWSER_PATH}/{relative}', 'kind': 'copy',
                                'source': source, 'required': True})

    for source in sorted((documents / 'help').glob('*.md')):
        entries.append({'path': f'documents/help/{source.stem}.html',
                        'kind': 'render', 'source': source, 'required': True})
    entries.append({'path': 'documents/help/index.html', 'kind': 'index',
                    'source': None, 'required': True})

    # Release letters (documents/release_notes/*.txt) and their index, in the
    # help system's style (release_notes.py).
    for source in sorted((documents / 'release_notes').glob('*.txt')):
        entries.append({'path': f'documents/release_notes/{source.stem}.html',
                        'kind': 'release_note', 'source': source, 'required': True})
    entries.append({'path': 'documents/release_notes/index.html', 'kind': 'release_index',
                    'source': None, 'required': True})

    # Screenshots, linked from help pages as ../images/help/NAME.
    for source in sorted((documents / 'images' / 'help').glob('*')):
        if source.suffix in HELP_IMAGE_SUFFIXES:
            entries.append({'path': f'documents/images/help/{source.name}', 'kind': 'copy',
                            'source': source, 'required': True})

    # Manuals are optional — they are long-form docs that may not be present in
    # a checkout, and the index simply omits what is missing.
    for name in MANUALS:
        source = documents / f'{name}.md'
        if source.is_file():
            entries.append({'path': f'documents/{name}.html', 'kind': 'render',
                            'source': source, 'required': False})

    for name in SITE_PAGES:
        entries.append({'path': f'documents/{name}.html', 'kind': 'render',
                        'source': documents / 'site' / f'{name}.md',
                        'required': True})

    return entries


def missing_sources(entries: list) -> list:
    """Required sources that are not on disk — a site published without these
    is a broken site, so callers raise rather than publish a partial one."""
    return [str(e['source']) for e in entries
            if e['required'] and e['source'] is not None and not e['source'].is_file()]


def build_site_assets(repo_root, out_dir) -> list:
    """Build the whole site tree into ``out_dir``. Returns the relative paths
    written, which are exactly the ``path`` values of the plan."""
    repo_root = Path(repo_root)
    out_dir = Path(out_dir)
    entries = plan_site_assets(repo_root)

    missing = missing_sources(entries)
    if missing:
        raise FileNotFoundError(f"site assets missing required source(s): {', '.join(missing)}")

    help_template = (repo_root / 'templates' / 'help.html').read_text()

    # Manual titles for the index, collected as the manuals are rendered.
    manual_links = []
    index_entry = None
    letters = {letter['stem']: letter for letter in release_notes.read_letters(
        repo_root / 'documents' / 'release_notes',
        repo_root / 'documents' / 'help')}

    for entry in entries:
        destination = out_dir / entry['path']
        destination.parent.mkdir(parents=True, exist_ok=True)

        if entry['kind'] == 'copy':
            shutil.copyfile(entry['source'], destination)
            continue

        if entry['kind'] == 'index':
            index_entry = entry
            continue

        if entry['kind'] == 'release_note':
            letter = letters[entry['source'].stem]
            destination.write_text(render_styled_doc(letter['markdown'], help_template,
                                                     title=letter['title']), encoding='utf-8')
            continue

        if entry['kind'] == 'release_index':
            ordered = [letters[stem] for stem in sorted(letters, reverse=True)]
            destination.write_text(render_styled_doc(release_notes.index_markdown(ordered),
                                                     help_template,
                                                     title=release_notes.INDEX_TITLE),
                                   encoding='utf-8')
            continue

        md_text = entry['source'].read_text()
        title = doc_title(md_text, entry['source'].stem)
        destination.write_text(render_styled_doc(md_text, help_template, title=title),
                               encoding='utf-8')

        if entry['source'].stem in MANUALS:
            manual_links.append((title, f"../{Path(entry['path']).name}"))

    if index_entry is not None:
        # Help pages grouped by their audience tag (help_docs), manuals first.
        pages = help_docs.read_help_pages(repo_root / 'documents' / 'help')
        content = help_docs.help_index_content(
            pages, manual_links, news_href='../release_notes/index.html')
        (out_dir / index_entry['path']).write_text(
            help_template.format(title='Help Index', content=content), encoding='utf-8')

    written = [entry['path'] for entry in entries]
    logger.info(f"site_assets: built {len(written)} files into {out_dir}")
    return written

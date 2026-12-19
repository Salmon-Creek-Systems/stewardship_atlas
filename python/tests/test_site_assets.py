"""
Test site_assets — the site-wide web assets served at /local/ (#181).

The planning half is deliberately free of markdown and boto3 so it runs on a
bare checkout; the one test that actually renders skips without markdown.
"""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import atlas_store
import site_assets

REPO_ROOT = Path(__file__).resolve().parents[2]


def fixture_repo(root: Path, manuals=('user_manual',), help_pages=('draw_vector',)):
    """A minimal checkout: the files site_assets reads, and nothing else."""
    (root / 'templates' / 'css').mkdir(parents=True)
    for name in site_assets.CSS_FILES + site_assets.CREATE_PAGE_CSS:
        (root / 'templates' / 'css' / name).write_text('body {}')
    (root / 'templates' / 'create_atlas.html').write_text('<html>create</html>')
    (root / 'templates' / 'js').mkdir()
    for name in site_assets.SITE_JS:
        (root / 'templates' / 'js' / name).write_text('// js')
    (root / 'templates' / site_assets.LOGO_FILE).write_bytes(b'PNG')
    (root / 'templates' / 'favicon').mkdir()
    for name in site_assets.FAVICON_FILES:
        (root / 'templates' / 'favicon' / name).write_bytes(b'ICON')
    (root / 'templates' / 'login_required.html').write_text('<html>log in</html>')
    stac = root / 'templates' / site_assets.STAC_BROWSER_DIR
    (stac / 'assets').mkdir(parents=True)
    (stac / 'index.html').write_text('<html>stac</html>')
    (stac / 'assets' / 'index-abc.js').write_text('// js')
    (stac / 'VERSION').write_text('v0\n')
    (root / 'templates' / 'help.html').write_text(
        '<html><title>{title}</title><body>{content}</body></html>')

    (root / 'documents' / 'help').mkdir(parents=True)
    for name in help_pages:
        (root / 'documents' / 'help' / f'{name}.md').write_text(f'# {name.title()} Page\n\ntext')
    for name in manuals:
        (root / 'documents' / f'{name}.md').write_text(f'# {name} title\n\ntext')

    (root / 'documents' / 'html').mkdir(parents=True)
    (root / 'documents' / 'html' / 'index.html').write_text('<html>landing</html>')

    (root / 'documents' / 'site').mkdir(parents=True)
    for name in site_assets.SITE_PAGES:
        (root / 'documents' / 'site' / f'{name}.md').write_text(f'# {name.title()}\n\ntext')
    return root


class SiteAssetsTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = fixture_repo(self.tmp / 'repo')

    def paths(self, entries=None):
        entries = entries if entries is not None else site_assets.plan_site_assets(self.repo)
        return [entry['path'] for entry in entries]


class TestPlan(SiteAssetsTestCase):
    def test_stylesheets_and_logo_sit_at_the_site_root(self):
        paths = self.paths()
        self.assertIn('css/console.css', paths)
        self.assertIn('css/console_new.css', paths)
        self.assertIn(site_assets.LOGO_FILE, paths)

    def test_stac_browser_is_published_under_stac(self):
        paths = self.paths()
        self.assertIn('stac/index.html', paths)
        self.assertIn('stac/assets/index-abc.js', paths)
        self.assertNotIn('stac/VERSION', paths)
        self.assertEqual(paths.count('stac/index.html'), 1)

    def test_the_committed_stac_browser_build_exists(self):
        stac = REPO_ROOT / 'templates' / site_assets.STAC_BROWSER_DIR
        self.assertTrue((stac / 'index.html').is_file())
        # Built for /local/stac/ with hash routing (scripts/build_stac_browser.sh).
        self.assertIn('/local/stac/', (stac / 'index.html').read_text())

    def test_favicon_files_sit_at_the_site_root(self):
        # viewer_request.js maps /favicon.ico -> /local/favicon.ico, so these
        # must be at the root of local/, not in a subdirectory.
        paths = self.paths()
        for name in ('favicon.svg', 'favicon.ico', 'apple-touch-icon.png'):
            self.assertIn(name, paths)

    def test_the_committed_favicon_files_exist(self):
        repo = Path(__file__).resolve().parents[2]
        self.assertEqual(site_assets.missing_sources(
            [e for e in site_assets.plan_site_assets(repo)
             if e['path'] in site_assets.FAVICON_FILES]), [])

    def test_help_markdown_becomes_html_under_documents_help(self):
        self.assertIn('documents/help/draw_vector.html', self.paths())

    def test_help_index_is_generated_not_copied(self):
        entries = site_assets.plan_site_assets(self.repo)
        index = [e for e in entries if e['path'] == 'documents/help/index.html']
        self.assertEqual(len(index), 1)
        self.assertEqual(index[0]['kind'], 'index')
        self.assertIsNone(index[0]['source'])

    def test_about_and_contact_come_from_documents_site(self):
        entries = {e['path']: e for e in site_assets.plan_site_assets(self.repo)}
        self.assertEqual(entries['documents/about.html']['source'],
                         self.repo / 'documents' / 'site' / 'about.md')
        self.assertIn('documents/contact.html', entries)

    def test_help_screenshots_sit_where_help_pages_link_them(self):
        images = self.repo / 'documents' / 'images' / 'help'
        images.mkdir(parents=True)
        (images / 'shot.jpg').write_bytes(b'JPG')
        (images / '.DS_Store').write_bytes(b'x')
        paths = self.paths()
        self.assertIn('documents/images/help/shot.jpg', paths)
        self.assertNotIn('documents/images/help/.DS_Store', paths)

    def test_absent_manual_is_simply_omitted(self):
        repo = fixture_repo(self.tmp / 'nomanuals', manuals=())
        paths = self.paths(site_assets.plan_site_assets(repo))
        self.assertNotIn('documents/user_manual.html', paths)
        self.assertNotIn('documents/admin_manual.html', paths)

    def test_keys_are_prefixed_with_the_site_prefix(self):
        self.assertEqual(site_assets.site_key('documents/help/foo.html'),
                         'local/documents/help/foo.html')


class TestMissingSources(SiteAssetsTestCase):
    def test_a_missing_required_source_is_reported(self):
        (self.repo / 'templates' / 'css' / 'console.css').unlink()
        entries = site_assets.plan_site_assets(self.repo)
        self.assertEqual(len(site_assets.missing_sources(entries)), 1)

    def test_build_refuses_to_publish_a_partial_site(self):
        (self.repo / 'documents' / 'site' / 'about.md').unlink()
        with self.assertRaises(FileNotFoundError):
            site_assets.build_site_assets(self.repo, self.tmp / 'out')


class TestLoginRequiredPage(SiteAssetsTestCase):
    def test_published_where_the_distribution_expects_it(self):
        entries = {e['path']: e for e in site_assets.plan_site_assets(self.repo)}
        self.assertIn('auth/login-required.html', entries)
        self.assertEqual(site_assets.site_key('auth/login-required.html'),
                         'local/auth/login-required.html')


class TestLandingPage(SiteAssetsTestCase):
    def test_published_where_the_viewer_function_points(self):
        entries = {e['path']: e for e in site_assets.plan_site_assets(self.repo)}
        self.assertIn('index.html', entries)
        self.assertEqual(site_assets.site_key('index.html'), 'local/index.html')
        fn = (Path(__file__).resolve().parents[2] / 'infrastructure' / 'cdk' /
              'functions' / 'viewer_request.js').read_text()
        self.assertIn("'/local/index.html'", fn)


class TestCreatePage(SiteAssetsTestCase):
    def test_published_where_the_viewer_function_points(self):
        paths = self.paths()
        self.assertIn('create/index.html', paths)
        self.assertEqual(site_assets.site_key('create/index.html'), 'local/create/index.html')
        fn = (Path(__file__).resolve().parents[2] / 'infrastructure' / 'cdk' /
              'functions' / 'viewer_request.js').read_text()
        self.assertIn("'/local/create/index.html'", fn)

    def test_every_stylesheet_the_page_links_is_published(self):
        import re
        page = (REPO_ROOT / 'templates' / 'create_atlas.html').read_text()
        linked = re.findall(r"href='/local/(css/[^']+)'", page)
        self.assertTrue(linked)
        for path in linked:
            self.assertIn(path, self.paths())

    def test_every_script_the_page_links_is_published(self):
        import re
        page = (REPO_ROOT / 'templates' / 'create_atlas.html').read_text()
        linked = re.findall(r'src="/local/(js/[^"]+)"', page)
        self.assertIn('js/shared_utils.js', linked)
        for path in linked:
            self.assertIn(path, self.paths())

    def test_the_page_calls_the_api_on_its_own_origin(self):
        page = (REPO_ROOT / 'templates' / 'create_atlas.html').read_text()
        self.assertIn("const API = '/api';", page)
        self.assertNotIn("fetch('/", page)
        self.assertNotIn('/templates/', page)


class TestAuthLink(SiteAssetsTestCase):
    def test_the_console_links_the_published_script(self):
        self.assertIn('js/auth_link.js', self.paths())
        # The console outlet's template, as outlets.outlet_console names it.
        outlets_src = (REPO_ROOT / 'python' / 'outlets.py').read_text()
        self.assertIn("make_swale_html(config, outlet_config, template_name='console_new.html')",
                      outlets_src)
        console = (REPO_ROOT / 'templates' / 'console_new.html').read_text()
        self.assertIn('<script src="/local/js/auth_link.js"></script>', console)
        self.assertIn('data-auth-link hidden', console)


    def test_the_data_section_links_the_published_stac_browser(self):
        # The console's Data section opens /local/stac/ (published above) on the
        # atlas's catalog, on the internal and admin consoles only, after a publish.
        console = (REPO_ROOT / 'templates' / 'console_new.html').read_text()
        self.assertIn("'/local/stac/#/external/' + window.location.host", console)
        self.assertIn("'/catalog/catalog.json'", console)
        self.assertIn("(data.consoleType === 'INTERNAL' || data.consoleType === 'ADMINISTRATION')"
                      " && data.currentVersion", console)
        self.assertIn('<span>Data</span>', console)

    def test_the_admin_link_goes_to_staging(self):
        # Publishing leaves console/admin out, so ../admin/ is a 404 from a published console.
        console = (REPO_ROOT / 'templates' / 'console_new.html').read_text()
        self.assertNotIn('href="../admin/"', console)
        self.assertEqual(console.count('<a href="../../../../staging/outlets/console/admin/">Admin</a>'), 2)


class TestHelpAtlasLinks(SiteAssetsTestCase):
    """Help pages' ATLASNAME addresses, filled in from ?atlas= (help_atlas.js)."""

    def test_help_pages_load_the_published_script(self):
        self.assertIn('js/help_atlas.js', self.paths())
        template = (REPO_ROOT / 'templates' / 'help.html').read_text()
        self.assertIn('<script src="/local/js/help_atlas.js"></script>', template)

    def test_getting_started_uses_the_placeholder_the_script_fills(self):
        page = (REPO_ROOT / 'documents' / 'help' / 'getting_started.md').read_text()
        self.assertIn('`https://fireatlas.org/ATLASNAME`', page)
        self.assertIn('`ATLASNAME`.', page)
        self.assertNotIn('youratlas', page)


class TestVersionBadge(SiteAssetsTestCase):
    """The top bar's version badge: one site script, loaded by each page with a top bar."""

    PAGES = ('console_new.html', 'overlook.html')

    def test_the_script_is_published(self):
        self.assertIn('js/version_badge.js', self.paths())

    def test_every_top_bar_page_loads_it_beside_the_auth_link(self):
        for name in self.PAGES:
            page = (REPO_ROOT / 'templates' / name).read_text()
            self.assertIn('<header class="topbar">', page, name)
            self.assertIn('<script src="/local/js/version_badge.js"></script>', page, name)
            self.assertIn('<script src="/local/js/auth_link.js"></script>', page, name)
            self.assertIn('data-auth-link hidden', page, name)

    def test_the_overlook_has_no_version_row_of_its_own(self):
        page = (REPO_ROOT / 'templates' / 'overlook.html').read_text()
        script = (REPO_ROOT / 'templates' / 'js' / 'overlook.js').read_text()
        for gone in ('id="asof"', 'preview-banner'):
            self.assertNotIn(gone, page)
        for gone in ("'asof'", "'preview-banner'"):
            self.assertNotIn(gone, script)

    def test_each_page_styles_the_badge(self):
        for css in ('console_new.css', 'overlook.css'):
            text = (REPO_ROOT / 'templates' / 'css' / css).read_text()
            for cls in ('.topbar-version {', '.topbar-version-staging', '.topbar-version-older'):
                self.assertIn(cls, text, css)


class TestHelpIndex(SiteAssetsTestCase):
    """The index is help_docs' section-grouped one, manuals first."""

    def build_index(self):
        try:
            import markdown  # noqa: F401
        except ImportError:
            self.skipTest('markdown is not installed')
        site_assets.build_site_assets(self.repo, self.tmp / 'out')
        return (self.tmp / 'out' / 'documents' / 'help' / 'index.html').read_text()

    def test_pages_grouped_by_section(self):
        (self.repo / 'documents' / 'help' / 'publish.md').write_text(
            '# Publish\n<!-- audience: admin -->\n<!-- section: sharing -->\n\ntext')
        content = self.build_index()
        self.assertIn('Other', content)                       # untagged page is still listed
        self.assertIn('Sharing and Publishing Datasets', content)
        self.assertLess(content.index('publish.html'), content.index('draw_vector.html'))

    def test_manuals_section_links_one_level_up(self):
        content = self.build_index()
        self.assertIn('<h2>Manuals</h2>', content)
        self.assertIn('href="../user_manual.html"', content)

    def test_no_manuals_section_without_manuals(self):
        shutil.rmtree(self.repo)
        fixture_repo(self.repo, manuals=())
        self.assertNotIn('Manuals', self.build_index())


class TestTheRealTemplate(unittest.TestCase):
    """The published pages are one copy shared by every atlas, so the template
    may not carry an atlas name or an atlas-specific link."""

    def setUp(self):
        self.template = (REPO_ROOT / 'templates' / 'help.html').read_text()

    def test_template_has_no_atlas_placeholders(self):
        self.assertNotIn('{atlas_name}', self.template)
        self.assertNotIn('base_url', self.template)

    def test_template_still_takes_title_and_content(self):
        self.assertIn('{title}', self.template)
        self.assertIn('{content}', self.template)

    def test_back_link_replaces_the_atlas_home_button(self):
        self.assertIn('history.back()', self.template)
        self.assertNotIn('outlets/html/admin', self.template)


class TestBuild(SiteAssetsTestCase):
    def setUp(self):
        super().setUp()
        try:
            import markdown  # noqa: F401
        except ImportError:
            self.skipTest('markdown is not installed')

    def test_build_writes_every_planned_path(self):
        out = self.tmp / 'out'
        written = site_assets.build_site_assets(self.repo, out)
        for relative in written:
            self.assertTrue((out / relative).is_file(), relative)

    def test_index_lists_the_help_page_and_the_manual(self):
        out = self.tmp / 'out'
        site_assets.build_site_assets(self.repo, out)
        index = (out / 'documents' / 'help' / 'index.html').read_text()
        self.assertIn('href="draw_vector.html"', index)
        self.assertIn('href="../user_manual.html"', index)

    def test_a_removed_help_page_shows_up_as_stale(self):
        # The publish prunes what the plan no longer writes; without that a
        # deleted help page keeps being served.
        out = self.tmp / 'out'
        site_assets.build_site_assets(self.repo, out)
        planned = [key for _, key, _ in atlas_store.plan_upload(out, site_assets.SITE_PREFIX)]
        existing = planned + ['local/documents/help/removed.html']
        self.assertEqual(atlas_store.stale_keys(existing, planned),
                         ['local/documents/help/removed.html'])


if __name__ == '__main__':
    unittest.main()


class TestReleaseNotesPages(unittest.TestCase):
    """Each release letter and the index are rendered into the help system."""

    def test_letters_and_index_are_planned_and_built(self):
        import release_notes  # noqa: F401
        repo = Path(__file__).resolve().parents[2]
        entries = site_assets.plan_site_assets(repo)
        paths = {e['path'] for e in entries}
        for letter in sorted((repo / 'documents' / 'release_notes').glob('*.txt')):
            self.assertIn(f'documents/release_notes/{letter.stem}.html', paths)
        self.assertIn('documents/release_notes/index.html', paths)

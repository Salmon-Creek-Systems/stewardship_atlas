"""release_notes: the plain-text release letters as help-system pages."""
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import release_notes  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
NOTES = REPO / 'documents' / 'release_notes'
HELP = REPO / 'documents' / 'help'

LETTER = """Subject: Stewardship Atlas — Winter 2026 updates

Hi [DEPARTMENT NAME] team,

The big news.


3D VIEW: FLY A ROUTE

Pick a line and press play.

Learn more: https://fireatlas.org/local/documents/help/3d_terrain_view.html.

------------------------------------------------------------------------
Email Photo Submission
------------------------------------------------------------------------
Email a photo (see https://example.org/x).

  - One bullet that wraps
    onto a second line.

------------------------------------------------------------------------
NOT FOR SENDING — notes for Scot
------------------------------------------------------------------------
Secret notes.
"""


def test_title_headings_links_and_notes_left_out():
    title, body = release_notes.letter_markdown(LETTER, {'3d_terrain_view': '3D Terrain View'})
    assert title == 'Winter 2026 updates'
    assert 'Hi [DEPARTMENT NAME]' not in body
    assert body.startswith('The big news.')
    assert '## 3D view: Fly a route' in body
    assert '## Email Photo Submission' in body
    # A help link shows the page's title, relative; the trailing period stays text.
    assert 'Learn more: [3D Terrain View](../help/3d_terrain_view.html).' in body
    assert '(see <https://example.org/x>).' in body
    assert '  - One bullet that wraps' in body
    assert 'NOT FOR SENDING' not in body and 'Secret notes' not in body
    assert '-----' not in body


def test_period_labels():
    assert release_notes.period_label('2026-12') == 'December 2026'
    assert release_notes.period_label('2026-04-05') == 'April–May 2026'
    assert release_notes.period_label('notes') == 'notes'


def test_every_letter_renders_newest_first_and_drops_the_senders_notes():
    letters = release_notes.read_letters(NOTES, HELP)
    stems = [letter['stem'] for letter in letters]
    assert stems == sorted(stems, reverse=True)
    assert len(letters) == len(list(NOTES.glob('*.txt')))
    for letter in letters:
        assert letter['markdown'].startswith(f"# {letter['title']}\n")
        assert 'NOT FOR SENDING' not in letter['markdown']
        assert '[DEPARTMENT NAME]' not in letter['markdown']


def test_help_links_in_the_letters_name_existing_pages():
    titles = release_notes.help_titles(HELP)
    for path in NOTES.glob('*.txt'):
        for match in release_notes.URL.finditer(path.read_text(encoding='utf-8')):
            url = match.group(0).rstrip('.,;:!?')
            help_link = release_notes.HELP_URL.match(url)
            if help_link and help_link.group(1) != 'index':
                assert help_link.group(1) in titles, f"{path.name}: no help page {url}"


def test_index_lists_every_letter():
    letters = release_notes.read_letters(NOTES, HELP)
    index = release_notes.index_markdown(letters)
    for letter in letters:
        assert f"]({letter['stem']}.html)" in index

"""Release letters (documents/release_notes/*.txt) as pages in the help system.

Each letter is the plain-text email as sent, and stays the one source: this
turns it into Markdown for the styled help pages (site_assets), and builds the
index that lists them, newest first. Served at
``/local/documents/release_notes/{stem}.html`` and ``…/index.html``.

What the conversion understands, from the letters so far:

* ``Subject: …`` on the first line is the title (less "Stewardship Atlas — ").
* The greeting (``Hi …``) is dropped: it is for the email, and one letter has a
  ``[DEPARTMENT NAME]`` placeholder in it.
* Headings are either an ALL-CAPS line or a line boxed between two rules of
  dashes; both become ``##`` headings in sentence case.
* Everything from a ``NOT FOR SENDING`` block on is left out, with the rule
  above it.
* Bare URLs become links. A link to a help page shows that page's title and is
  made relative, so it works on any host.

A file's name is its period: ``2026-12`` is December 2026, ``2026-04-05``
April–May 2026.

Stdlib-only, so it is testable without the server's dependencies.
"""
import calendar
import re
from pathlib import Path

INDEX_TITLE = "What's New: Release Notes"
SUBJECT_PREFIX = re.compile(r'^Stewardship Atlas\s*[—–-]\s*')
RULE = re.compile(r'^-{20,}\s*$')
URL = re.compile(r'https?://[^\s<>()]+')
HELP_URL = re.compile(r'^https?://[^/]+/local/documents/help/([a-z0-9_]+)\.html$')

# Words an ALL-CAPS heading keeps capitalized (or spells this way) in sentence case.
SPECIAL_WORDS = {
    '3D': '3D', 'PDF': 'PDF', 'PDFS': 'PDFs', 'STAC': 'STAC', 'QR': 'QR', 'GPS': 'GPS',
    'GEOJSON': 'GeoJSON', 'INATURALIST': 'iNaturalist', 'H3': 'H3', 'MTBS': 'MTBS',
    'GOOGLE': 'Google', 'SHEETS': 'Sheets',
}


def period_label(stem: str) -> str:
    """'2026-12' -> 'December 2026'; '2026-04-05' -> 'April–May 2026'."""
    parts = stem.split('-')
    try:
        year = int(parts[0])
        months = [calendar.month_name[int(m)] for m in parts[1:]]
    except (ValueError, IndexError):
        return stem
    if not months:
        return str(year)
    return f"{'–'.join([months[0], months[-1]] if len(months) > 1 else months)} {year}"


def _sentence_case(text: str) -> str:
    words = text.strip().split()
    out = []
    capitalize_next = True
    for word in words:
        core = word.strip(':,.!?"\'()')
        special = SPECIAL_WORDS.get(core.upper())
        if special:
            word = word.replace(core, special)
        elif capitalize_next:
            word = word.capitalize()
        else:
            word = word.lower()
        out.append(word)
        capitalize_next = word.endswith(':')
    return ' '.join(out)


def _is_caps_heading(line: str) -> bool:
    text = line.strip()
    return (bool(text) and len(text) < 80 and not text.startswith('-')
            and not re.search(r'[a-z]', text) and len(re.findall(r'[A-Z]', text)) >= 3)


def _link(url: str, help_titles: dict) -> str:
    trailing = ''
    while url and url[-1] in '.,;:!?':
        trailing = url[-1] + trailing
        url = url[:-1]
    match = HELP_URL.match(url)
    if match and match.group(1) == 'index':
        return f'[All help topics](../help/index.html){trailing}'
    if match and match.group(1) in help_titles:
        return f'[{help_titles[match.group(1)]}](../help/{match.group(1)}.html){trailing}'
    return f'<{url}>{trailing}'


def letter_markdown(text: str, help_titles: dict = None) -> tuple:
    """``(title, markdown body)`` of one letter."""
    help_titles = help_titles or {}
    lines = text.splitlines()
    title = ''
    if lines and lines[0].startswith('Subject:'):
        title = SUBJECT_PREFIX.sub('', lines[0][len('Subject:'):].strip())
        lines = lines[1:]

    # Leave out the notes for the sender, and the rule that opens them.
    for i, line in enumerate(lines):
        if 'NOT FOR SENDING' in line:
            end = i - 1 if i > 0 and RULE.match(lines[i - 1]) else i
            lines = lines[:end]
            break

    out = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not out and not line.strip():
            i += 1
            continue
        if line.startswith('Hi ') and not any(l.strip() for l in out):
            i += 1
            continue
        if RULE.match(line):
            boxed = (i + 2 < len(lines) and lines[i + 1].strip()
                     and RULE.match(lines[i + 2]))
            if boxed:
                out += ['', f'## {_sentence_case(lines[i + 1])}'
                        if lines[i + 1].isupper() else f'## {lines[i + 1].strip()}', '']
                i += 3
            else:
                i += 1     # a closing rule
            continue
        previous_blank = not out or not out[-1].strip()
        if previous_blank and _is_caps_heading(line):
            out += [f'## {_sentence_case(line)}', '']
            i += 1
            continue
        out.append(URL.sub(lambda m: _link(m.group(0), help_titles), line))
        i += 1

    body = '\n'.join(out).strip() + '\n'
    body = re.sub(r'\n{3,}', '\n\n', body)
    return title, body


def help_titles(help_dir) -> dict:
    """``{stem: title}`` of the help pages, for friendly links."""
    titles = {}
    for path in sorted(Path(help_dir).glob('*.md')):
        first = path.read_text(encoding='utf-8').splitlines()[:1]
        if first and first[0].startswith('# '):
            titles[path.stem] = first[0][2:].strip()
    return titles


def read_letters(notes_dir, help_dir=None) -> list:
    """Every letter, newest first: ``{'stem', 'title', 'period', 'markdown'}``.

    ``markdown`` is the whole page, headed with the title and period.
    """
    titles = help_titles(help_dir) if help_dir else {}
    letters = []
    for path in sorted(Path(notes_dir).glob('*.txt'), reverse=True):
        title, body = letter_markdown(path.read_text(encoding='utf-8'), titles)
        title = title or period_label(path.stem)
        period = period_label(path.stem)
        letters.append({
            'stem': path.stem, 'title': title, 'period': period,
            'markdown': f'# {title}\n\n*{period}* · [All release notes](index.html)\n\n{body}',
        })
    return letters


def index_markdown(letters: list) -> str:
    """The release-notes index page, newest first."""
    lines = [f'# {INDEX_TITLE}', '',
             "What's new in Stewardship Atlas, in the update letters we send to atlas "
             "users. For how to use any of it, see the [help pages](../help/index.html).", '']
    for letter in letters:
        lines.append(f"- [{letter['title']}]({letter['stem']}.html) — {letter['period']}")
    return '\n'.join(lines) + '\n'

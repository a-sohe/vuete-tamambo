"""Load, check, change and save the master hymns.json.

No prompts and no printing: the interactive tool (apply_review.py), the
validator (validate.py) and the publisher all build on this module, so they
agree on what a valid book is and how a reviewer's change is applied.

A reviewer's change comes as one song entry from a review file
(format "vuete-tamambo-review"), or later from a Firestore suggestion
with the same shape:

    {"id": "hymn-1", "kind": "hymn", "number": 1,
     "changes": {"verses": {"original": [...], "proposed": [...]}}}

Front sections come as kind "section" with id "section-<id>".
"""
import json
import re
import unicodedata

# Raise only when the shape changes in a way older apps cannot read.
# Adding a new optional field is not such a change.
SCHEMA_VERSION = 1

LIST_KEY = {'hymn': 'hymns', 'chorus': 'choruses', 'psalm': 'psalms', 'paraphrase': 'paraphrases'}
SONG_FIELDS = {'title', 'english', 'translator', 'tune', 'scripture', 'note', 'verses', 'refrain', 'lines'}
SECTION_FIELDS = {'heading', 'paragraphs'}
COUNT_KEY = {'hymns': 'hymnCount', 'choruses': 'chorusCount', 'psalms': 'psalmCount',
             'paraphrases': 'paraphraseCount'}

# The 1947/1999 book. A published file with fewer is broken.
MIN_COUNTS = {'hymns': 325, 'choruses': 101, 'psalms': 16, 'paraphrases': 10}

# Hymns and choruses are numbered 1..N with no gaps. Psalms and paraphrases
# keep their Bible numbers (Psalm 23, Paraphrase 58), so only need to be unique.
CONTIGUOUS = {'hymns', 'choruses'}

# Front sections the app finds by id (The Book page, About this book).
SECTION_IDS = ('foreword-reprint', 'foreword', 'introduction', 'acknowledgements',
               'contents', 'lords-prayer', 'commandments', 'creed')

OPTIONAL_STRINGS = ('english', 'source', 'scripture', 'tune', 'note', 'translator',
                    'topic', 'topicEnglish', 'subtopic', 'subtopicEnglish')

# Statuses from apply_change / apply_song_review.
APPLIED = 'applied'      # the change was made
ALREADY = 'already'      # the data already says what was proposed
CONFLICT = 'conflict'    # the data no longer matches what the reviewer saw
UNKNOWN = 'unknown'      # no such song/section, or a field that may not be changed


# --- reading and writing ------------------------------------------------------

def load(path):
    """The book as a dict."""
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def dump(book):
    """The file's text: 1-space indent, real characters, LF, final newline.
    schemaVersion and dataVersion come first so they are easy to see."""
    head = {k: book[k] for k in ('schemaVersion', 'dataVersion') if k in book}
    ordered = {**head, **{k: v for k, v in book.items() if k not in head}}
    return json.dumps(ordered, ensure_ascii=False, indent=1) + '\n'


def save(book, path):
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(dump(book))


def bump_version(book):
    """Every change to the master is a new data version. Returns it."""
    book['dataVersion'] = int(book.get('dataVersion', 0)) + 1
    return book['dataVersion']


# --- search text ----------------------------------------------------------------

def search_text(*parts):
    """Same as the old Word parser built it. (The app builds its own search
    text when it loads, so this only keeps the file tidy.)"""
    s = unicodedata.normalize('NFC', ' '.join(p for p in parts if p)).lower()
    return re.sub(r'\s+', ' ', re.sub(r"[^\w\s']", ' ', s)).strip()


def refresh_search_text(song):
    body = song.get('lines') or [l for v in song.get('verses') or [] for l in v] + (song.get('refrain') or [])
    song['searchText'] = search_text(str(song['number']), song.get('title'), song.get('english'), *body)


# --- applying reviews ---------------------------------------------------------

def find_target(book, entry):
    """The song or front section a review entry is about, or None."""
    kind = entry.get('kind')
    if kind == 'section':
        section_id = str(entry.get('id', '')).removeprefix('section-')
        return next((s for s in book.get('frontMatter', []) if s.get('id') == section_id), None)
    key = LIST_KEY.get(kind)
    if key is None:
        return None
    return next((s for s in book.get(key, []) if s.get('number') == entry.get('number')), None)


def allowed_fields(entry):
    return SECTION_FIELDS if entry.get('kind') == 'section' else SONG_FIELDS


def check_change(target, field, change):
    """What applying one field's change would do, without doing it:
    APPLIED (would apply), ALREADY or CONFLICT."""
    current = target.get(field)
    if current == change.get('proposed'):
        return ALREADY
    if current != change.get('original'):
        return CONFLICT
    return APPLIED


def set_field(target, field, value, is_section):
    """Sets one field. A proposed None clears it (stored as null, e.g. no refrain)."""
    target[field] = value
    if not is_section:
        refresh_search_text(target)


def apply_song_review(book, entry):
    """Applies every field of one review entry whose original still matches.
    Returns [(field, status, reason)]; reason is '' unless something is wrong.
    Safe to run twice: a change already made comes back as ALREADY."""
    target = find_target(book, entry)
    if target is None:
        return [('*', UNKNOWN, f"{entry.get('id')}: not in the hymn data")]
    is_section = entry.get('kind') == 'section'
    fields = allowed_fields(entry)
    results = []
    for field, change in (entry.get('changes') or {}).items():
        if field not in fields:
            results.append((field, UNKNOWN, f'{field!r} may not be changed'))
            continue
        status = check_change(target, field, change)
        if status == APPLIED:
            set_field(target, field, change.get('proposed'), is_section)
            results.append((field, APPLIED, ''))
        elif status == CONFLICT:
            results.append((field, CONFLICT, 'the text has changed since the reviewer saw it'))
        else:
            results.append((field, ALREADY, ''))
    return results


# --- checking -------------------------------------------------------------------

def _is_text(v):
    return isinstance(v, str) and v.strip() != ''


def _lines_problem(lines):
    """None if lines is a non-empty list of non-empty strings."""
    if not isinstance(lines, list) or not lines:
        return 'is empty or not a list'
    bad = [i + 1 for i, l in enumerate(lines) if not _is_text(l)]
    return f'has empty or non-text line(s) {bad}' if bad else None


def validate(book, min_counts=MIN_COUNTS):
    """Every problem found, as readable strings. An empty list means the
    book is safe to publish and for the app to show."""
    problems = []
    p = problems.append

    if not isinstance(book, dict):
        return ['the file is not a JSON object']
    if book.get('schemaVersion') != SCHEMA_VERSION:
        p(f"schemaVersion is {book.get('schemaVersion')!r}, expected {SCHEMA_VERSION}")
    dv = book.get('dataVersion')
    if not isinstance(dv, int) or isinstance(dv, bool) or dv < 1:
        p(f'dataVersion is {dv!r}, expected a whole number of at least 1')
    for key in ('title', 'language', 'sourceEdition'):
        if not _is_text(book.get(key)):
            p(f'{key} is missing')

    for key, minimum in min_counts.items():
        songs = book.get(key)
        if not isinstance(songs, list):
            p(f'{key} is missing')
            continue
        if len(songs) < minimum:
            p(f'{key}: {len(songs)} found, at least {minimum} expected')
        count_key = COUNT_KEY[key]
        if count_key in book and book[count_key] != len(songs):
            p(f'{count_key} says {book[count_key]} but there are {len(songs)} {key}')

        numbers = [s.get('number') if isinstance(s, dict) else None for s in songs]
        if any(not isinstance(n, int) or isinstance(n, bool) for n in numbers):
            p(f'{key}: an entry has no whole-number "number"')
            continue
        dupes = sorted({n for n in numbers if numbers.count(n) > 1})
        if dupes:
            p(f'{key}: duplicate number(s) {dupes}')
        if any(n < 1 for n in numbers):
            p(f'{key}: a number below 1')
        if key in CONTIGUOUS:
            missing = sorted(set(range(1, max(numbers, default=0) + 1)) - set(numbers))
            if missing:
                p(f'{key}: missing number(s) {missing}')

        for s in songs:
            where = f"{key} {s['number']}"
            # Psalms and paraphrases have no title in the book (null).
            if s.get('title') is not None and not isinstance(s['title'], str):
                p(f'{where}: title is not text')
            if key in CONTIGUOUS and not _is_text(s.get('title')):
                p(f'{where}: has no title')
            for f in OPTIONAL_STRINGS:
                if s.get(f) is not None and not isinstance(s[f], str):
                    p(f'{where}: {f} is not text')
            if key == 'choruses':
                why = _lines_problem(s.get('lines'))
                if why:
                    p(f'{where}: lines {why}')
                continue
            verses = s.get('verses')
            if not isinstance(verses, list) or not verses:
                p(f'{where}: has no verses')
            else:
                for i, v in enumerate(verses):
                    why = _lines_problem(v)
                    if why:
                        p(f'{where}: verse {i + 1} {why}')
            if s.get('refrain') is not None:
                why = _lines_problem(s['refrain'])
                if why:
                    p(f'{where}: refrain {why} (use null for no refrain)')

    sections = book.get('frontMatter')
    if not isinstance(sections, list):
        p('frontMatter is missing')
    else:
        ids = [s.get('id') for s in sections if isinstance(s, dict)]
        for sid in SECTION_IDS:
            if sid not in ids:
                p(f'front section {sid!r} is missing')
        for s in sections:
            paragraphs = s.get('paragraphs') if isinstance(s, dict) else None
            if not isinstance(paragraphs, list) or not all(
                    isinstance(q, dict) and isinstance(q.get('style'), str) and isinstance(q.get('text'), str)
                    for q in paragraphs):
                p(f"front section {s.get('id') if isinstance(s, dict) else '?'!r}: paragraphs are malformed")

    return problems

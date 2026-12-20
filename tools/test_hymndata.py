"""Tests for hymndata (standard library only).

    py -m unittest discover -s tools -p "test_*.py"
"""
import copy
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hymndata  # noqa: E402
from hymndata import ALREADY, APPLIED, CONFLICT, UNKNOWN  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
MASTER = os.path.join(HERE, '..', 'data', 'hymns.json')

SMALL = {'hymns': 2, 'choruses': 1, 'psalms': 1, 'paraphrases': 1}


def small_book():
    """A tiny but valid book (checked against SMALL instead of the real counts)."""
    return {
        'schemaVersion': 1, 'dataVersion': 3,
        'title': 'Test', 'language': 'Tamambo', 'sourceEdition': '1999',
        'frontMatter': [{'id': sid, 'heading': sid.upper(), 'paragraphs': [{'style': 'Body Text', 'text': 'x'}]}
                        for sid in hymndata.SECTION_IDS],
        'hymns': [
            {'number': 1, 'title': 'ONE', 'verses': [['a b', 'c d'], ['e f']], 'refrain': ['r r']},
            {'number': 2, 'title': 'TWO', 'verses': [['g h']], 'refrain': None},
        ],
        'choruses': [{'number': 1, 'title': 'CH', 'lines': ['l one', 'l two']}],
        'psalms': [{'number': 23, 'title': None, 'verses': [['p']], 'refrain': None}],
        'paraphrases': [{'number': 58, 'title': None, 'verses': [['q']], 'refrain': None}],
    }


def entry(kind, number, **changes):
    return {'id': f'{kind}-{number}', 'kind': kind, 'number': number,
            'changes': {f: {'original': o, 'proposed': p} for f, (o, p) in changes.items()}}


class ApplyTest(unittest.TestCase):
    def test_applies_when_original_matches_and_rebuilds_search_text(self):
        book = small_book()
        new_verses = [['a b', 'c D fixed'], ['e f']]
        res = hymndata.apply_song_review(book, entry('hymn', 1, verses=([['a b', 'c d'], ['e f']], new_verses)))
        self.assertEqual(res, [('verses', APPLIED, '')])
        self.assertEqual(book['hymns'][0]['verses'], new_verses)
        self.assertIn('fixed', book['hymns'][0]['searchText'])

    def test_conflict_when_text_moved_on_leaves_data_alone(self):
        book = small_book()
        before = copy.deepcopy(book)
        res = hymndata.apply_song_review(book, entry('hymn', 1, title=('OLD', 'NEW')))
        self.assertEqual(res[0][:2], ('title', CONFLICT))
        self.assertEqual(book, before)

    def test_running_twice_is_safe(self):
        book = small_book()
        e = entry('chorus', 1, lines=(['l one', 'l two'], ['l one', 'l 2']))
        self.assertEqual(hymndata.apply_song_review(book, e)[0][1], APPLIED)
        self.assertEqual(hymndata.apply_song_review(book, e)[0][1], ALREADY)

    def test_two_reviewers_same_line_second_is_conflict(self):
        book = small_book()
        first = entry('hymn', 2, title=('TWO', 'TOO'))
        second = entry('hymn', 2, title=('TWO', 'TWO!'))
        self.assertEqual(hymndata.apply_song_review(book, first)[0][1], APPLIED)
        self.assertEqual(hymndata.apply_song_review(book, second)[0][1], CONFLICT)
        self.assertEqual(book['hymns'][1]['title'], 'TOO')

    def test_proposed_null_clears_refrain(self):
        book = small_book()
        hymndata.apply_song_review(book, entry('hymn', 1, refrain=(['r r'], None)))
        self.assertIsNone(book['hymns'][0]['refrain'])
        self.assertEqual(hymndata.validate(book, SMALL), [])

    def test_psalm_found_by_bible_number(self):
        book = small_book()
        res = hymndata.apply_song_review(book, entry('psalm', 23, verses=([['p']], [['p2']])))
        self.assertEqual(res[0][1], APPLIED)

    def test_front_section(self):
        book = small_book()
        e = {'id': 'section-creed', 'kind': 'section', 'number': 4,
             'changes': {'heading': {'original': 'CREED', 'proposed': 'Creed'}}}
        self.assertEqual(hymndata.apply_song_review(book, e)[0][1], APPLIED)
        self.assertEqual(hymndata.find_target(book, e)['heading'], 'Creed')
        self.assertNotIn('searchText', hymndata.find_target(book, e))

    def test_unknown_song_and_forbidden_field(self):
        book = small_book()
        self.assertEqual(hymndata.apply_song_review(book, entry('hymn', 99, title=('a', 'b')))[0][1], UNKNOWN)
        self.assertEqual(hymndata.apply_song_review(book, entry('hymn', 1, topic=(None, 'X')))[0][1], UNKNOWN)
        self.assertNotIn('topic', book['hymns'][0])


class ValidateTest(unittest.TestCase):
    def assertProblem(self, book, text):
        problems = hymndata.validate(book, SMALL)
        self.assertTrue(any(text in p for p in problems), problems)

    def test_small_book_is_valid(self):
        self.assertEqual(hymndata.validate(small_book(), SMALL), [])

    def test_catches_broken_books(self):
        b = small_book(); b['hymns'].pop()
        self.assertProblem(b, 'at least 2 expected')
        b = small_book(); b['hymns'][1]['number'] = 3
        self.assertProblem(b, 'missing number(s) [2]')
        b = small_book(); b['hymns'][1]['number'] = 1
        self.assertProblem(b, 'duplicate number(s) [1]')
        b = small_book(); b['hymns'][0]['verses'][1] = []
        self.assertProblem(b, 'verse 2 is empty')
        b = small_book(); b['hymns'][0]['refrain'] = []
        self.assertProblem(b, 'use null')
        b = small_book(); b['choruses'][0]['lines'][0] = ' '
        self.assertProblem(b, 'empty or non-text line(s) [1]')
        b = small_book(); b['frontMatter'].pop()
        self.assertProblem(b, "'creed' is missing")
        b = small_book(); b['schemaVersion'] = 2
        self.assertProblem(b, 'schemaVersion')
        b = small_book(); del b['dataVersion']
        self.assertProblem(b, 'dataVersion')
        b = small_book(); b['hymnCount'] = 7
        self.assertProblem(b, 'hymnCount says 7')

    def test_master_file_is_valid(self):
        self.assertEqual(hymndata.validate(hymndata.load(MASTER)), [])


class SaveTest(unittest.TestCase):
    def test_round_trip_keeps_layout_and_puts_versions_first(self):
        book = small_book()
        book = {k: book[k] for k in reversed(list(book))}  # versions last
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'h.json')
            hymndata.save(book, path)
            with open(path, encoding='utf-8', newline='') as f:
                raw = f.read()
        self.assertTrue(raw.startswith('{\n "schemaVersion": 1,\n "dataVersion": 3,'))
        self.assertNotIn('\r', raw)
        self.assertTrue(raw.endswith('}\n'))

    def test_master_is_saved_exactly_as_dump_writes_it(self):
        with open(MASTER, encoding='utf-8', newline='') as f:
            raw = f.read()
        self.assertEqual(raw, hymndata.dump(hymndata.load(MASTER)))

    def test_bump_version(self):
        book = small_book()
        self.assertEqual(hymndata.bump_version(book), 4)


if __name__ == '__main__':
    unittest.main()

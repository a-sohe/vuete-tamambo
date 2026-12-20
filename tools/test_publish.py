"""Tests for publish.py (standard library only).

    py -m unittest discover -s tools -p "test_*.py"
"""
import datetime
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hymndata  # noqa: E402
import publish  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
MASTER = os.path.join(HERE, '..', 'data', 'hymns.json')
NOON = datetime.datetime(2026, 12, 20, 12, 0, tzinfo=datetime.timezone.utc)


class PublishTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        shutil.copy(MASTER, os.path.join(self.dir, 'hymns.json'))
        self.hymns = os.path.join(self.dir, 'hymns.json')

    def read(self, name):
        with open(os.path.join(self.dir, name), 'rb') as f:
            return f.read()

    def version(self):
        return json.loads(self.read('version.json'))

    def change(self, title, bump=True):
        book = hymndata.load(self.hymns)
        book['hymns'][0]['title'] = title
        if bump:
            hymndata.bump_version(book)
        hymndata.save(book, self.hymns)
        return book['dataVersion']

    def test_writes_version_json_the_app_can_check(self):
        n, changed = publish.publish(self.dir, NOON)
        self.assertTrue(changed)
        raw = self.read('hymns.json')
        info = self.version()
        self.assertEqual(info['dataVersion'], n)
        self.assertEqual(info['schemaVersion'], 1)
        self.assertEqual(info['sha256'], hashlib.sha256(raw).hexdigest())
        self.assertEqual(info['size'], len(raw))
        self.assertEqual(info['publishedAt'], '2026-12-20T12:00:00Z')
        self.assertEqual(self.read(f'archive/hymns-v{n}.json'), raw)
        self.assertEqual(publish.check(self.dir), [])

    def test_running_again_changes_nothing(self):
        publish.publish(self.dir, NOON)
        before = self.read('version.json')
        _, changed = publish.publish(self.dir, NOON + datetime.timedelta(hours=1))
        self.assertFalse(changed)
        self.assertEqual(self.read('version.json'), before)

    def test_changed_text_needs_a_new_version(self):
        publish.publish(self.dir, NOON)
        self.change('SNEAKY EDIT', bump=False)
        with self.assertRaisesRegex(publish.PublishError, 'Raise dataVersion'):
            publish.publish(self.dir, NOON)
        self.assertTrue(publish.check(self.dir))  # --check notices too

    def test_a_new_version_publishes_and_keeps_the_old_copy(self):
        first, _ = publish.publish(self.dir, NOON)
        second = self.change('FIXED')
        n, changed = publish.publish(self.dir, NOON)
        self.assertEqual((n, changed), (second, True))
        self.assertTrue(os.path.exists(os.path.join(self.dir, 'archive', f'hymns-v{first}.json')))
        self.assertEqual(publish.check(self.dir), [])

    def test_version_may_not_go_down(self):
        self.change('NEWER')
        publish.publish(self.dir, NOON)
        book = hymndata.load(self.hymns)
        book['dataVersion'] -= 1
        hymndata.save(book, self.hymns)
        with self.assertRaisesRegex(publish.PublishError, 'lower than the published'):
            publish.publish(self.dir, NOON)

    def test_rollback_publishes_old_text_as_the_next_version(self):
        first, _ = publish.publish(self.dir, NOON)
        old_title = hymndata.load(self.hymns)['hymns'][0]['title']
        second = self.change('A MISTAKE')
        publish.publish(self.dir, NOON)
        n, _ = publish.rollback(first, self.dir, NOON)
        self.assertEqual(n, second + 1)
        book = hymndata.load(self.hymns)
        self.assertEqual(book['hymns'][0]['title'], old_title)
        self.assertEqual(self.version()['dataVersion'], second + 1)
        self.assertEqual(publish.check(self.dir), [])

    def test_refuses_a_broken_book_or_odd_layout(self):
        book = hymndata.load(self.hymns)
        book['hymns'].pop()
        hymndata.save(book, self.hymns)
        with self.assertRaisesRegex(publish.PublishError, 'problems'):
            publish.publish(self.dir, NOON)
        shutil.copy(MASTER, self.hymns)
        with open(self.hymns, 'w', encoding='utf-8') as f:
            json.dump(hymndata.load(MASTER), f)  # valid, but not the standard layout
        with self.assertRaisesRegex(publish.PublishError, 'standard layout'):
            publish.publish(self.dir, NOON)


if __name__ == '__main__':
    unittest.main()

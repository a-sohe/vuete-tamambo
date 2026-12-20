"""Tests for the deciding part of publish_suggestions.py (no Firestore, no git)."""
import copy
import json
import os
import unittest

import hymndata
import publish_suggestions as ps

HYMNS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'hymns.json')


def suggestion(sid, book, *, number=73, line=0, to='A CORRECTED LINE', original=None,
               status='approved', replaces=None, created='2026-12-20T09:00:00Z'):
    lines = next(c for c in book['choruses'] if c['number'] == number)['lines']
    before = list(original if original is not None else lines)
    after = list(lines)
    after[line] = to
    s = {'id': sid, 'songId': f'chorus-{number}', 'kind': 'chorus', 'number': number, 'title': 'x',
         'changes': json.dumps({'lines': {'original': before, 'proposed': after}}),
         'status': status, 'createdAt': created}
    if replaces:
        s['replaces'] = replaces
    return s


class PublishSuggestionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = hymndata.load(HYMNS)

    def chorus(self, book, number=73):
        return next(c for c in book['choruses'] if c['number'] == number)

    def test_applies_and_leaves_the_input_alone(self):
        before = copy.deepcopy(self.book)
        new, results = ps.plan(self.book, [suggestion('a', self.book)])
        self.assertEqual(self.chorus(new)['lines'][0], 'A CORRECTED LINE')
        self.assertEqual(results, [{'id': 'a', 'songId': 'chorus-73', 'changed': True, 'note': '',
                                    'outcome': 'published'}])
        self.assertEqual(self.book, before)

    def test_a_conflict_applies_nothing_of_that_suggestion(self):
        stale = list(self.chorus(self.book)['lines'])
        stale[2] = 'what the reviewer saw'
        new, results = ps.plan(self.book, [suggestion('a', self.book, original=stale)])
        self.assertEqual(new, self.book)
        self.assertEqual(results[0]['outcome'], 'conflict')
        self.assertIn('lines', results[0]['note'])
        self.assertFalse(results[0]['changed'])

    def test_already_in_the_text_counts_as_published_without_a_change(self):
        current = self.chorus(self.book)['lines'][0]
        old = list(self.chorus(self.book)['lines'])
        old[0] = 'old'
        _, results = ps.plan(self.book, [suggestion('a', self.book, to=current, original=old)])
        self.assertEqual(results[0]['outcome'], 'published')
        self.assertFalse(results[0]['changed'])

    def test_running_twice_is_safe(self):
        s = suggestion('a', self.book)
        once, _ = ps.plan(self.book, [s])
        twice, results = ps.plan(once, [s])
        self.assertEqual(once, twice)
        self.assertEqual(results[0]['outcome'], 'published')
        self.assertFalse(results[0]['changed'])

    def test_two_approvals_of_the_same_line_the_second_conflicts(self):
        a = suggestion('a', self.book, to='FIRST', created='2026-12-20T09:00:00Z')
        b = suggestion('b', self.book, to='SECOND', created='2026-12-20T10:00:00Z')
        new, results = ps.plan(self.book, ps.to_publish([b, a]))
        self.assertEqual(self.chorus(new)['lines'][0], 'FIRST')
        self.assertEqual([r['outcome'] for r in results], ['published', 'conflict'])

    def test_unreadable_or_unknown_songs_conflict(self):
        bad = {'id': 'x', 'songId': 'chorus-73', 'kind': 'chorus', 'number': 73, 'changes': 'not json'}
        missing = suggestion('y', self.book)
        missing.update(number=999, songId='chorus-999')
        new, results = ps.plan(self.book, [bad, missing])
        self.assertEqual(new, self.book)
        self.assertEqual([r['outcome'] for r in results], ['conflict', 'conflict'])

    def test_to_publish_skips_replaced_and_unapproved(self):
        old = suggestion('old', self.book)
        newer = suggestion('new', self.book, status='pending', replaces='old')
        other = suggestion('other', self.book, number=1, created='2026-12-19T00:00:00Z')
        rejected = suggestion('r', self.book, status='rejected')
        self.assertEqual([s['id'] for s in ps.to_publish([old, newer, other, rejected])], ['other'])

    def test_commit_message_names_songs_only(self):
        results = [{'songId': 'hymn-45', 'outcome': 'published', 'changed': True},
                   {'songId': 'chorus-3', 'outcome': 'published', 'changed': True},
                   {'songId': 'chorus-9', 'outcome': 'published', 'changed': False},
                   {'songId': 'hymn-1', 'outcome': 'conflict', 'changed': False}]
        self.assertEqual(ps.commit_message(4, results), 'Hymn data version 4: chorus-3, hymn-45')


class AlertsTest(unittest.TestCase):
    def test_new_waiting_skips_notified_replaced_and_decided(self):
        s = [{'id': 'a', 'status': 'pending', 'songId': 'hymn-1'},
             {'id': 'b', 'status': 'pending', 'songId': 'hymn-2', 'notifiedAt': '2026-12-20'},
             {'id': 'c', 'status': 'approved', 'songId': 'hymn-3'},
             {'id': 'd', 'status': 'pending', 'songId': 'hymn-4'},
             {'id': 'e', 'status': 'pending', 'songId': 'hymn-4', 'replaces': 'd'}]
        self.assertEqual([x['id'] for x in ps.new_waiting(s)], ['a', 'e'])

    def test_waiting_alert_has_song_numbers_and_no_names(self):
        a = ps.waiting_alert([{'id': 'x', 'songId': 'chorus-12', 'reviewerName': 'Ana Reviewer'},
                              {'id': 'y', 'songId': 'section-creed', 'reviewerName': 'Ana Reviewer'}])
        self.assertEqual(a['title'], '2 corrections waiting for approval')
        self.assertTrue(a['message'].startswith('Chorus 12, Section creed.'))
        self.assertNotIn('Ana', a['title'] + a['message'])
        self.assertEqual(ps.waiting_alert([{'id': 'x', 'songId': 'hymn-45'}])['title'],
                         '1 correction waiting for approval')

    def test_long_lists_are_shortened(self):
        self.assertEqual(ps.labels([f'hymn-{i}' for i in range(1, 11)], most=2), 'Hymn 1, Hymn 10 and 8 more')

    def test_published_alert(self):
        a = ps.published_alert(3, [{'songId': 'chorus-1', 'outcome': 'published'},
                                   {'songId': 'chorus-2', 'outcome': 'conflict'}])
        self.assertEqual(a['title'], 'Published hymn texts version 3')
        self.assertIn('In the app: Chorus 1.', a['message'])
        self.assertIn('Could not apply (text changed): Chorus 2.', a['message'])
        only_conflict = ps.published_alert(3, [{'songId': 'chorus-2', 'outcome': 'conflict'}])
        self.assertEqual(only_conflict['title'], 'Corrections could not be published')

    def test_without_a_topic_nothing_is_sent(self):
        self.assertFalse(ps.Alerts('').send({'title': 't', 'message': 'm', 'tags': 'x'}))

    def test_sends_to_the_topic_and_survives_a_dead_server(self):
        import http.server
        import threading
        got = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers['Content-Length'])).decode('utf-8')
                got.append((self.path, self.headers['Title'], self.headers['Tags'], body))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f'http://127.0.0.1:{server.server_port}'
            ok = ps.Alerts('topic-abc', server=url).send({'title': 'Hello', 'message': 'Chorus 1.', 'tags': 'pencil'})
            self.assertTrue(ok)
            self.assertEqual(got, [('/topic-abc', 'Hello', 'pencil', 'Chorus 1.')])
            self.assertTrue(ps.Alerts('topic-abc', server=url, dry_run=True).send(
                {'title': 'Dry', 'message': 'm', 'tags': 'x'}))
            self.assertEqual(len(got), 1)  # a dry run sends nothing
        finally:
            server.shutdown()
            server.server_close()
        dead = ps.Alerts('topic-abc', server='http://127.0.0.1:9')  # nothing listens there
        self.assertFalse(dead.send({'title': 't', 'message': 'm', 'tags': 'x'}))


if __name__ == '__main__':
    unittest.main()

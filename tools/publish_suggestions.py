"""Publishes the corrections approved in the reviewer app. The GitHub
Action "Publish approved corrections" runs this every hour, and when you
press Run workflow.

    python tools/publish_suggestions.py            # what the Action runs
    python tools/publish_suggestions.py --dry-run  # show what it would do; change nothing

What it does:
  1. Reads the approved suggestions from Firestore (suggestions/{id}, status
     'approved'), oldest first. One that a newer review of the same song
     replaces is left alone; the editor's next decision closes it.
  2. Applies each with hymndata.apply_song_review, all of it or none of it:
     if any field no longer matches what the reviewer saw, nothing of that
     suggestion goes in and it is marked 'conflict' with the reason.
  3. If the text changed: raises dataVersion once, validates the book,
     saves data/hymns.json, runs publish.py, commits (song ids only, never
     names) and pushes. Pushing is what publishes (GitHub Pages).
  4. Only after the push: marks each suggestion 'published' (with the
     version) or 'conflict', and sets each published song's lock to
     verified. If this step fails, the next run finds the text already in
     place and just marks it ("already" counts as done).

Alerts: if the NTFY_TOPIC secret is set, it also pushes an alert to the
editor's phone (ntfy.sh) when new suggestions are waiting for approval
(once per suggestion: it then sets their notifiedAt) and after publishing.
Alerts hold song numbers only, never names.

Needs `pip install google-cloud-firestore` and, in FIREBASE_SERVICE_ACCOUNT,
the text of a service account key for the Firebase project. For tests,
set FIRESTORE_EMULATOR_HOST instead (and optionally FIRESTORE_PROJECT).
"""
import argparse
import copy
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hymndata  # noqa: E402
import publish  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HYMNS = os.path.join(ROOT, 'data', 'hymns.json')
PUBLISHER = 'Publisher'


# --- deciding (no Firestore, no git: unit-tested) -------------------------------

def entry_of(s):
    """A suggestion as a review-file entry, for hymndata.apply_song_review."""
    try:
        changes = json.loads(s.get('changes') or '{}')
    except ValueError:
        changes = None
    return {'id': s.get('songId'), 'kind': s.get('kind'), 'number': s.get('number'),
            'title': s.get('title'), 'changes': changes if isinstance(changes, dict) else None}


def to_publish(suggestions):
    """The approved suggestions to apply, oldest first: not the ones a newer
    suggestion (in [suggestions], any status) replaces."""
    replaced = {s.get('replaces') for s in suggestions if s.get('replaces')}
    todo = [s for s in suggestions if s.get('status') == 'approved' and s['id'] not in replaced]
    return sorted(todo, key=lambda s: (str(s.get('createdAt') or ''), s['id']))


def plan(book, suggestions):
    """Applies [suggestions] to a copy of [book]. Returns (new_book, results),
    where each result is {'id', 'songId', 'outcome': 'published' | 'conflict',
    'changed': bool, 'note': str}. [book] itself is not changed."""
    book = copy.deepcopy(book)
    results = []
    for s in suggestions:
        entry = entry_of(s)
        result = {'id': s['id'], 'songId': s.get('songId'), 'changed': False, 'note': ''}
        if entry['changes'] is None:
            results.append({**result, 'outcome': 'conflict', 'note': 'the suggestion could not be read'})
            continue
        trial = copy.deepcopy(book)
        outcome = hymndata.apply_song_review(trial, entry)
        problems = [f'{field}: {reason}' for field, status, reason in outcome
                    if status in (hymndata.CONFLICT, hymndata.UNKNOWN)]
        if problems:
            results.append({**result, 'outcome': 'conflict', 'note': '; '.join(problems)})
            continue
        changed = any(status == hymndata.APPLIED for _, status, _ in outcome)
        if changed:
            book = trial
        results.append({**result, 'outcome': 'published', 'changed': changed})
    return book, results


def commit_message(version, results):
    ids = sorted({r['songId'] for r in results if r['outcome'] == 'published' and r['changed']})
    return f"Hymn data version {version}: {', '.join(ids)}"


# --- alerts (ntfy) ----------------------------------------------------------------
# Pushed to the editor's phone through ntfy.sh, on the topic in the
# NTFY_TOPIC secret. Anyone who learned the topic name could read them, so
# they hold song numbers and counts only, never names or text.

KIND_LABEL = {'hymn': 'Hymn', 'chorus': 'Chorus', 'psalm': 'Psalm', 'paraphrase': 'Paraphrase'}


def label(song_id):
    """'chorus-12' -> 'Chorus 12'; 'section-creed' -> 'Section creed'."""
    kind, _, rest = str(song_id).partition('-')
    if kind == 'section':
        return f'Section {rest}'
    return f'{KIND_LABEL.get(kind, kind.title())} {rest}'


def labels(song_ids, most=8):
    names = [label(i) for i in sorted(set(song_ids))]
    return ', '.join(names[:most]) + (f' and {len(names) - most} more' if len(names) > most else '')


def new_waiting(suggestions):
    """Pending suggestions the editor hasn't been told about (not ones a
    newer suggestion replaces)."""
    replaced = {s.get('replaces') for s in suggestions if s.get('replaces')}
    return [s for s in suggestions
            if s.get('status') == 'pending' and not s.get('notifiedAt') and s['id'] not in replaced]


def waiting_alert(waiting):
    n = len(waiting)
    return {
        'title': f"{n} correction{'' if n == 1 else 's'} waiting for approval",
        'message': f"{labels(s.get('songId') for s in waiting)}. "
                   'Reviewer app: Reviews tab, Approve corrections.',
        'tags': 'pencil',
    }


def published_alert(version, results):
    published = [r['songId'] for r in results if r['outcome'] == 'published']
    conflicts = [r['songId'] for r in results if r['outcome'] == 'conflict']
    parts = []
    if published:
        parts.append(f'In the app: {labels(published)}.')
    if conflicts:
        parts.append(f'Could not apply (text changed): {labels(conflicts)}. '
                     'The reviewers are asked to look again.')
    return {
        'title': f'Published hymn texts version {version}' if published else 'Corrections could not be published',
        'message': ' '.join(parts),
        'tags': 'white_check_mark' if not conflicts else 'warning',
    }


class Alerts:
    """Sends alerts to ntfy.sh/<topic>. With no topic, or in a dry run, it
    only prints them. send() returns True if the alert went (or would have)."""

    def __init__(self, topic, dry_run=False, server='https://ntfy.sh'):
        self.topic, self.dry_run, self.server = topic, dry_run, server

    def send(self, alert):
        print(f"Alert: {alert['title']}: {alert['message']}")
        if not self.topic:
            print('  (NTFY_TOPIC is not set, so it was not sent)')
            return False
        if self.dry_run:
            return True
        import urllib.request
        req = urllib.request.Request(
            f'{self.server}/{self.topic}', data=alert['message'].encode('utf-8'), method='POST',
            headers={'Title': alert['title'], 'Tags': alert['tags']})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return 200 <= resp.status < 300
        except OSError as e:  # an alert that fails must not stop publishing
            print(f'::warning::Could not send the alert: {e}')
            return False


# --- Firestore ------------------------------------------------------------------

def client():
    from google.cloud import firestore  # only the publisher needs it
    if os.environ.get('FIRESTORE_EMULATOR_HOST'):
        from google.auth.credentials import AnonymousCredentials
        return firestore.Client(project=os.environ.get('FIRESTORE_PROJECT', 'demo-vuete-tamambo'),
                                credentials=AnonymousCredentials())
    key = os.environ.get('FIREBASE_SERVICE_ACCOUNT', '').strip()
    if not key:
        return None
    from google.oauth2 import service_account
    info = json.loads(key)
    creds = service_account.Credentials.from_service_account_info(info)
    return firestore.Client(project=info['project_id'], credentials=creds)


def fetch(db):
    """Approved and pending suggestions (pending ones only matter for what
    they replace), as dicts with 'id'."""
    from google.cloud.firestore_v1.base_query import FieldFilter
    docs = db.collection('suggestions').where(filter=FieldFilter('status', 'in', ['approved', 'pending'])).stream()
    return [{**d.to_dict(), 'id': d.id} for d in docs]


def mark_notified(db, waiting):
    from google.cloud import firestore
    batch = db.batch()
    for i, s in enumerate(waiting, 1):
        batch.update(db.collection('suggestions').document(s['id']), {'notifiedAt': firestore.SERVER_TIMESTAMP})
        if i % 400 == 0:
            batch.commit()
            batch = db.batch()
    batch.commit()


def mark(db, version, results, suggestions):
    from google.cloud import firestore
    by_id = {s['id']: s for s in suggestions}
    batch = db.batch()
    n = 0
    for r in results:
        ref = db.collection('suggestions').document(r['id'])
        if r['outcome'] == 'published':
            batch.update(ref, {'status': 'published', 'publishedVersion': version,
                               'publishedAt': firestore.SERVER_TIMESTAMP})
            s = by_id[r['id']]
            batch.set(db.collection('locks').document(r['songId']), {
                'email': s.get('reviewerEmail', ''),
                'name': s.get('reviewerName', ''),
                'status': 'reviewed',
                'verified': True,
                'verifiedAt': firestore.SERVER_TIMESTAMP,
                'verifiedBy': PUBLISHER,
            }, merge=True)
        else:
            batch.update(ref, {'status': 'conflict', 'publishNote': r['note'][:1000],
                               'publishedAt': firestore.SERVER_TIMESTAMP})
        n += 2
        if n >= 400:  # a batch holds up to 500 writes
            batch.commit()
            batch, n = db.batch(), 0
    batch.commit()


# --- git --------------------------------------------------------------------------

def git(*args):
    subprocess.run(['git', *args], cwd=ROOT, check=True)


def commit_and_push(message):
    git('add', 'data')
    git('commit', '-m', message)
    git('push')


# --- main -------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--dry-run', action='store_true', help='show what would happen; change nothing')
    args = ap.parse_args(argv)

    db = client()
    if db is None:
        print('::warning::FIREBASE_SERVICE_ACCOUNT is not set, so there is nothing to read. '
              'Add the key as a repository secret (see data/README.md).')
        return 0

    suggestions = fetch(db)
    alert = Alerts(os.environ.get('NTFY_TOPIC', '').strip(), dry_run=args.dry_run,
                   server=os.environ.get('NTFY_SERVER', 'https://ntfy.sh'))  # NTFY_SERVER: tests only

    waiting = new_waiting(suggestions)
    if waiting:
        print(f'{len(waiting)} new suggestion(s) waiting for approval.')
        if alert.send(waiting_alert(waiting)) and not args.dry_run:
            mark_notified(db, waiting)

    todo = to_publish(suggestions)
    if not todo:
        print('Nothing approved to publish.')
        return 0

    book = hymndata.load(HYMNS)
    new_book, results = plan(book, todo)
    for r in results:
        what = 'changes the text' if r['changed'] else 'already in the text'
        print(f"{r['songId']}: {r['outcome']}" + (f" ({what})" if r['outcome'] == 'published' else f" - {r['note']}"))

    version = book['dataVersion']
    if any(r['changed'] for r in results):
        version = hymndata.bump_version(new_book)
        problems = hymndata.validate(new_book)
        if problems:
            print('The corrected book fails its checks, so nothing was published:', *problems, sep='\n  ')
            return 1
        if args.dry_run:
            print(f'Dry run: would publish version {version} and push. Nothing changed.')
            return 0
        hymndata.save(new_book, HYMNS)
        publish.publish()
        commit_and_push(commit_message(version, results))
        print(f'Published hymn data version {version}.')
    elif args.dry_run:
        print('Dry run: no text to change. Nothing changed.')
        return 0

    mark(db, version, results, suggestions)
    print(f'Marked {len(results)} suggestion(s).')
    alert.send(published_alert(version, results))
    return 0


if __name__ == '__main__':
    sys.exit(main())

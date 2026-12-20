"""Get data/ ready to publish: write version.json and keep a copy of every
version for rollback. The apps read data/version.json and data/hymns.json
from GitHub Pages; pushing to GitHub is what publishes.

    py tools/publish.py                  # after changing data/hymns.json
    py tools/publish.py --check          # are version.json and the archive in step? (changes nothing)
    py tools/publish.py --rollback-to 3  # publish version 3's text again, as a new version

What it does:
  1. Checks data/hymns.json (the same checks as validate.py and the app).
  2. Refuses if the text changed but dataVersion did not go up (phones would
     never fetch it), or if dataVersion went down.
  3. Writes data/archive/hymns-v<N>.json, an exact copy of this version.
  4. Writes data/version.json: schemaVersion, dataVersion, publishedAt, and
     the SHA-256 and size of hymns.json's bytes, which the app checks.

Rollback never lowers the number: phones only take a higher dataVersion,
so the old text goes out as the next version.
"""
import argparse
import datetime
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hymndata  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'data')


class PublishError(Exception):
    pass


def paths(data_dir):
    return (os.path.join(data_dir, 'hymns.json'), os.path.join(data_dir, 'version.json'),
            os.path.join(data_dir, 'archive'))


def archive_path(archive_dir, version):
    return os.path.join(archive_dir, f'hymns-v{version}.json')


def read_bytes(path):
    with open(path, 'rb') as f:
        return f.read()


def check_book(raw):
    try:
        book = json.loads(raw.decode('utf-8'))
    except ValueError as e:
        raise PublishError(f'hymns.json is not valid JSON: {e}')
    problems = hymndata.validate(book)
    if problems:
        raise PublishError('hymns.json has problems:\n  ' + '\n  '.join(problems))
    if raw.decode('utf-8') != hymndata.dump(book):
        raise PublishError('hymns.json is not in the standard layout; save it with the tools '
                           '(apply_review.py) or load and save it with hymndata.save()')
    return book


def version_info(raw, book, published_at):
    return {
        'schemaVersion': book['schemaVersion'],
        'dataVersion': book['dataVersion'],
        'publishedAt': published_at,
        'sha256': hashlib.sha256(raw).hexdigest(),
        'size': len(raw),
    }


def previous_version(version_path):
    try:
        with open(version_path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def publish(data_dir=DATA, now=None):
    """Writes version.json and the archive copy. Returns (version, changed)."""
    hymns_path, version_path, archive_dir = paths(data_dir)
    raw = read_bytes(hymns_path)
    book = check_book(raw)
    n = book['dataVersion']

    prev = previous_version(version_path)
    if prev and n < prev.get('dataVersion', 0):
        raise PublishError(f"dataVersion {n} is lower than the published {prev['dataVersion']}; "
                           'phones would ignore it. Use --rollback-to to bring back old text.')
    archived = archive_path(archive_dir, n)
    if os.path.exists(archived) and read_bytes(archived) != raw:
        raise PublishError(f'the text differs from what was published as version {n}, but dataVersion '
                           f'is still {n}: phones would never fetch it. Raise dataVersion '
                           '(apply_review.py does this when it saves).')
    sha = hashlib.sha256(raw).hexdigest()
    if prev and prev.get('dataVersion') == n and prev.get('sha256') == sha and os.path.exists(archived):
        return n, False  # already published exactly like this

    os.makedirs(archive_dir, exist_ok=True)
    with open(archived, 'wb') as f:
        f.write(raw)
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime('%Y-%m-%dT%H:%M:%SZ')
    with open(version_path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(json.dumps(version_info(raw, book, stamp), indent=1) + '\n')
    return n, True


def check(data_dir=DATA):
    """Problems with what is about to be pushed; empty if all is in step."""
    hymns_path, version_path, archive_dir = paths(data_dir)
    try:
        raw = read_bytes(hymns_path)
        book = check_book(raw)
    except (OSError, PublishError) as e:
        return [str(e)]
    out = []
    prev = previous_version(version_path)
    if prev is None:
        return ['data/version.json is missing or unreadable: run py tools/publish.py']
    if prev.get('dataVersion') != book['dataVersion']:
        out.append(f"version.json says version {prev.get('dataVersion')}, hymns.json is version "
                   f"{book['dataVersion']}: run py tools/publish.py")
    if prev.get('sha256') != hashlib.sha256(raw).hexdigest() or prev.get('size') != len(raw):
        out.append('version.json does not match hymns.json (hash or size): run py tools/publish.py '
                   '(and raise dataVersion if the text changed)')
    if prev.get('schemaVersion') != book['schemaVersion']:
        out.append('version.json and hymns.json disagree on schemaVersion')
    archived = archive_path(archive_dir, book['dataVersion'])
    if not os.path.exists(archived) or read_bytes(archived) != raw:
        out.append(f'data/archive/hymns-v{book["dataVersion"]}.json is missing or differs: run py tools/publish.py')
    return out


def rollback(to_version, data_dir=DATA, now=None):
    """Publishes version to_version's text again, as the next version."""
    hymns_path, _, archive_dir = paths(data_dir)
    old_path = archive_path(archive_dir, to_version)
    if not os.path.exists(old_path):
        raise PublishError(f'there is no archived version {to_version} in data/archive/')
    current = hymndata.load(hymns_path)
    old = json.loads(read_bytes(old_path).decode('utf-8'))
    old['dataVersion'] = current['dataVersion'] + 1
    hymndata.save(old, hymns_path)
    return publish(data_dir, now)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--check', action='store_true', help='only report whether data/ is ready; change nothing')
    ap.add_argument('--rollback-to', type=int, metavar='N', help="publish version N's text again as a new version")
    args = ap.parse_args()

    if args.check:
        problems = check()
        for p in problems:
            print('!!', p)
        if problems:
            sys.exit(1)
        print('OK: data/version.json and data/archive match data/hymns.json')
        return
    try:
        if args.rollback_to is not None:
            n, _ = rollback(args.rollback_to)
            print(f'Rolled back: the text of version {args.rollback_to} is now version {n}.')
        else:
            n, changed = publish()
            print(f'Ready: data version {n}.' if changed else f'Nothing new: data version {n} is already prepared.')
    except PublishError as e:
        sys.exit(f'Not published: {e}')
    print('Commit and push to publish (GitHub Pages updates about a minute later).')


if __name__ == '__main__':
    main()

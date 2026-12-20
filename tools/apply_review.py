"""Apply a reviewer's corrections (the .json attached to a review email) to
hymns.json, one change at a time. For emailed reviews while live suggestions
are being built; later the publisher applies approved suggestions itself.

    py tools/apply_review.py tamambo-review-crimson-bani-2026-12-03-1530.json
    py tools/apply_review.py review1.json review2.json --data path/to/hymns.json
    py tools/apply_review.py review.json --dry-run     # just show the changes
    py tools/apply_review.py review.json --log ../../tamambo-hymnbook/data-source/review-log.md

For every change you choose: [a]ccept, [r]eject, [s]kip (decide later),
[e]verything (accept this and every change still to come, without asking)
or [q]uit (save what you accepted so far).

Front sections (Le Toco Aie, Damndamia non Moli Iesu, ...) come as kind
"section" and update frontMatter, found by its "id". If hymns.json no longer
matches what the reviewer saw, the change is flagged so you can look first.

Saving checks the whole book (as tools/validate.py does) and raises
dataVersion by one. Nothing is saved if the check fails. Then run
tools/publish.py and push to publish.

This folder is published, so the review log (it names reviewers) is only
written when you pass --log, pointing at a private place.
"""
import argparse
import datetime
import difflib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hymndata  # noqa: E402

LABEL = {'title': 'Title', 'english': 'English title', 'translator': 'Translator', 'tune': 'Tune',
         'scripture': 'Scripture', 'note': 'Note', 'verses': 'Verses', 'refrain': 'Refrain',
         'lines': 'Words', 'heading': 'Heading', 'paragraphs': 'Text'}

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

USE_COLOUR = sys.stdout.isatty() and os.environ.get('NO_COLOR') is None
if USE_COLOUR and os.name == 'nt':
    os.system('')  # enables ANSI colours in the Windows console


def colour(code, s):
    return f'\033[{code}m{s}\033[0m' if USE_COLOUR else s


def red(s): return colour('31', s)
def green(s): return colour('32', s)
def yellow(s): return colour('33', s)
def bold(s): return colour('1', s)


def show_lines(label, old, new):
    old, new = old or [], new or []
    if old == new:
        return
    print(f'  {bold(label)}')
    for line in difflib.ndiff(old, new):
        tag, text = line[:2], line[2:]
        if tag == '- ':
            print('    ' + red('- ' + text))
        elif tag == '+ ':
            print('    ' + green('+ ' + text))
        elif tag == '  ':
            print('      ' + text)
        # '? ' hint lines are noise here


def paragraph_lines(paragraphs):
    """Front-matter paragraphs as one line each; the Word style is shown
    unless it is plain body text."""
    out = []
    for p in paragraphs or []:
        style = p.get('style', 'Body Text')
        out.append(p.get('text', '') if style == 'Body Text' else f'[{style}] {p.get("text", "")}')
    return out


def show_change(field, old, new):
    if field == 'paragraphs':
        show_lines(LABEL[field], paragraph_lines(old), paragraph_lines(new))
    elif field == 'verses':
        old, new = old or [], new or []
        for i in range(max(len(old), len(new))):
            ov = old[i] if i < len(old) else None
            nv = new[i] if i < len(new) else None
            if ov is None:
                show_lines(f'Verse {i + 1} (added)', [], nv)
            elif nv is None:
                show_lines(f'Verse {i + 1} (removed)', ov, [])
            else:
                show_lines(f'Verse {i + 1}', ov, nv)
    elif field in ('refrain', 'lines'):
        show_lines(LABEL[field], old, new)
    else:
        print(f'  {bold(LABEL.get(field, field))}: {red(repr(old))} -> {green(repr(new))}')


def describe_lines(label, old, new):
    """Plain-text lines for the log: only what changed."""
    old, new = old or [], new or []
    if old == new:
        return []
    if not old:
        return [f'{label} added:'] + [f'    {l}' for l in new]
    if not new:
        return [f'{label} removed (was):'] + [f'    {l}' for l in old]
    if len(old) == len(new):
        out = []
        for j, (o, n) in enumerate(zip(old, new)):
            if o != n:
                out += [f'{label}, line {j + 1}:', f'    was: {o}', f'    now: {n}']
        return out
    return ([f'{label} rewritten ({len(old)} -> {len(new)} lines), was:'] + [f'    {l}' for l in old]
            + ['  now:'] + [f'    {l}' for l in new])


def describe(field, old, new):
    if field == 'paragraphs':
        return describe_lines(LABEL[field], paragraph_lines(old), paragraph_lines(new))
    if field == 'verses':
        old, new = old or [], new or []
        out = []
        for i in range(max(len(old), len(new))):
            out += describe_lines(f'Verse {i + 1}', old[i] if i < len(old) else None,
                                  new[i] if i < len(new) else None)
        return out
    if field in ('refrain', 'lines'):
        return describe_lines(LABEL[field], old, new)
    return [f'{LABEL[field]}: was "{old or ""}", now "{new or ""}"']


def ask(prompt, choices):
    while True:
        try:
            answer = input(prompt).strip().lower()[:1]
        except EOFError:
            return 'q'
        if answer in choices:
            return answer
        print(f'  Please type one of: {", ".join(choices)}')


def write_log(log_path, accepted_log, version):
    log_path = os.path.abspath(log_path)
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    new_file = not os.path.exists(log_path)
    with open(log_path, 'a', encoding='utf-8') as f:
        if new_file:
            f.write('# Review log\n\nCorrections accepted from reviewers.\n')
        f.write(f'\n## {datetime.datetime.now():%Y-%m-%d %H:%M}'
                f'{f" (data version {version})" if version else ""}\n\n')
        for who, name, title, field, old, new, comment in accepted_log:
            head = f'- **{name}**{" · " + title if title else ""} (from {who})'
            if field is None:
                f.write(f'{head}: checked, no corrections\n')
            else:
                f.write(f'{head}:\n\n```\n')
                for line in describe(field, old, new):
                    f.write(line + '\n')
                f.write('```\n\n')
            if comment:
                f.write(f'  - comment: {comment}\n')
    print(f'Logged in {log_path}')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('reviews', nargs='+', help='review .json file(s) from the reviewer app')
    default_data = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'hymns.json')
    ap.add_argument('--data', default=default_data, help='hymn data to update (default: data/hymns.json)')
    ap.add_argument('--log', help='append accepted changes to this Markdown file (keep it private: it names reviewers)')
    ap.add_argument('--dry-run', action='store_true', help='show the changes without asking or saving')
    args = ap.parse_args()

    data_path = os.path.abspath(args.data)
    if not os.path.exists(data_path):
        sys.exit(f'Cannot find {data_path}. Pass --data.')
    book = hymndata.load(data_path)
    print(f'Hymn data: {data_path} (data version {book.get("dataVersion")})')

    accepted_log = []
    changed_any = False
    quit_now = False
    accept_rest = False

    for review_path in args.reviews:
        with open(review_path, encoding='utf-8') as f:
            review = json.load(f)
        if review.get('format') != 'vuete-tamambo-review':
            print(red(f'{review_path}: not a Vuete Tamambo review file, skipped.'))
            continue
        who = review.get('reviewer', {})
        print()
        print(bold(f'=== {os.path.basename(review_path)} ==='))
        print(f'From {who.get("name")} <{who.get("email")}>, {review.get("createdAt", "")[:16].replace("T", " ")}, '
              f'{len(review.get("songs", []))} song(s)')

        for entry in review.get('songs', []):
            if quit_now:
                break
            kind, number = entry['kind'], entry['number']
            is_section = kind == 'section'
            title = entry.get('title') or ''
            name = 'Section' if is_section else f'{kind.capitalize()} {number}'
            print()
            print(bold(f'--- {name}{" · " + title if title else ""} ---'))
            if entry.get('comment'):
                print(yellow(f'  Comment: {entry["comment"]}'))
            if entry.get('checkedNoCorrections'):
                print(green('  ✓ Checked against the printed book: no corrections.'))
                accepted_log.append((who.get('name'), name, title, None, None, None, entry.get('comment')))
                continue

            target = hymndata.find_target(book, entry)
            if target is None:
                print(red(f'  {name} is not in the hymn data, skipped.'))
                continue
            fields = hymndata.allowed_fields(entry)

            for field, change in (entry.get('changes') or {}).items():
                if quit_now:
                    break
                if field not in fields:
                    print(red(f'  Field "{field}" may not be changed here, skipped.'))
                    continue
                old, new = change.get('original'), change.get('proposed')
                current = target.get(field)
                status = hymndata.check_change(target, field, change)
                if status == hymndata.ALREADY:
                    print(f'  {LABEL[field]}: already matches the proposed text.')
                    continue
                show_change(field, old, new)
                if status == hymndata.CONFLICT:
                    print(yellow('  ! hymns.json has changed since the reviewer saw this. It now says:'))
                    show_change(field, old, current)
                if args.dry_run:
                    continue
                if accept_rest and status == hymndata.APPLIED:
                    choice = 'a'  # a flagged (changed-since) one is still asked about
                else:
                    choice = ask(f'  {LABEL[field]}: [a]ccept, [r]eject, [s]kip, [e]verything left, [q]uit? ',
                                 'arseq')
                if choice == 'e':
                    if ask(yellow('  Accept this change and every change still to come, without asking? [y/n] '),
                           'yn') == 'y':
                        accept_rest = True
                        choice = 'a'
                    else:
                        choice = ask(f'  {LABEL[field]}: [a]ccept, [r]eject, [s]kip, [q]uit? ', 'arsq')
                if choice == 'q':
                    quit_now = True
                elif choice == 'a':
                    hymndata.set_field(target, field, new, is_section)
                    changed_any = True
                    accepted_log.append((who.get('name'), name, title, field, current, new, entry.get('comment')))
                    print(green('  accepted'))
                elif choice == 'r':
                    print('  rejected')
                else:
                    print('  skipped')

    print()
    if args.dry_run:
        print('Dry run: nothing saved.')
        return
    version = None
    if changed_any:
        problems = hymndata.validate(book)
        if problems:
            for line in problems:
                print(red('!! ' + line))
            sys.exit(red(f'The result has {len(problems)} problem(s); {data_path} was NOT changed.'))
        version = hymndata.bump_version(book)
        hymndata.save(book, data_path)
        print(green(f'Saved {data_path} as data version {version}'))
        print('Next: py tools/publish.py, then commit and push.')
    else:
        print('No changes accepted; hymns.json not changed.')

    if accepted_log and args.log:
        write_log(args.log, accepted_log, version)


if __name__ == '__main__':
    main()

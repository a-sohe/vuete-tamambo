"""Check a hymns.json before it is published or copied into an app.

    py tools/validate.py                 # checks data/hymns.json
    py tools/validate.py path/to/hymns.json

Prints OK and exits 0, or lists every problem and exits 1.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hymndata  # noqa: E402


def main():
    default = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'hymns.json')
    path = sys.argv[1] if len(sys.argv) > 1 else default
    try:
        book = hymndata.load(path)
    except (OSError, ValueError) as e:
        sys.exit(f'{path}: cannot read it as JSON: {e}')
    problems = hymndata.validate(book)
    if problems:
        for line in problems:
            print('!!', line)
        sys.exit(f'{path}: {len(problems)} problem(s)')
    counts = ', '.join(f"{len(book[k])} {k}" for k in hymndata.MIN_COUNTS)
    print(f"OK {path}: data version {book['dataVersion']}, schema {book['schemaVersion']}; {counts}")


if __name__ == '__main__':
    main()

# Vuete Tamambo — hymn data

`hymns.json` here is the **master copy** of the Maloese Hymn Book (Tamambo)
text used by the Vuete Tamambo apps: 325 hymns, 101 choruses, 16 psalms,
10 paraphrases and the front sections of the book. All corrections are made
to this file. The apps bundle a snapshot of it when they are built.

The Word file the text first came from
(`tamambo-hymnbook/data-source/Tamambo Hymn Book - Formatted.docx`) is a
frozen record of the printed edition. It is no longer edited, and the app's
data is no longer built from it.

**This repository is public.** Do not put reviewer names, emails or review
logs here.

## The file

- `schemaVersion`: the shape of the file. Raised only when older apps could
  not read the new shape; adding an optional field does not raise it.
- `dataVersion`: raised by one on every change. Apps take a downloaded copy
  only if its `dataVersion` is higher than the one they have. To undo a
  change, publish the earlier text again **as the next version**, never by
  lowering the number.
- Hymns and choruses are numbered 1..N. Psalms and paraphrases keep their
  Bible numbers (Psalm 23, Paraphrase 58).

## Tools

All need only Python 3 (`py` on Windows).

```
py tools/validate.py                                  # check hymns.json
py -m unittest discover -s tools -p "test_*.py"       # run the tests
py tools/apply_review.py REVIEW.json --dry-run        # show an emailed review
py tools/apply_review.py REVIEW.json --log ../tamambo-hymnbook/data-source/review-log.md
```

`apply_review.py` asks about each change ([a]ccept, [r]eject, [s]kip,
[e]verything, [q]uit). A change whose text has moved on since the reviewer
saw it is flagged. On saving it checks the whole book and raises
`dataVersion`; nothing is saved if the check fails. Pass `--log` to record
what you accepted somewhere private.

`tools/hymndata.py` holds the shared logic: loading and saving (1-space
indent, LF), `validate()`, and `apply_song_review()`, which applies a change
only if the reviewer's original still matches and is safe to run twice.

## After changing hymns.json

Until publishing is automatic, copy it into the apps before building them:

```
copy hymns.json ..\tamambo-hymnbook\assets\hymns.json
```

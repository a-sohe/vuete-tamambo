# Vuete Tamambo — hymn data

`data/hymns.json` is the **master copy** of the Maloese Hymn Book (Tamambo)
text: 325 hymns, 101 choruses, 16 psalms, 10 paraphrases and the front
sections of the book. All corrections are made to this file.

The apps bundle a copy when they are built. From app version 2.1.0 they
also fetch corrections from GitHub Pages, without a new APK:

- `https://a-sohe.github.io/vuete-tamambo/data/version.json`
- `https://a-sohe.github.io/vuete-tamambo/data/hymns.json`

The Word file the text first came from is a frozen record of the printed
edition (in the private app repository). It is no longer edited.

**This repository is public.** Never put reviewer names, emails or review
logs here.

## Files

| File | What it is |
|---|---|
| `data/hymns.json` | The master text. |
| `data/version.json` | What the apps check first: `schemaVersion`, `dataVersion`, `publishedAt`, and the SHA-256 and size of `hymns.json`. Written by `tools/publish.py`; never edit it by hand. |
| `data/archive/hymns-vN.json` | An exact copy of every published version, for rollback. |
| `tools/` | The tools below (Python 3, nothing to install). |

- `schemaVersion`: the shape of the file. Raised only when older apps could
  not read the new shape; adding an optional field does not raise it. Apps
  skip data with a higher schemaVersion than they understand.
- `dataVersion`: raised by one on every change. Apps take new data only if
  its `dataVersion` is higher than theirs.

## Making a correction (by hand, until approvals publish themselves)

```
py tools/apply_review.py REVIEW.json --log ..\..\tamambo-hymnbook\data-source\review-log.md
py tools/publish.py
git add -A
git commit -m "Hymn data version N: what changed"
git push
```

1. `apply_review.py` shows each change of an emailed review and asks
   [a]ccept, [r]eject, [s]kip, [e]verything or [q]uit. On saving it checks
   the whole book and raises `dataVersion`. `--log` records what you
   accepted in the private app repository (the log names reviewers).
2. `publish.py` checks the book again, refuses if the text changed without
   a new `dataVersion`, keeps `data/archive/hymns-vN.json` and writes
   `data/version.json`.
3. Pushing publishes. GitHub Pages updates about a minute later (its cache
   can take up to 10 more minutes). Phones pick it up at their next check,
   at most every 12 hours, and show it the next time the app starts.

On GitHub, **Actions → Check hymn data** runs on every push. A red cross
means something was pushed without running `publish.py`.

Before building an app release, copy `data/hymns.json` into the app's
`assets/hymns.json`.

## Undoing a correction

```
py tools/publish.py --rollback-to 3
git add -A
git commit -m "Hymn data: back to the text of version 3"
git push
```

This publishes version 3's text again **as the next version** (phones never
take a lower number). Nothing is deleted; the archive keeps every version.

## Checks

```
py tools/validate.py                                  # check data/hymns.json
py tools/publish.py --check                           # is data/ ready to serve?
py -m unittest discover -s tools -p "test_*.py"       # run the tests
```

`tools/hymndata.py` holds the shared logic: loading and saving (1-space
indent, LF), `validate()` (the app has a copy of the same checks in
`lib/data/hymn_data.dart`) and `apply_song_review()`, which applies a change
only if the reviewer's original still matches and is safe to run twice.

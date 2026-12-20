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
| `tools/` | The tools below (Python 3, nothing to install, except the publisher's `google-cloud-firestore`, which the Action installs). |

- `schemaVersion`: the shape of the file. Raised only when older apps could
  not read the new shape; adding an optional field does not raise it. Apps
  skip data with a higher schemaVersion than they understand.
- `dataVersion`: raised by one on every change. Apps take new data only if
  its `dataVersion` is higher than theirs.

## Corrections from the reviewer app (automatic)

Reviewers submit corrections in the reviewer app; the editor approves or
rejects them there. **Actions → Publish approved corrections** then runs
`tools/publish_suggestions.py` every hour (GitHub often starts it late), or
straight away with **Run workflow**. It:

1. reads the approved suggestions from Firestore, oldest first (one that a
   newer review of the same song replaces is left alone);
2. applies each one whole or not at all. If any line has changed since the
   reviewer saw it, none of it goes in, and it is marked **conflict** with
   the reason, which the reviewer and editor see in the app;
3. raises `dataVersion` once, checks the book, runs `publish.py`, commits as
   "Hymn data version N: chorus-73, hymn-45" (song ids only, never names)
   and pushes, which publishes;
4. only after the push, marks each suggestion **published** (with N) and
   each published song as verified in the reviewer app. If the run stops
   before this, the next run finds the text already there and just marks it.

Only one run happens at a time. A run with nothing approved does nothing.

### Alerts on your phone

With the repository secret `NTFY_TOPIC` set, each run also pushes an alert
through [ntfy](https://ntfy.sh) when new suggestions are waiting for
approval (once per suggestion) and after it publishes. To receive them,
install the **ntfy** app (Play Store) and subscribe to the topic; its name
is the secret's value. Alerts hold song numbers and counts only, never
names or text, because anyone who learned the topic name could read them.
To change the topic, set the secret to a new long random name and
subscribe to that instead.

Because the Action pushes to `main`, run `git pull` here before making a
correction by hand.

### The Firebase key (once)

The Action reads Firestore with a service account key, kept as the
repository secret `FIREBASE_SERVICE_ACCOUNT`. Without it, runs only warn.
Give the account access to Firestore and nothing else:

1. Google Cloud console, project **vuete-tamambo-reviewer** → IAM & Admin →
   Service accounts → **Create service account**, named e.g.
   `hymn-publisher`. Role: **Cloud Datastore User**. Done.
2. Open it → Keys → Add key → Create new key → JSON. A `.json` file
   downloads.
3. Store it on GitHub and delete the file (PowerShell):

   ```
   Get-Content "$HOME\Downloads\KEY.json" -Raw | gh secret set FIREBASE_SERVICE_ACCOUNT --repo a-sohe/vuete-tamambo
   Remove-Item "$HOME\Downloads\KEY.json"
   ```

Secrets are not shown to anyone, not passed to workflows started from
forks, and hidden in run logs. To revoke it, delete the key in the Google
Cloud console (and make a new one the same way).

Locally, `--dry-run` shows what a run would do without changing anything
(with `FIREBASE_SERVICE_ACCOUNT` set to the key's text).

## Making a correction by hand

For an emailed review:

```
git pull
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

On GitHub, **Actions → Check hymn data** runs on every push you make. A
red cross means something was pushed without running `publish.py`. (The
publisher's own pushes don't start it; the publisher runs the same checks
itself.)

Before building an app release, copy `data/hymns.json` into the app's
`assets/hymns.json`.

## Undoing a correction

```
git pull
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

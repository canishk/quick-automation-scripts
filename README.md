# Google Photos: Takeout date-filtered download

Download photos and videos from a **Google Takeout** export, optionally filtered by year, month, or day. The tool copies originals (and sidecar JSON with GPS and capture time), verifies each file, and writes a **delete checklist** for items you confirm locally—**it does not delete anything in Google Photos**.

## Why Takeout?

Google no longer lets third-party apps list or manage your full Photos library via API (library read scopes were removed for new users on 31 March 2025). There is no supported API to bulk-download your private library by date. **Google Takeout** is the official export: originals, videos, and metadata in JSON sidecars.

## Google Takeout workflow

1. Open [takeout.google.com](https://takeout.google.com).
2. Deselect all products, then select **Google Photos** only.
3. For a whole year, you can optionally limit export to that year’s **“Photos from YYYY”** albums. Takeout does not offer reliable month- or day-level export; use the script’s `--month` / `--date` filters after download.
4. Start the export and download **every zip part**. A photo and its JSON metadata may appear in **different** zip files.
5. Run `takeout_download.py` on the zip folder or an extracted Takeout tree.
6. When verification succeeds, open the generated `delete-checklist.txt`. **Open and confirm your local copies first**, then remove matching items in [Google Photos](https://photos.google.com) yourself. See [After verification: deleting in Google Photos](#after-verification-deleting-in-google-photos).

## Setup

The Takeout downloader uses the **Python standard library** only. An optional progress bar is available:

```bash
pip install -r requirements.txt
```

(`tqdm` is optional; the script runs without it.)

## CLI: `takeout_download.py`

Primary entry point for new workflows.

### Required

| Flag | Description |
|------|-------------|
| `--input PATH` | One `.zip`, a directory of Takeout zip parts, or an extracted Takeout folder |

### Date filter (choose at most one; omit to copy everything indexed)

| Flag | Example |
|------|---------|
| `--year YYYY` | `--year 2024` |
| `--month YYYY-MM` | `--month 2024-06` |
| `--date YYYY-MM-DD` | `--date 2024-06-15` |

### Other options

| Flag | Default | Description |
|------|---------|-------------|
| `--output` | `downloaded_photos` | Destination directory |
| `--tz` | local timezone | IANA timezone for month/day matching (e.g. `America/New_York`) |
| `--keep-albums` | off | Also copy from album folders (duplicates year-folder media by default) |
| `--include-edited` | on | Keep edited variants (`-edited`, localized suffixes) as well as originals |
| `--dry-run` | off | List matches only; do not copy files |

### Examples

Whole year from an extracted Takeout folder:

```bash
python takeout_download.py --input ./Takeout --year 2024
```

One month from a folder of zip parts:

```bash
python takeout_download.py --input ./takeout-zips --month 2024-06 --output /path/to/photos
```

Single day, preview only:

```bash
python takeout_download.py --input ./takeout-2024-06-15.zip --date 2024-06-15 --dry-run
```

### Output layout

```
downloaded_photos/
  2024/06/IMG_1234.jpg
  2024/06/IMG_1234.jpg.supplemental-metadata.json
  manifest.csv
  verify-report.txt
  delete-checklist.txt
```

Sidecar JSON stays next to each media file so capture time and GPS are preserved. The script does not rewrite EXIF in the media files.

## After verification: deleting in Google Photos

**Takeout and this script do not delete anything in your Google account.**

1. **Confirm local files** — open photos and videos from `downloaded_photos/` and check they are complete and correct.
2. **Delete in the web UI** — use `delete-checklist.txt` (only **verified** successes) as a guide at [photos.google.com](https://photos.google.com). Move items to Trash; empty Trash only when you are sure.
3. **Phone backup** — if Google Photos backup is enabled on your phone, deleting in the cloud may remove copies on the device. Turn off backup first if you want to keep phone copies.
4. **Trash retention** — items stay in Trash about **30 days**. Permanent deletion cannot be undone, and Takeout cannot restore deleted library items.

Failed or skipped downloads are **not** listed as safe to delete.

---

## Legacy: `photos-download.py` (shared album URL)

[`photos-download.py`](photos-download.py) remains for historical reference. It downloads from a **shared album link** (public scrape or OAuth for some shared albums).

**It cannot download or filter your private Google Photos library by date.** Library-wide access via the Photos API is not available for this use case. For a full library export, use Takeout and `takeout_download.py` above.

### Legacy setup (album script only)

If you still use the album script, install its dependencies separately (Google API client, Selenium, etc.)—they are **not** required for the Takeout path. The legacy script may expect `credentials.json` and `token.pickle` when using `--auth`.

### Legacy usage

```bash
python photos-download.py <album_url> [-o downloaded_photos] [--auth]
```

See `--help` on that script for options. This repository is not extending the legacy OAuth or scrape path.
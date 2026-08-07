# Google Drive Downloader

Download publicly shared files or folders from Google Drive using a share URL. No API key required for typical public links.

## Features

- Download single files or entire folders from public Google Drive URLs
- No 50-file folder limit (uses gdown 6+)
- Continuous downloads by default: resume partial files, skip complete files on re-run
- Folder downloads skip individual files that lack public access after 2 attempts
- Automatic retry on network and download failures
- Optional `--overwrite` to force re-download existing files
- Optional Google API key fallback if gdown folder listing fails

## Requirements

- Python 3.10 or higher
- Dependencies listed in `requirements.txt`

The link must be shared as **Anyone with the link**. Private or restricted shares will fail.

## Installation

1. Clone or download this repository.
2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

## Usage

```bash
python gdrive-download.py <URL> <OUTPUT_DIR> [OPTIONS]
```

### Arguments

- `URL`: Google Drive share URL for a file or folder.
- `OUTPUT_DIR`: Local directory where content is saved.

### Options

- `--max-retries N`: Retries on failure (default: 10). Waits 30 seconds between attempts.
- `--overwrite`: Re-download all files, even if they already exist locally.
- `--api-key KEY`: Optional fallback for folder listing via Drive API if gdown fails.

By default, re-running the same command skips complete local files and resumes partial downloads.

### Supported URL formats

- `https://drive.google.com/file/d/FILE_ID/view?usp=sharing`
- `https://drive.google.com/drive/folders/FOLDER_ID`
- `https://drive.google.com/open?id=FILE_OR_FOLDER_ID`
- `https://drive.google.com/uc?id=FILE_ID`

### Examples

Download a single file:

```bash
python gdrive-download.py "https://drive.google.com/file/d/1ABC123.../view?usp=sharing" ./downloads
```

Download a public folder:

```bash
python gdrive-download.py "https://drive.google.com/drive/folders/1DEF456.../?usp=sharing" ./downloads
```

Re-run after interruption (skips complete files, resumes partials):

```bash
python gdrive-download.py "https://drive.google.com/drive/folders/1DEF456.../" ./downloads
```

Force full re-download:

```bash
python gdrive-download.py "https://drive.google.com/drive/folders/1DEF456.../" ./downloads --overwrite
```

Folder download with API fallback:

```bash
python gdrive-download.py "https://drive.google.com/drive/folders/1DEF456.../" ./downloads --api-key YOUR_API_KEY
```

## Optional: Google API key (fallback only)

Most public downloads work without an API key. Use `--api-key` only if folder download via gdown fails.

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Enable **Google Drive API** for your project
3. Create an API key under **APIs & Services > Credentials**
4. Restrict the key to Google Drive API (recommended)

Keep your API key private. Do not commit it to version control.

## Troubleshooting

- **Permission denied / cannot retrieve folder contents**: Share setting must be "Anyone with the link", not restricted to specific users.
- **Some files in a folder fail to download**: Folder downloads retry each restricted file twice, then skip it and continue. Re-run the same command to retry skipped files after fixing permissions.
- **Daily download quota exceeded**: Google rate-limits anonymous downloads. Wait ~24 hours or host the file elsewhere.
- **Large file stops mid-download**: Re-run the same command; partial files resume automatically.
- **Need fresh copies of all files**: Re-run with `--overwrite`.
- **API errors with `--api-key`**: Verify Drive API is enabled and the key is not over-restricted.

The script creates `OUTPUT_DIR` if it does not exist.

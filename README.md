# Google Photos Downloader Script

This script downloads photos from a shared Google Photos album.

## Setup

1. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

2. **For private albums (OAuth setup):**
   - Go to [Google Cloud Console](https://console.cloud.google.com/)
   - Create a new project or select existing one
   - Enable the Google Photos Library API
   - Create OAuth 2.0 credentials (Desktop application)
   - Download the JSON file and save it as `credentials.json` in the script directory

## Usage

python photos-download.py <url> [options]

### Options

- `url`: The URL of the Google Photos album (required)
- `-o, --output`: Output directory (default: downloaded_photos)
- `-t, --threads`: Number of threads (not implemented, default: 4)
- `--max`: Maximum number of photos to download (default: 0 for all)
- `--auth`: Use OAuth authentication for private albums

## Authentication

For private shared albums, use the `--auth` flag. The script will:
- Open a browser for Google OAuth consent
- Save authentication token to `token.pickle` for future use

## Examples

Public album:
```bash
python photos-download.py https://photos.app.goo.gl/ALBUM_KEY
```

Private album:
```bash
python photos-download.py https://photos.app.goo.gl/ALBUM_KEY --auth
```
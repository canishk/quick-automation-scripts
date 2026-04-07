# Google Drive Downloader

A Python script to download files or folders from Google Drive using the `gdown` library. It supports automatic retries on network errors and can handle both individual files and entire folders.

## Features

- Download single files or entire folders from Google Drive (no 50-file limit for folders)
- Automatic retry mechanism for network failures
- Resume interrupted downloads
- Command-line interface with options

## Requirements

- Python 3.6 or higher
- Google API key (for folder downloads)
- Dependencies listed in `requirements.txt`

## Installation

1. Clone or download this repository.
2. Install the required dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Get a Google API key:
   - Go to the [Google Cloud Console](https://console.cloud.google.com/)
   - If you don't have a project, click "Create Project" and give it a name (e.g., "Drive Downloader")
   - Select your new project from the project dropdown at the top
   - In the left sidebar, go to "APIs & Services" > "Library"
   - Search for "Google Drive API" and click on it
   - Click "Enable" to enable the Google Drive API for your project
   - Go to "APIs & Services" > "Credentials"
   - Click "Create Credentials" > "API key"
   - Copy the generated API key
   - (Optional but recommended) Click "Restrict key" to add restrictions:
     - Under "Application restrictions", select "None" or "HTTP referrers" if you want to limit usage
     - Under "API restrictions", select "Restrict key" and check "Google Drive API"
     - Click "Save"
   - Use this API key with the `--api-key` parameter in the script
   - **Important**: Keep your API key secure and don't share it publicly. Restrict it as described above for better security.

## Usage

Run the script from the command line with the following syntax:

```bash
python gdrive-download.py <URL> <OUTPUT_DIR> [OPTIONS]
```

### Arguments

- `URL`: The Google Drive URL of the file or folder to download. For folders, use the shared folder URL.
- `OUTPUT_DIR`: The local directory where the downloaded content will be saved.

### Options

- `--max-retries N`: Maximum number of retries on failure (default: 10). If a download fails due to network issues, the script will wait 30 seconds and retry up to this many times.
- `--api-key KEY`: Google API key for accessing the Drive API (required for folder downloads).

### Examples

Download a single file:

```bash
python gdrive-download.py "https://drive.google.com/file/d/1ABC123.../view?usp=sharing" ./downloads
```

Download a folder:

```bash
python gdrive-download.py "https://drive.google.com/drive/folders/1DEF456.../?usp=sharing" ./downloads --api-key YOUR_API_KEY
```

Download with custom retry count:

```bash
python gdrive-download.py "https://drive.google.com/file/d/1ABC123.../view?usp=sharing" ./downloads --max-retries 5
```

## Notes

- For folder downloads, ensure the folder is publicly shared and provide a valid Google API key.
- Google API keys are free for basic usage (up to certain limits), but you may need to enable billing for high-volume downloads.
- If you get API errors, verify that the Google Drive API is enabled and the API key is correct and not restricted inappropriately.
- Failed individual files in a folder download will be retried with alternative download methods before being skipped.
- The script creates the output directory if it doesn't exist.
- Downloads are resumed automatically if interrupted.

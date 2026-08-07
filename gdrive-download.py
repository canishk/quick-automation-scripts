import argparse
import os
import re
import time
from typing import Literal
from urllib.parse import parse_qs, urlparse

import gdown
import requests
from gdown.exceptions import DownloadError
from requests.exceptions import ChunkedEncodingError, ConnectionError

RETRYABLE_ERRORS = (ChunkedEncodingError, ConnectionError, DownloadError)
RETRY_WAIT_SECONDS = 30
PERMISSION_RETRIES = 2
PERMISSION_ERROR_MARKERS = (
    "cannot retrieve the public link",
    "permission",
    "access denied",
    "403",
)

DownloadResult = Literal["downloaded", "skipped_existing", "skipped_permission"]


def parse_drive_url(url: str) -> tuple[str, str]:
    """Return ('file'|'folder', id). Raise ValueError if unrecognized."""
    parsed = urlparse(url)

    folder_match = re.search(r"/folders/([^/?#]+)", parsed.path)
    if folder_match:
        return "folder", folder_match.group(1)

    file_match = re.search(r"/file/d/([^/?#]+)", parsed.path)
    if file_match:
        return "file", file_match.group(1)

    query = parse_qs(parsed.query)
    if "id" in query:
        drive_id = query["id"][0]
        if "folder" in url.lower():
            return "folder", drive_id
        return "file", drive_id

    raise ValueError(f"Could not parse Google Drive URL: {url}")


def is_permission_error(exc: BaseException) -> bool:
    msg = str(exc).lower()
    return any(marker in msg for marker in PERMISSION_ERROR_MARKERS)


def resolve_download_output(local_path: str) -> str:
    """Match gdown folder behavior for files with/without extensions."""
    if os.path.splitext(local_path)[1]:
        return local_path
    parent = os.path.dirname(local_path)
    return parent + os.sep if parent else local_path + os.sep


def prepare_local_file(local_path: str, overwrite: bool) -> bool:
    """Return False if download should be skipped; True if download should proceed."""
    if overwrite:
        for path in (local_path, f"{local_path}.part"):
            if os.path.isfile(path):
                os.remove(path)
        return True

    if os.path.isfile(local_path) and os.path.getsize(local_path) > 0:
        print(f"Skipping {local_path} (already exists)")
        return False

    return True


def download_file_with_permission_retry(
    url: str,
    output: str,
    resume: bool,
    label: str,
    overwrite: bool,
    *,
    raise_on_permission_failure: bool = False,
) -> DownloadResult:
    download_output = resolve_download_output(output)

    if not prepare_local_file(output, overwrite):
        return "skipped_existing"

    print(f"Downloading {label}...")
    last_error = None

    for attempt in range(1, PERMISSION_RETRIES + 1):
        try:
            gdown.download(
                url=url,
                output=download_output,
                quiet=False,
                use_cookies=True,
                resume=resume,
            )
            return "downloaded"
        except DownloadError as e:
            if is_permission_error(e):
                last_error = e
                print(
                    f"Permission error for {label} "
                    f"(attempt {attempt}/{PERMISSION_RETRIES}): {e}"
                )
                continue
            raise

    if raise_on_permission_failure:
        raise DownloadError(
            f"Permission denied for {label} after {PERMISSION_RETRIES} tries: "
            f"{last_error}"
        ) from last_error

    print(
        f"Skipping {label} (permission denied after {PERMISSION_RETRIES} tries)"
    )
    return "skipped_permission"


def print_download_summary(
    stats: dict[str, int], permission_skipped: list[str]
) -> None:
    if stats["downloaded"]:
        print(f"Downloaded {stats['downloaded']} file(s)")
    if stats["skipped_existing"]:
        print(f"Skipped {stats['skipped_existing']} existing file(s)")
    if stats["skipped_permission"]:
        print(
            f"Skipped {stats['skipped_permission']} file(s) due to permission errors: "
            + ", ".join(permission_skipped)
        )
        if stats["downloaded"] == 0 and stats["skipped_existing"] == 0:
            print(
                "Warning: no files were downloaded. "
                "Check folder sharing or individual file permissions."
            )


def list_drive_files_recursive(folder_id, base_path="", api_key=None):
    """Recursively list all files in a Google Drive folder using the API."""
    files = []
    page_token = None

    while True:
        params = {
            "q": f"'{folder_id}' in parents and trashed=false",
            "fields": "files(id,name,mimeType,parents),nextPageToken",
            "pageSize": 1000,
        }
        if api_key:
            params["key"] = api_key
        if page_token:
            params["pageToken"] = page_token

        response = requests.get(
            "https://www.googleapis.com/drive/v3/files", params=params, timeout=60
        )

        if response.status_code != 200:
            raise Exception(
                f"Failed to list files: {response.status_code} {response.text}"
            )

        data = response.json()

        for file in data.get("files", []):
            file_path = os.path.join(base_path, file["name"])
            if file["mimeType"] == "application/vnd.google-apps.folder":
                subfiles = list_drive_files_recursive(file["id"], file_path, api_key)
                files.extend(subfiles)
            else:
                files.append((file["id"], file_path))

        page_token = data.get("nextPageToken")
        if not page_token:
            break

    return files


def download_files_from_list(
    files: list[tuple[str, str, str]],
    overwrite: bool,
) -> tuple[dict[str, int], list[str]]:
    resume = not overwrite
    stats = {"downloaded": 0, "skipped_existing": 0, "skipped_permission": 0}
    permission_skipped: list[str] = []

    for file_id, label, local_path in files:
        parent = os.path.dirname(local_path)
        if parent:
            os.makedirs(parent, exist_ok=True)

        result = download_file_with_permission_retry(
            url=f"https://drive.google.com/uc?id={file_id}",
            output=local_path,
            resume=resume,
            label=label,
            overwrite=overwrite,
        )
        stats[result] += 1
        if result == "skipped_permission":
            permission_skipped.append(label)

    print_download_summary(stats, permission_skipped)
    return stats, permission_skipped


def download_folder_contents(folder_url: str, output_dir: str, overwrite: bool = False):
    files_to_download = gdown.download_folder(
        url=folder_url,
        output=output_dir,
        quiet=False,
        use_cookies=True,
        skip_download=True,
    )
    file_list = [
        (item.id, item.path or item.id, item.local_path)
        for item in files_to_download
    ]
    return download_files_from_list(file_list, overwrite)


def download_folder_via_api(folder_id, output_dir, api_key, overwrite=False):
    """Fallback: list via Drive API v3 and download each file with gdown."""
    print("Listing all files in folder via Drive API...")
    files = list_drive_files_recursive(folder_id, api_key=api_key)
    print(f"Found {len(files)} files to download")

    file_list = [
        (file_id, relative_path, os.path.join(output_dir, relative_path))
        for file_id, relative_path in files
    ]
    return download_files_from_list(file_list, overwrite)


def download_drive_contents(url, output_dir, api_key=None, overwrite=False):
    os.makedirs(output_dir, exist_ok=True)
    kind, drive_id = parse_drive_url(url)
    resume = not overwrite

    if kind == "folder":
        folder_url = f"https://drive.google.com/drive/folders/{drive_id}"
        try:
            download_folder_contents(folder_url, output_dir, overwrite=overwrite)
        except DownloadError as e:
            if not api_key:
                raise DownloadError(
                    f"Public folder download failed: {e}\n"
                    "Ensure the folder is shared as 'Anyone with the link', "
                    "or pass --api-key for Drive API fallback."
                ) from e
            print(f"gdown folder listing failed: {e}")
            print("Falling back to Drive API listing...")
            download_folder_via_api(
                drive_id, output_dir, api_key, overwrite=overwrite
            )
    else:
        download_file_with_permission_retry(
            url=url,
            output=output_dir,
            resume=resume,
            label=url,
            overwrite=overwrite,
            raise_on_permission_failure=True,
        )


def run_with_retries(download_fn, max_retries):
    for attempt in range(max_retries):
        try:
            download_fn()
            return
        except RETRYABLE_ERRORS as e:
            print(f"Attempt {attempt + 1} failed: {e}")
            if attempt < max_retries - 1:
                print(f"Waiting {RETRY_WAIT_SECONDS} seconds before retrying...")
                time.sleep(RETRY_WAIT_SECONDS)
            else:
                print("Max retries reached. Download failed.")
                raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Download publicly shared files or folders from Google Drive."
    )
    parser.add_argument("url", help="Google Drive share URL (file or folder)")
    parser.add_argument("output_dir", help="Directory to save downloaded content")
    parser.add_argument(
        "--max-retries",
        type=int,
        default=10,
        help="Maximum retries on failure (default: 10)",
    )
    parser.add_argument(
        "--api-key",
        help="Optional Google API key; fallback for folder listing if gdown fails",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Re-download files even if they already exist locally (default: skip complete files)",
    )

    args = parser.parse_args()

    run_with_retries(
        lambda: download_drive_contents(
            args.url, args.output_dir, args.api_key, overwrite=args.overwrite
        ),
        args.max_retries,
    )
    print("Download completed successfully.")

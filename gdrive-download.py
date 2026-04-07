import gdown
import os
import time
import argparse
import requests
from requests.exceptions import ChunkedEncodingError, ConnectionError

def get_folder_id(url):
    """Extract folder ID from Google Drive URL."""
    if 'folders/' in url:
        return url.split('folders/')[1].split('/')[0].split('?')[0]
    return None

def list_drive_files_recursive(folder_id, base_path="", api_key=None):
    """Recursively list all files in a Google Drive folder using the API."""
    files = []
    page_token = None
    
    while True:
        params = {
            'q': f"'{folder_id}' in parents and trashed=false",
            'fields': 'files(id,name,mimeType,parents),nextPageToken',
            'pageSize': 1000
        }
        if api_key:
            params['key'] = api_key
        if page_token:
            params['pageToken'] = page_token
            
        url = 'https://www.googleapis.com/drive/v3/files'
        response = requests.get(url, params=params)
        
        if response.status_code != 200:
            raise Exception(f"Failed to list files: {response.status_code} {response.text}")
            
        data = response.json()
        
        for file in data.get('files', []):
            file_path = os.path.join(base_path, file['name'])
            if file['mimeType'] == 'application/vnd.google-apps.folder':
                # Recurse into subfolder
                subfiles = list_drive_files_recursive(file['id'], file_path, api_key)
                files.extend(subfiles)
            else:
                files.append((file['id'], file_path))
        
        page_token = data.get('nextPageToken')
        if not page_token:
            break
    
    return files

def download_drive_contents(url, output_dir, api_key=None):
    # Create the output directory if it doesn't exist
    os.makedirs(output_dir, exist_ok=True)

    if 'folders' in url or 'drive/folders' in url:
        # It's a folder URL - use API to list all files
        folder_id = get_folder_id(url)
        if not folder_id:
            raise ValueError("Could not extract folder ID from URL")
            
        print("Listing all files in folder...")
        files = list_drive_files_recursive(folder_id, api_key=api_key)
        print(f"Found {len(files)} files to download")
        
        for file_id, relative_path in files:
            local_path = os.path.join(output_dir, relative_path)
            os.makedirs(os.path.dirname(local_path), exist_ok=True)
            
            print(f"Downloading {relative_path}...")
            try:
                gdown.download(
                    url=f"https://drive.google.com/uc?id={file_id}",
                    output=local_path,
                    quiet=False,
                    fuzzy=True,
                    use_cookies=True
                )
            except Exception as e:
                print(f"gdown failed for {relative_path}: {e}")
                print("Trying alternative download method...")
                try:
                    # Alternative 1: try /uc?id= with requests
                    headers = {
                        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
                    }
                    response = requests.get(f"https://drive.google.com/uc?id={file_id}", headers=headers, stream=True)
                    response.raise_for_status()
                    
                    # Check if it's HTML (confirmation page)
                    if 'text/html' in response.headers.get('Content-Type', ''):
                        print("Got HTML response, trying export=download...")
                        response = requests.get(f"https://drive.google.com/uc?id={file_id}&export=download", headers=headers, stream=True)
                        response.raise_for_status()
                    
                    with open(local_path, 'wb') as f:
                        for chunk in response.iter_content(chunk_size=8192):
                            f.write(chunk)
                    print(f"Successfully downloaded {relative_path} using alternative method")
                except Exception as e2:
                    print(f"Alternative method also failed for {relative_path}: {e2}")
                    print("Skipping to next file...")
                    continue
    else:
        # It's a file URL
        gdown.download(
            url=url,
            output=output_dir,
            quiet=False,
            fuzzy=True,
            use_cookies=True,
            remaining_ok=True
        )

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Download files or folders from Google Drive.")
    parser.add_argument("url", help="The Google Drive URL (file or folder)")
    parser.add_argument("output_dir", help="The output directory to save the downloaded content")
    parser.add_argument("--max-retries", type=int, default=10, help="Maximum number of retries on failure (default: 10)")
    parser.add_argument("--api-key", help="Google API key for accessing Drive API (required for folders)")
    
    args = parser.parse_args()
    
    max_retries = args.max_retries
    for attempt in range(max_retries):
        try:
            download_drive_contents(args.url, args.output_dir, args.api_key)
            print("Download completed successfully.")
            break
        
        except (ChunkedEncodingError, ConnectionError) as e:
            print(f"Attempt {attempt + 1} failed: {e}")
            if attempt < max_retries - 1:
                wait_time = 30  # 30 seconds
                print(f"Waiting {wait_time} seconds before retrying...")
                time.sleep(wait_time)
            else:
                print("Max retries reached. Download failed.")
                raise
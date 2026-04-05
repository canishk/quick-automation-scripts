#Google Photos Download Script from the given URL
from time import time

import requests
import os
import argparse
import json
import re
from urllib.parse import urlparse, unquote
from tqdm import tqdm
from googleapiclient.discovery import build
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
import pickle

class GooglePhotosDownloader:
    def __init__(self, url, output_dir):
        self.url = url
        self.output_dir = output_dir
        self.service = None

    def authenticate(self):
        """Authenticate with Google Photos API using OAuth 2.0."""
        creds = None
        token_path = 'token.pickle'
        creds_path = 'credentials.json'
        
        if not os.path.exists(creds_path):
            print(f"❌ {creds_path} not found. Please download it from Google Cloud Console.")
            print("Go to https://console.cloud.google.com/, create a project, enable Photos Library API,")
            print("create OAuth 2.0 credentials, download the JSON file as credentials.json")
            return False
        
        if os.path.exists(token_path):
            with open(token_path, 'rb') as token:
                creds = pickle.load(token)
        
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                flow = InstalledAppFlow.from_client_secrets_file(
                    creds_path, ['https://www.googleapis.com/auth/photoslibrary.readonly'])
                creds = flow.run_local_server(port=0)
            with open(token_path, 'wb') as token:
                pickle.dump(creds, token)
        
        self.service = build('photoslibrary', 'v1', credentials=creds)
        return True

    def download_photos(self):
        try:
            response = requests.get(self.url)
            response.raise_for_status()
            photos = self.extract_photo_urls(response.text)
            self.save_photos(photos)
        except requests.exceptions.RequestException as e:
            print(f"Error downloading photos: {e}")
    
    def extract_album_id(self):
        print(f'🔍 Extracting album ID from URL: {self.url}')
        # Extract album ID from the URL
        patterns = [
            r'photos\.google\.com/share/([A-Za-z0-9_-]+)',
            r'photos\.app\.goo\.gl/([A-Za-z0-9]+)',
            r'key=([A-Za-z0-9_-]+)'
        ]
        for pattern in patterns:
            match = re.search(pattern, self.url)
            if match:
                return match.group(1)
        return None
    
    def fetch_album_content(self, album_id):
        """Fetch the album and media items using Google Photos API or web scraping."""
        if self.service:
            try:
                # Get the shared album
                album = self.service.sharedAlbums().get(shareToken=album_id).execute()
                album_id_full = album['id']
                print(f"Found album: {album.get('title', 'Untitled')}")
                
                # Search for media items in the album
                media_items = []
                next_page_token = None
                while True:
                    request = self.service.mediaItems().search(
                        body={
                            'albumId': album_id_full,
                            'pageSize': 100,
                            'pageToken': next_page_token
                        }
                    )
                    response = request.execute()
                    media_items.extend(response.get('mediaItems', []))
                    next_page_token = response.get('nextPageToken')
                    if not next_page_token:
                        break
                
                print(f"Found {len(media_items)} media items in the album.")
                return media_items
            except Exception as e:
                print(f"❌ API failed: {e}. Falling back to web scraping.")
        
        # Fallback to web scraping
        print(f"🌐 Fetching album content using web scraping...")
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
        response = requests.get(f'https://photos.google.com/share/{album_id}', headers=headers)
        response.raise_for_status()
        return_html = response.text
        
        media_items = []
        json_matches = re.findall(r'(\[\s*\{[^}]*"url"[^}]*\}\s*\])', return_html, re.DOTALL)
        json_matches.extend(re.findall(r'(\{[^}]*"mediaItems"[^}]*\})', return_html, re.DOTALL))

        for json_str in json_matches:
            try:
                data = json.loads(json_str)
                if isinstance(data, list):
                    for item in data:
                        if isinstance(item, dict) and 'url' in item:
                            media_items.append(item)
                elif isinstance(data, dict) and 'mediaItems' in data:
                    media_items.extend(data['mediaItems'])
            except:
                continue
        # Fallback: extract direct image URLs (lh3.googleusercontent.com or similar)
        url_pattern = r'(https?://lh3\.googleusercontent\.com/[^"\']+?)(?=["\'])'
        urls = re.findall(url_pattern, return_html)
        for url in urls:
            #Clean and add the URLs
            clean_url = url.split('=')[0]  # Remove any parameters
            media_items.append({'url': clean_url})

        #Deduplicate media items based on URL
        unique_items = []
        seen = set()
        for item in media_items:
            if 'url' in item and item['url'] not in seen:
                seen.add(item['url'])
                unique_items.append(item)
        
        print(f"Found {len(unique_items)} media items in the album.")
        return unique_items
    
    def download_media(self, item, output_dir, session):
        url  = item.get('url') or item.get('baseUrl')
        if not url:
            return
        
        parsed = urlparse(url)
        filename = os.path.basename(unquote(parsed.path))
        if not filename or '.' not in filename:
            ext = "jpg" if "image" in url else "mp4"
            filename = f"google_photo_{int(time.time() * 1000)}.{ext}"
        filepath = os.path.join(output_dir, filename)

        if os.path.exists(filepath):
            print(f"File already exists, skipping: {filename}")
            return
        
        try:
            with session.get(url, stream=True, timeout=60) as r:
                r.raise_for_status()
                total_size = int(r.headers.get('content-length', 0))
                with open(filepath, 'wb') as f:
                    with tqdm(total=total_size, unit='B', unit_scale=True, desc=filename[:40]) as progress:
                        for chunk in r.iter_content(chunk_size=8192):
                            f.write(chunk)
                            progress.update(len(chunk))
        except requests.exceptions.RequestException as e:
            print(f"Error downloading {filename}: {e}")
    
    def main(self):
        parser = argparse.ArgumentParser(description='Download photos from a Google Photos album URL.')

        parser.add_argument('url', help='The URL of the Google Photos album to download from.')
        parser.add_argument('-o', '--output', default='downloaded_photos', help='The directory to save downloaded photos (default: downloaded_photos).')
        parser.add_argument('-t', '--threads', type=int, default=4, help='Number of concurrent download threads (default: 4).')
        parser.add_argument('--max',type=int, default=0, help='Maximum number of photos to download (default: 0 for all).')
        parser.add_argument('--auth', action='store_true', help='Use OAuth authentication for private albums.')
        args = parser.parse_args()
        self.url = args.url
        
        if args.auth:
            if not self.authenticate():
                return
        
        album_key = self.extract_album_id()
        if not album_key:
            print("❌ Could not extract album identifier from the link.")
            print("Make sure the link is a valid shared Google Photos album (e.g., https://photos.google.com/share/... or photos.app.goo.gl/...)")
            return
        print(f"Extracted album ID: {album_key}")

        media_items = self.fetch_album_content(album_key)
        if args.max > 0:
            media_items = media_items[:args.max]
        if not media_items:
            print("⚠️ No media items found. The album might be private or the structure changed.")
            print("Try opening the link in your browser and using 'Download all' manually.")
            return
        os.makedirs(args.output, exist_ok=True)
        with requests.Session() as session:
            session.headers.update({'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'})
            for item in media_items:
                self.download_media(item, args.output, session)
                time.sleep(0.2)  # Small delay to avoid overwhelming the server
        print("✅ Download completed.")
        if self.driver:
            self.driver.quit()


if __name__ == "__main__":
    downloader = GooglePhotosDownloader(None, None)
    downloader.main()

    

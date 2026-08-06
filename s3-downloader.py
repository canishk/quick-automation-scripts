import boto3
import os
import logging
import shutil
import argparse
import time
import uuid
from botocore.exceptions import ClientError, NoCredentialsError
from tqdm import tqdm


def _remove_if_exists(path):
    if os.path.exists(path):
        os.remove(path)


class S3Downloader:
    def __init__(self, bucket_name, main_folder=None, delete_source=False, destination=None):
        self.bucket_name = bucket_name
        self.main_folder = main_folder
        self.delete_source = delete_source
        self.destination = destination or os.getcwd()
        self.s3_client = boto3.client(
            's3'
        )
        logging.basicConfig(level=logging.INFO)

    def zip_s3_files(self, bucket_name, prefix, zip_file_path, delete_source=False):
        unique_id = str(uuid.uuid4())[:8]
        temp_dir = os.path.join(self.destination, f'temp_download_{unique_id}')
        tqdm.write(f"Downloading files from bucket '{bucket_name}' with prefix '{prefix}'...")
        try:
            os.makedirs(temp_dir, exist_ok=True)

            response = self.s3_client.list_objects_v2(Bucket=bucket_name, Prefix=prefix)
            if 'Contents' not in response:
                logging.warning(f"No files found in bucket '{bucket_name}' with prefix '{prefix}'")
                return

            downloadable = []
            dot_file_keys = []
            folder_marker_keys = []
            for obj in response['Contents']:
                file_key = obj['Key']
                if file_key.rstrip('/') == prefix.rstrip('/'):
                    continue
                if file_key.endswith('/'):
                    folder_marker_keys.append(file_key)
                    continue
                relative_path = file_key[len(prefix):].lstrip('/')
                if not relative_path:
                    continue
                if os.path.basename(relative_path).startswith('.'):
                    dot_file_keys.append(file_key)
                    continue
                downloadable.append((obj, file_key, relative_path))

            if not downloadable:
                if dot_file_keys and (delete_source or self.delete_source):
                    try:
                        self.s3_client.delete_objects(
                            Bucket=bucket_name,
                            Delete={'Objects': [{'Key': key} for key in dot_file_keys]}
                        )
                        tqdm.write(f"Deleted {len(dot_file_keys)} dot-file(s) from S3 (skipped download)")
                    except ClientError as e:
                        logging.error(f"Failed to delete dot-files: {e}")
                    return
                logging.warning(f"No downloadable files in bucket '{bucket_name}' with prefix '{prefix}'")
                return

            if dot_file_keys:
                tqdm.write(f"Skipping {len(dot_file_keys)} dot-file(s)")

            downloaded_keys = []
            for obj, file_key, relative_path in tqdm(downloadable, desc="Files", unit="file"):
                local_file_path = os.path.join(temp_dir, relative_path)
                parent_dir = os.path.dirname(local_file_path)
                if parent_dir:
                    os.makedirs(parent_dir, exist_ok=True)
                _remove_if_exists(local_file_path)

                byte_bar = tqdm(
                    total=obj['Size'],
                    unit='B',
                    unit_scale=True,
                    leave=False,
                    desc=os.path.basename(relative_path),
                )
                try:
                    self.s3_client.download_file(
                        bucket_name,
                        file_key,
                        local_file_path,
                        Callback=byte_bar.update,
                    )
                    downloaded_keys.append(file_key)
                finally:
                    byte_bar.close()

            base_name = zip_file_path.replace('.zip', '')
            _remove_if_exists(zip_file_path)
            shutil.make_archive(base_name, 'zip', temp_dir)
            tqdm.write(f"Created zip file at {zip_file_path}")

            # Delete source files and folder markers in S3 after successful zip creation (optional)
            if delete_source or self.delete_source:
                s3_keys_to_delete = downloaded_keys + dot_file_keys + folder_marker_keys
                if s3_keys_to_delete:
                    try:
                        self.s3_client.delete_objects(
                            Bucket=bucket_name,
                            Delete={'Objects': [{'Key': key} for key in s3_keys_to_delete]}
                        )
                        tqdm.write(f"Deleted {len(s3_keys_to_delete)} file(s) from S3 after successful zip")
                    except ClientError as e:
                        logging.error(f"Failed to delete source objects: {e}")

        except NoCredentialsError:
            logging.error("AWS credentials not found. Please provide valid credentials.")
        except ClientError as e:
            logging.error(f"An error occurred: {e}")
        except OSError as e:
            logging.error(f"File system error: {e}")
        except Exception as e:
            logging.error(f"An unexpected error occurred: {e}")
        finally:
            # Clean up the temporary directory with retry
            for attempt in range(5):
                try:
                    if os.path.exists(temp_dir):
                        shutil.rmtree(temp_dir)
                    break
                except OSError as e:
                    if attempt < 4:
                        logging.warning(f"Failed to clean up temp directory (attempt {attempt + 1}): {e}")
                        time.sleep(1)  # Wait before retrying
                    else:
                        logging.error(f"Failed to clean up temp directory after 5 attempts: {e}")

    def main(self):
        bucket_dir = os.path.join(self.destination, self.bucket_name)
        os.makedirs(bucket_dir, exist_ok=True)
        logging.info(f"Created directory '{bucket_dir}' for storing zip files.")
        try:
            logging.info(f"Connecting to S3 bucket '{self.bucket_name}'...")
            
            if self.main_folder:
                # Download from within the specified main folder
                # Ensure main_folder has a trailing slash for proper S3 prefix handling
                folder_prefix = self.main_folder if self.main_folder.endswith('/') else self.main_folder + '/'
                logging.info(f"Using main folder: '{folder_prefix}'")
                paginator = self.s3_client.get_paginator('list_objects_v2')
                
                root_has_files = False
                top_level_folders = []
                # List contents within the main folder
                for page in paginator.paginate(Bucket=self.bucket_name, Prefix=folder_prefix, Delimiter='/'):
                    if 'Contents' in page:
                        root_has_files = True
                    for common_prefix in page.get('CommonPrefixes', []):
                        top_level_folders.append(common_prefix['Prefix'])
                
                # if root_has_files:
                #     zip_file_path = os.path.join(self.bucket_name, f"{self.main_folder.strip('/')}_root.zip")
                #     self.zip_s3_files(self.bucket_name, folder_prefix, zip_file_path)
                logging.info(f"top level folders: {top_level_folders}")
                for folder in top_level_folders:
                    # Extract only the subfolder name without the main folder prefix
                    subfolder_name = folder[len(folder_prefix):].strip('/')
                    logging.info(f"Processing folder '{folder}'...")
                    zip_file_path = os.path.join(bucket_dir, f"{subfolder_name}.zip")
                    self.zip_s3_files(self.bucket_name, folder, zip_file_path, delete_source=self.delete_source)
            else:
                # Original behavior: download all top-level folders
                paginator = self.s3_client.get_paginator('list_objects_v2')
                
                root_has_files = False
                top_level_folders = []
                for page in paginator.paginate(Bucket=self.bucket_name, Delimiter='/'):
                    if 'Contents' in page:
                        root_has_files = True
                    for common_prefix in page.get('CommonPrefixes', []):
                        top_level_folders.append(common_prefix['Prefix'])
                
                if root_has_files:
                    zip_file_path = os.path.join(bucket_dir, f"{self.bucket_name}_root.zip")
                    self.zip_s3_files(self.bucket_name, '', zip_file_path, delete_source=self.delete_source)
                
                for folder in top_level_folders:
                    logging.info(f"Processing folder '{folder}'...")
                    zip_file_path = os.path.join(bucket_dir, f"{folder.strip('/')}.zip")
                    self.zip_s3_files(self.bucket_name, folder, zip_file_path, delete_source=self.delete_source)
        except NoCredentialsError:
            logging.error("AWS credentials not found. Please provide valid credentials.")
        except Exception as e:
            logging.error(f"An unexpected error occurred: {e}")


    
if __name__ == "__main__":
        parser = argparse.ArgumentParser(
            description="Download each top-level folder (and root files) from an S3 bucket as separate .zip files."
        )
        parser.add_argument('--bucket', help='Name of the S3 bucket')
        parser.add_argument('--folder', help='Main folder prefix within the bucket to download from (optional)')
        parser.add_argument('--delete-source', action='store_true', help='Delete downloaded files and folders from S3 after successful zip creation')
        parser.add_argument('--destination', help='Destination directory for temporary and zip files (default: current working directory)')
        args = parser.parse_args()
        if not args.bucket:
            logging.error("Bucket name is required. Use --bucket to specify the bucket name.")
            exit(1)
        downloader = S3Downloader(args.bucket, args.folder, delete_source=args.delete_source, destination=args.destination)
        downloader.main()
        

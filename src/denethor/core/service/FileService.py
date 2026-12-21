from sqlalchemy.orm import Session
from denethor.core.repository.FileRepository import FileRepository
from denethor.core.model.File import File
from denethor.provenance.file_hashes import FileHashError
from sqlalchemy import tuple_, insert

# What the message of a hash other than the recorded one says after the two hashes (README.md, "2. Import a run")
DIVERGENT_HASH_HELP = (
    "Probable causes: a copy of the file with other line endings (CRLF), the same location rewritten with other "
    "content, or an altered log. Ways out: import the execution into another database; or check the bytes of the "
    "file (sha256sum) and, if the recorded value is the wrong one, fix the row of file (README.md, \"2. Import a "
    "run\").")


class FileService:
    def __init__(self, session: Session):
        self.file_repository = FileRepository(session)

    def get_or_create(self, file: File):
        # Validate required fields
        if not all([file.file_name, file.file_bucket, file.file_path]):
            raise ValueError(
                "The File object must have 'file_name', 'file_bucket', and 'file_path' attributes"
            )

        # Search for the file by file_name, file_bucket, and file_path
        existing_file = (
            self.file_repository.session.query(File)
            .filter_by(
                file_name=file.file_name,
                file_bucket=file.file_bucket,
                file_path=file.file_path,
            )
            .first()
        )
        if existing_file:
            return existing_file, False

        # If not found, create and save the file
        file_db, created = self.file_repository.get_or_create(file)
        return file_db, created

    
    def process_files_in_batch(self, files: list[File]):
        """
        Handles the batch creation or retrieval of files.

        A file is looked up by name, bucket and path. A file already recorded keeps its row; if its hash differs from
        the one given, ``FileHashError`` is raised and nothing is written or updated (the recorded value is kept).
        The same file with two hashes among ``files`` raises ``FileHashError`` too. The new rows are flushed, not
        committed: the caller ends the transaction.

        Args:
            files (list[File]): A list of File objects.

        Returns:
            dict: A mapping of (file_name, file_bucket, file_path) to File objects from the database.
        """
        # Extract unique files using tuples as keys; one file with two hashes is an error
        unique_files = {}
        for file in files:
            key = (file.file_name, file.file_bucket, file.file_path)
            if key in unique_files and unique_files[key].file_hash_code != file.file_hash_code:
                raise FileHashError(f"file {file.file_name} (bucket {file.file_bucket}, path {file.file_path}) has "
                                    f"two hashes: {unique_files[key].file_hash_code} and {file.file_hash_code}")
            unique_files[key] = file

        # Build a list of tuples for correlated filtering
        file_filters = list(unique_files.keys())

        # Query existing files with correlated filters
        existing_files = (
            self.file_repository.session.query(File)
            .filter(
                tuple_(File.file_name, File.file_bucket, File.file_path).in_(
                    file_filters
                )
            )
            .all()
        )

        # Map existing files by their unique tuple key
        existing_files_map = {
            (file.file_name, file.file_bucket, file.file_path): file
            for file in existing_files
        }

        # A file already recorded with another hash: an error, before anything is written
        for key, file in unique_files.items():
            recorded = existing_files_map.get(key)
            if recorded is not None and recorded.file_hash_code != file.file_hash_code:
                raise FileHashError(
                    f"file {file.file_name} (bucket {file.file_bucket}, path {file.file_path}) is recorded with "
                    f"file_hash_code {recorded.file_hash_code}, and the log (or the manifest, for a log without "
                    f"FileHash) gives {file.file_hash_code}: nothing of the activation was written, and the recorded "
                    f"value was not changed. {DIVERGENT_HASH_HELP}")

        # Insert new files in batch
        new_files = [
            file for key, file in unique_files.items() if key not in existing_files_map
        ]
        if new_files:
            self.file_repository.session.execute(
                insert(File).values(
                    [
                        {
                            "file_name": file.file_name,
                            "file_bucket": file.file_bucket,
                            "file_path": file.file_path,
                            "file_size": file.file_size,
                            "file_hash_code": file.file_hash_code,
                        }
                        for file in new_files
                    ]
                )
            )

            # Query again to include newly inserted files
            new_files_map = {
                (file.file_name, file.file_bucket, file.file_path): file
                for file in self.file_repository.session.query(File)
                .filter(
                    tuple_(File.file_name, File.file_bucket, File.file_path).in_(
                        file_filters
                    )
                )
                .all()
            }
            existing_files_map.update(new_files_map)

        return existing_files_map

"""Create the test files of the file_metrics utility (500 KB to 50 MB) in resources/data/test_download_files/.

Running the script deletes the files already in that folder before creating the new ones; importing it does nothing.

Usage: python src/file_metrics/generate_test_files.py
"""
import os
from pathlib import Path

# The folder where the files are created (from the root of the repository).
output_dir = str(Path(__file__).resolve().parents[2] / "resources" / "data" / "test_download_files")

# The sizes of the files to create, in bytes.
sizes = {
    "500KB": 500 * 1024,
    "1MB": 1 * 1024 * 1024,
    "5MB": 5 * 1024 * 1024,
    "10MB": 10 * 1024 * 1024,
    "50MB": 50 * 1024 * 1024,
}

# A "lorem ipsum" sample text.
lorem_ipsum_text = """
Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor incididunt ut labore et dolore magna aliqua.
Ut enim ad minim veniam, quis nostrud exercitation ullamco laboris nisi ut aliquip ex ea commodo consequat.
Duis aute irure dolor in reprehenderit in voluptate velit esse cillum dolore eu fugiat nulla pariatur.
Excepteur sint occaecat cupidatat non proident, sunt in culpa qui officia deserunt mollit anim id est laborum.
"""


def main():
    # Create the output folder if it does not exist.
    os.makedirs(output_dir, exist_ok=True)

    # Remove the old files
    for filename in os.listdir(output_dir):
        file_path = os.path.join(output_dir, filename)
        if os.path.isfile(file_path):
            os.unlink(file_path)

    # Write the files.
    for size_name, size_in_bytes in sizes.items():
        file_path = os.path.join(output_dir, f"{size_name}.txt")
        print(f"Writing {file_path} ({size_name})...")
        with open(file_path, "w") as f:
            bytes_written = 0
            while bytes_written < size_in_bytes:
                f.write(lorem_ipsum_text)
                bytes_written = f.tell()
        # Truncate the file to the exact size
        with open(file_path, 'rb+') as f:
            f.seek(size_in_bytes)
            f.truncate()

    print("Files written.")


if __name__ == "__main__":
    main()

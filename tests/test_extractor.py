import io
import os
import zipfile
from pathlib import Path

import pytest

from src.libs.ingestion.extractor import ArchiveExtractor
from src.libs.utils.exceptions import ExtractionError


def make_zip_in_memory(files):
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, 'w') as z:
        for name, content in files.items():
            z.writestr(name, content)
    bio.seek(0)
    return bio.getvalue()


def test_extractor_success(tmp_path):
    zip_bytes = make_zip_in_memory({'inner.txt': 'hello', 'folder/inner2.txt': 'world'})
    archive_path = tmp_path / 'test.zip'
    archive_path.write_bytes(zip_bytes)

    extracted = ArchiveExtractor.extract_from_zip(zip_path=archive_path, target_file='inner.txt', destination=tmp_path / 'out' / 'inner.txt', max_extract_mb=1)

    assert (tmp_path / 'out' / 'inner.txt').exists()
    # Also extract the folder/inner2.txt file and validate
    extracted2 = ArchiveExtractor.extract_from_zip(zip_path=archive_path, target_file='folder/inner2.txt', destination=tmp_path / 'out' / 'folder' / 'inner2.txt', max_extract_mb=1)
    assert (tmp_path / 'out' / 'folder' / 'inner2.txt').read_text() == 'world'


def test_extractor_zip_slip(tmp_path):
    # Create a zip which tries to write outside the target directory
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, 'w') as z:
        z.writestr('../evil.txt', 'pwn')
    bio.seek(0)
    archive_path = tmp_path / 'evil.zip'
    archive_path.write_bytes(bio.getvalue())

    with pytest.raises(ExtractionError):
        ArchiveExtractor.extract_from_zip(zip_path=archive_path, target_file='../evil.txt', destination=tmp_path / 'out' / 'evil.txt', max_extract_mb=1)


def test_extractor_too_big(tmp_path):
    # Create a zip with a large file
    big_content = 'a' * (1024 * 1024 * 3)  # 3MB
    zip_bytes = make_zip_in_memory({'big.bin': big_content})
    archive_path = tmp_path / 'big.zip'
    archive_path.write_bytes(zip_bytes)

    with pytest.raises(ExtractionError):
        ArchiveExtractor.extract_from_zip(zip_path=archive_path, target_file='big.bin', destination=tmp_path / 'out' / 'big.bin', max_extract_mb=1)

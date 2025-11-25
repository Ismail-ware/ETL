import os
from pathlib import Path
import io
import types
import requests

import pytest

from src.libs.ingestion.downloader import FileDownloader
from src.libs.utils.exceptions import DownloadError


class DummyResponse:
    def __init__(self, content_chunks, headers=None, status_code=200, raise_exc=None):
        self.content_chunks = content_chunks
        self.headers = headers or {}
        self.status_code = status_code
        self._raise_exc = raise_exc

    def raise_for_status(self):
        if self._raise_exc:
            raise self._raise_exc

    def iter_content(self, chunk_size):
        for c in self.content_chunks:
            yield c

    def close(self):
        pass

    # context manager
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class DummySession:
    def __init__(self, responses):
        self._responses = list(responses)

    def get(self, url, stream=True, verify=True, timeout=None):
        if not self._responses:
            raise requests.RequestException("No more responses")
        res = self._responses.pop(0)
        if isinstance(res, Exception):
            raise res
        return res


def test_downloader_success(tmp_path):
    content = [b'abc', b'def']
    resp = DummyResponse(content_chunks=content, headers={"content-length": "6"}, status_code=200)
    session = DummySession([resp])

    fd = FileDownloader(timeout=10, max_retries=1, chunk_size=3, max_download_mb=1, session=session)
    dest = tmp_path / 'out.txt'
    res_path = fd.download(url='http://x', destination=dest, expected_checksum=None, skip_if_valid=False)

    assert res_path.exists()
    assert res_path.read_bytes() == b'abcdef'


def test_downloader_retries_and_success(tmp_path):
    # First attempt raises, second returns good response
    resp_good = DummyResponse(content_chunks=[b'1', b'2'], headers={"content-length": "2"})
    session = DummySession([requests.RequestException('fail'), resp_good])

    fd = FileDownloader(timeout=1, max_retries=2, chunk_size=1, max_download_mb=1, session=session)
    dest = tmp_path / 'out2.txt'
    # Monkey-patch session.get to raise first time - we actually used DummySession with exception as first
    res_path = fd.download(url='http://x', destination=dest, expected_checksum=None, skip_if_valid=False)
    assert res_path.exists()
    assert res_path.read_bytes() == b'12'


def test_downloader_size_limit_exceeded(tmp_path):
    content = [b'a' * 1024 * 1024 * 2]  # 2MB
    resp = DummyResponse(content_chunks=content, headers={"content-length": str(2 * 1024 * 1024)})
    session = DummySession([resp])

    fd = FileDownloader(timeout=10, max_retries=1, chunk_size=1024, max_download_mb=1, session=session)
    dest = tmp_path / 'big.txt'
    with pytest.raises(DownloadError):
        fd.download(url='http://x', destination=dest, expected_checksum=None, skip_if_valid=False)

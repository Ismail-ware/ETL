import os
import sys
import time
import threading
import logging
from pathlib import Path
from typing import Optional, Set
import requests
from tqdm import tqdm

from src.libs.ingestion.validator import FileValidator
from src.libs.utils.exceptions import DownloadError, ValidationError

logger = logging.getLogger(__name__)

# Non-retriable HTTP status codes
_NON_RETRIABLE_STATUS: Set[int] = {400, 401, 403, 404, 422}


class FileDownloader:
    """
    Robust file downloader with:
      - requests.Session reuse
      - context-managed response (ensures connection return)
      - consistent chunk sizing
      - streamed size enforcement (when content-length missing or wrong)
      - atomic write via tmp file + os.replace
      - flush + fsync before replace
      - optional concurrency-safe tmp filename (pid + thread)
      - optional progress bar which disables automatically in non-interactive envs
      - retry with exponential backoff
    """

    def __init__(
        self,
        timeout: int = 300,
        max_retries: int = 3,
        verify_ssl: bool = True,
        chunk_size: int = 65536,
        max_download_mb: int = 5000,
        progress: Optional[bool] = None,  # None => auto detect via isatty
        session: Optional[requests.Session] = None,
    ):
        if chunk_size <= 0:
            from src.libs.utils.exceptions import ValidationError
            raise ValidationError("chunk_size must be > 0")
        self.timeout = timeout
        self.max_retries = max_retries
        self.verify_ssl = verify_ssl
        self.chunk_size = chunk_size
        self.max_download_mb = max_download_mb
        self.progress = progress if progress is not None else sys.stdout.isatty()
        self.session = session or requests.Session()

    # Context manager for the downloader itself so we can close the session cleanly
    def __enter__(self) -> "FileDownloader":
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            self.session.close()
        except Exception:
            logger.exception("Failed to close requests session")

    def close(self) -> None:
        """Close the underlying requests session."""
        try:
            self.session.close()
        except Exception:
            logger.exception("Failed to close requests session")

    def _tmp_path_for(self, destination: Path) -> Path:
        """
        Create a concurrency-safe temporary filename in the same directory as destination.
        Use pid + thread id to reduce race.
        """
        suffix = destination.suffix + f".part.{os.getpid()}.{threading.get_ident()}"
        return destination.with_suffix(suffix)

    def download(
        self,
        url: str,
        destination: Path,
        expected_checksum: Optional[str] = None,
        skip_if_valid: bool = True,
    ) -> Path:
        """
        Download a file with retries, streamed size enforcement, atomic commit, and optional checksum validation.

        Raises DownloadError on final failure.
        """
        destination = Path(destination)

        # Skip if already exists and valid
        if skip_if_valid and FileValidator.file_exists_and_valid(destination, expected_checksum, chunk_size=self.chunk_size):
            logger.info("Using existing valid file: %s", destination)
            return destination

        destination.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._tmp_path_for(destination)

        last_exc: Optional[Exception] = None

        for attempt in range(1, self.max_retries + 1):
            try:
                logger.info("Downloading %s (attempt %d/%d)", url, attempt, self.max_retries)

                # Use context manager to ensure response is closed and returned to pool
                with self.session.get(
                    url,
                    stream=True,
                    verify=self.verify_ssl,
                    timeout=self.timeout,
                ) as response:
                    status = response.status_code

                    # Raise for HTTP errors so we can decide retry logic
                    try:
                        response.raise_for_status()
                    except requests.HTTPError as e:
                        if status in _NON_RETRIABLE_STATUS:
                            raise DownloadError(f"Non-retriable HTTP error {status} for {url}") from e
                        raise

                    # Parse header if present
                    header_total = response.headers.get("content-length")
                    total_size = int(header_total) if header_total and header_total.isdigit() else 0
                    if total_size:
                        size_mb = total_size / (1024 * 1024)
                        if self.max_download_mb and size_mb > self.max_download_mb:
                            raise DownloadError(f"File size too large according to header ({size_mb:.1f} MB)")

                    # Download stream, tracking actual bytes
                    downloaded = 0
                    progress_disable = not self.progress
                    with open(tmp_path, "wb") as f:
                        try:
                            with tqdm(
                                total=total_size if total_size else None,
                                unit="B",
                                unit_scale=True,
                                desc=destination.name,
                                disable=progress_disable,
                            ) as pbar:
                                for chunk in response.iter_content(self.chunk_size):
                                    if not chunk:
                                        continue
                                    f.write(chunk)
                                    downloaded += len(chunk)
                                    pbar.update(len(chunk))

                                    # enforce max_download_mb based on actual bytes received
                                    if self.max_download_mb and downloaded > (self.max_download_mb * 1024 * 1024):
                                        raise DownloadError(
                                            f"Downloaded content exceeds allowed threshold: {self.max_download_mb} MB"
                                        )
                                # explicitly flush & fsync to persist data safely to disk
                                f.flush()
                                os.fsync(f.fileno())
                        except Exception:
                            # Ensure partial tmp file cleaned (but don't mask the real exception)
                            raise

                logger.info("Downloaded to temp path: %s", tmp_path)

                # Validate checksum (compute on tmp_path) if provided
                if expected_checksum:
                    try:
                        FileValidator.verify_checksum(tmp_path, expected_checksum, chunk_size=self.chunk_size)
                    except ValidationError as e:
                        # Wrap validation error so retry logic treats it explicitly but final error will be DownloadError
                        raise DownloadError(f"Checksum verification failed for {url}: {e}") from e

                # Atomic move into final location
                os.replace(tmp_path, destination)
                logger.info("Atomically committed: %s", destination)

                return destination

            except (requests.RequestException, IOError, OSError, DownloadError) as exc:
                last_exc = exc
                logger.warning("Download attempt %d failed: %s", attempt, exc)

                # best-effort cleanup of tmp file
                try:
                    if tmp_path.exists():
                        tmp_path.unlink()
                except Exception as e_clean:
                    logger.warning("Failed cleaning temp file %s: %s", tmp_path, e_clean)

                if attempt < self.max_retries:
                    backoff = 2 ** attempt
                    logger.info("Retrying in %ds...", backoff)
                    time.sleep(backoff)
                    continue
                else:
                    # Final failure: raise DownloadError if not already one
                    if not isinstance(exc, DownloadError):
                        raise DownloadError(f"Download failed after {attempt} attempts: {exc}") from exc
                    raise

        # unreachable, but keep to satisfy type-checkers
        raise DownloadError("Unexpected failure: max retries exceeded.")


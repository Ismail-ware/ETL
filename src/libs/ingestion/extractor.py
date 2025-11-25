import os
import zipfile
import logging
import threading
from pathlib import Path
from typing import Optional

from src.libs.utils.exceptions import ExtractionError, ValidationError
from src.libs.ingestion.validator import FileValidator

logger = logging.getLogger(__name__)


def _is_within_directory(directory: Path, target: Path) -> bool:
    """Return True if target is inside directory (prevents zip-slip)."""
    try:
        directory_resolved = directory.resolve()
        target_resolved = target.resolve()
        # Use common_path for robust checking
        return directory_resolved in target_resolved.parents or directory_resolved == target_resolved
    except (ValueError, RuntimeError):
        # Resolution failed or paths on different drives
        return False


class ArchiveExtractor:
    """
    Secure ZIP extractor with:
    - Zip-slip protection (validated before extraction)
    - Atomic extraction via temporary files
    - Per-file size limits
    - Checksum verification
    - Automatic cleanup on failure
    """

    @staticmethod
    def extract_from_zip(
        zip_path: Path,
        target_file: str,
        destination: Optional[Path] = None,
        expected_checksum: Optional[str] = None,
        skip_if_valid: bool = True,
        max_extract_mb: Optional[int] = None,
        chunk_size: int = 65536,
    ) -> Path:
        """
        Extract a specific file from a ZIP archive.

        Args:
            zip_path: Path to ZIP file
            target_file: Name of file inside ZIP to extract
            destination: Where to save extracted file (defaults to target_file name)
            expected_checksum: Optional SHA256 checksum for validation
            skip_if_valid: Skip extraction if file exists and is valid
            max_extract_mb: Maximum allowed uncompressed size in MB
            chunk_size: Chunk size for streaming extraction

        Returns:
            Path to extracted file

        Raises:
            ExtractionError: On extraction failures
            ValidationError: On checksum validation failures
        """
        zip_path = Path(zip_path)
        destination = Path(destination) if destination else Path(target_file)

        if chunk_size <= 0:
            from src.libs.utils.exceptions import ValidationError
            raise ValidationError("chunk_size must be > 0")

        # Skip if already valid
        if skip_if_valid and destination.exists():
            if expected_checksum:
                try:
                    if FileValidator.file_exists_and_valid(
                        destination, expected_checksum, chunk_size=chunk_size
                    ):
                        logger.info("Skipping extraction - file already valid: %s", destination)
                        return destination
                    logger.warning("Existing file invalid, re-extracting: %s", destination)
                    destination.unlink(missing_ok=True)
                except Exception as e:
                    logger.warning("Validation failed, re-extracting: %s", e)
                    destination.unlink(missing_ok=True)
            else:
                logger.info("Using existing file (no checksum): %s", destination)
                return destination

        if not zip_path.exists():
            raise ExtractionError(f"Zip file not found: {zip_path}")

        tmp_file_path = None

        try:
            logger.info("Extracting '%s' from %s...", target_file, zip_path.name)
            
            with zipfile.ZipFile(zip_path, "r") as zip_ref:
                # Validate target exists
                if target_file not in zip_ref.namelist():
                    available = zip_ref.namelist()[:5]
                    raise ExtractionError(
                        f"File '{target_file}' not found in {zip_path.name}. "
                        f"Available: {', '.join(available)}..."
                    )

                member = zip_ref.getinfo(target_file)
                uncompressed_size = member.file_size

                # SECURITY: Validate no zip-slip BEFORE extraction
                potential_path = (destination.parent / member.filename).resolve()
                if not _is_within_directory(destination.parent, potential_path):
                    raise ExtractionError(
                        f"Zip-slip attack detected: '{member.filename}' would extract "
                        f"outside target directory"
                    )

                # Check size limit
                if max_extract_mb is not None:
                    size_mb = uncompressed_size / (1024 * 1024)
                    if size_mb > max_extract_mb:
                        raise ExtractionError(
                            f"File too large: {size_mb:.1f} MB (limit: {max_extract_mb} MB)"
                        )

                # Prepare destination
                destination.parent.mkdir(parents=True, exist_ok=True)
                tmp_suffix = f".part.{os.getpid()}.{threading.get_ident()}"
                tmp_file_path = destination.with_suffix(destination.suffix + tmp_suffix)

                # Stream extraction with size enforcement
                with zip_ref.open(member, "r") as src, open(tmp_file_path, "wb") as dst:
                    bytes_written = 0
                    max_bytes = max_extract_mb * 1024 * 1024 if max_extract_mb else None

                    while True:
                        chunk = src.read(chunk_size)
                        if not chunk:
                            break
                        
                        dst.write(chunk)
                        bytes_written += len(chunk)

                        # Enforce size limit during extraction
                        if max_bytes and bytes_written > max_bytes:
                            raise ExtractionError(
                                f"Extracted content exceeds {max_extract_mb} MB limit"
                            )

                    # Flush to disk
                    dst.flush()
                    os.fsync(dst.fileno())

                # Validate extracted size matches ZIP metadata
                if bytes_written != uncompressed_size:
                    logger.warning(
                        "Size mismatch: expected %d bytes, extracted %d bytes",
                        uncompressed_size, bytes_written
                    )

                # Atomic move to final destination
                os.replace(tmp_file_path, destination)
                tmp_file_path = None
                logger.info("Extracted to: %s", destination)

            # Verify checksum if provided
            if expected_checksum:
                FileValidator.verify_checksum(destination, expected_checksum, chunk_size=chunk_size)

            return destination

        except zipfile.BadZipFile as e:
            logger.error("Corrupted ZIP file: %s", e)
            raise ExtractionError(f"ZIP file is corrupted: {e}") from e

        except (IOError, OSError) as e:
            logger.error("File system error during extraction: %s", e)
            raise ExtractionError(f"Failed to extract '{target_file}': {e}") from e

        finally:
            # Cleanup temporary file
            if tmp_file_path and tmp_file_path.exists():
                try:
                    tmp_file_path.unlink()
                    logger.debug("Cleaned up temp file: %s", tmp_file_path)
                except Exception as e:
                    logger.warning("Failed to cleanup temp file %s: %s", tmp_file_path, e)
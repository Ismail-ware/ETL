
# validator.py
import hashlib
import hmac
import logging
from pathlib import Path
from typing import Optional

from src.libs.utils.exceptions import ValidationError  # adjust if different

logger = logging.getLogger(__name__)


class FileValidator:
    """Validates file integrity using SHA256 checksums, with secure digest compare."""

    @staticmethod
    def _normalize_checksum(checksum: str) -> str:
        """Normalize and validate checksum format (hex lowercase, 64 chars)."""
        if not checksum:
            raise ValidationError("Expected checksum is empty")

        checksum = checksum.strip().lower()

        if len(checksum) != 64 or any(c not in "0123456789abcdef" for c in checksum):
            raise ValidationError(f"Invalid SHA256 checksum format: {checksum}")

        return checksum

    @staticmethod
    def calculate_sha256(filepath: Path, chunk_size: int = 65536) -> str:
        """Calculate SHA256 checksum of a file with chunked reading."""
        if chunk_size <= 0:
            raise ValidationError("chunk_size must be > 0")

        logger.debug("Calculating SHA256 for %s", filepath)
        try:
            digest = hashlib.sha256()
            with open(filepath, "rb") as f:
                for chunk in iter(lambda: f.read(chunk_size), b""):
                    digest.update(chunk)
            checksum = digest.hexdigest()
            logger.debug("Checksum for %s: %s", filepath, checksum)
            return checksum
        except Exception as e:
            logger.exception("Failed to read file for checksum: %s", e)
            raise ValidationError(f"Cannot calculate checksum for {filepath}: {e}") from e

    @staticmethod
    def verify_checksum(
        filepath: Path,
        expected_checksum: str,
        chunk_size: int = 65536,
        raise_on_mismatch: bool = True,
    ) -> bool:
        """Verify file checksum matches expected value using timing-safe comparison."""
        expected_checksum = FileValidator._normalize_checksum(expected_checksum)

        actual = FileValidator.calculate_sha256(filepath, chunk_size=chunk_size)

        # Use timing-safe comparison
        if not hmac.compare_digest(actual, expected_checksum):
            msg = (
                f"Checksum mismatch for {filepath}\n"
                f"Expected: {expected_checksum}\n"
                f"Got:      {actual}"
            )
            logger.error(msg)
            if raise_on_mismatch:
                raise ValidationError(msg)
            return False

        logger.info("Checksum OK: %s", filepath)
        return True

    @staticmethod
    def file_exists_and_valid(
        filepath: Path,
        expected_checksum: Optional[str] = None,
        chunk_size: int = 65536
    ) -> bool:
        """
        Check if file exists and optionally verify checksum.

        Returns True if file exists and passes validation.
        """
        if not filepath.exists():
            logger.debug("File does not exist: %s", filepath)
            return False

        if expected_checksum:
            try:
                return FileValidator.verify_checksum(
                    filepath,
                    expected_checksum,
                    chunk_size=chunk_size,
                    raise_on_mismatch=False
                )
            except Exception as e:
                logger.warning("Validation failed for %s: %s", filepath, e)
                return False

        return True

import io
from pathlib import Path
import os
import pytest

from mysql.connector import Error as MySQLError

from src.libs.ingestion.validator import FileValidator
from src.libs.database.connection import DatabaseConnection
from src.libs.utils.exceptions import ValidationError, DatabaseConnectionError


def test_calculate_sha256_and_verify(tmp_path):
    # Create a simple file
    f = tmp_path / 'x.txt'
    f.write_text('hello world')

    checksum = FileValidator.calculate_sha256(f)
    assert isinstance(checksum, str) and len(checksum) == 64

    # verify succeeds
    assert FileValidator.verify_checksum(f, checksum) is True

    # mismatch raises when raise_on_mismatch=True
    bad = '0' * 64
    with pytest.raises(ValidationError):
        FileValidator.verify_checksum(f, bad, raise_on_mismatch=True)

    # mismatch returns False when raise_on_mismatch=False
    assert FileValidator.verify_checksum(f, bad, raise_on_mismatch=False) is False


def test_file_exists_and_valid(tmp_path):
    f = tmp_path / 'f.bin'
    assert FileValidator.file_exists_and_valid(f) is False

    f.write_text('data')
    # existence without checksum returns True
    assert FileValidator.file_exists_and_valid(f) is True

    checksum = FileValidator.calculate_sha256(f)
    # matching checksum
    assert FileValidator.file_exists_and_valid(f, expected_checksum=checksum) is True

    # bad checksum -> False
    assert FileValidator.file_exists_and_valid(f, expected_checksum='0'*64) is False


def test_calculate_sha256_invalid_chunk():
    f = Path('/dev/null')
    with pytest.raises(ValidationError):
        FileValidator.calculate_sha256(f, chunk_size=0)


def test_normalize_checksum_invalid():
    with pytest.raises(ValidationError):
        FileValidator.verify_checksum(Path('/dev/null'), 'badchecksum')


def test_database_connection_validate_params_missing():
    DatabaseConnection.destroy_pool()
    with pytest.raises(DatabaseConnectionError):
        DatabaseConnection._validate_db_params({})


def test_get_connection_without_init_raises():
    DatabaseConnection.destroy_pool()
    with pytest.raises(DatabaseConnectionError):
        with DatabaseConnection.get_connection():
            pass


def test_initialize_pool_handles_failure(monkeypatch):
    DatabaseConnection.destroy_pool()

    def fake_pool_constructor(*args, **kwargs):
        raise MySQLError("boom")

    monkeypatch.setattr('src.libs.database.connection.MySQLConnectionPool', fake_pool_constructor)

    cfg = {"database_params": {"host": "x", "port": 3306, "user": "u", "password": "p", "database": "db"}}

    with pytest.raises(DatabaseConnectionError):
        DatabaseConnection.initialize_pool(cfg)


def test_initialize_pool_and_test_connection_success(monkeypatch):
    DatabaseConnection.destroy_pool()

    class FakeCursor:
        def __init__(self, to_return=(1,)):
            self._to_return = to_return
            self.closed = False

        def execute(self, q):
            return None

        def fetchone(self):
            return self._to_return

        def nextset(self):
            return False

        def close(self):
            self.closed = True

    class FakeConn:
        def __init__(self, fetchone_val=(1,)):
            self._cursor = FakeCursor(fetchone_val)
            self.autocommit = False
            self.closed = False

        def cursor(self, buffered=True):
            return self._cursor

        def close(self):
            self.closed = True

        def commit(self):
            return None

        def rollback(self):
            return None

    class FakePool:
        def __init__(self, conn):
            self._conn = conn

        def get_connection(self):
            return self._conn

    # For success - fetchone returns (1,)
    conn_obj = FakeConn((1,))
    def fake_constructor(*args, **kwargs):
        return FakePool(conn_obj)

    monkeypatch.setattr('src.libs.database.connection.MySQLConnectionPool', fake_constructor)

    cfg = {"database_params": {"host": "x", "port": 3306, "user": "u", "password": "p", "database": "db", "pool_size": 1}}
    DatabaseConnection.initialize_pool(cfg)
    # Should not raise
    DatabaseConnection.test_connection(cfg)

    # For failure - fetchone returns wrong value
    conn_obj2 = FakeConn((0,))
    def fake_constructor2(*args, **kwargs):
        return FakePool(conn_obj2)

    DatabaseConnection.destroy_pool()
    monkeypatch.setattr('src.libs.database.connection.MySQLConnectionPool', fake_constructor2)
    DatabaseConnection.initialize_pool(cfg)
    with pytest.raises(DatabaseConnectionError):
        DatabaseConnection.test_connection(cfg)

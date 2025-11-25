import logging
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Optional, Generator, Dict

import mysql.connector
from mysql.connector.pooling import MySQLConnectionPool, MySQLConnection
from mysql.connector import Error as MySQLError

from src.libs.utils.exceptions import DatabaseConnectionError

logger = logging.getLogger("pipeline.database")


@dataclass(frozen=True)
class DatabaseParams:
    host: str
    port: int
    user: str
    password: str
    database: str
    pool_size: int = 5
    charset: str = "utf8mb4"
    allow_local_infile: bool = True  # Assumes secure environment


class DatabaseConnection:
    """
    Thread-safe MySQL connection pool manager with:
    - Strict config validation
    - Safe pool re-init logic
    - Safe teardown (no private API usage)
    - Context managers for connection + cursor
    """

    _pool: Optional[MySQLConnectionPool] = None
    _pool_params: Optional[DatabaseParams] = None
    _init_lock = threading.Lock()

    # ----------------------------------------------------------------------
    # VALIDATION
    # ----------------------------------------------------------------------
    @classmethod
    def _validate_db_params(cls, config_obj: Dict[str, Any]) -> DatabaseParams:
        db_params = config_obj.get("database_params", {})
        required = ["host", "port", "user", "password", "database"]

        missing = [k for k in required if k not in db_params]
        if missing:
            raise DatabaseConnectionError(
                f"DB config missing required keys: {', '.join(missing)}"
            )

        return DatabaseParams(**db_params)

    # ----------------------------------------------------------------------
    # POOL INITIALIZATION
    # ----------------------------------------------------------------------
    @classmethod
    def initialize_pool(cls, config_obj: Any) -> None:
        params = cls._validate_db_params(config_obj)

        # Already initialized with the same params → reuse
        if cls._pool and cls._pool_params == params:
            return

        with cls._init_lock:
            if cls._pool and cls._pool_params == params:
                return

            # Destroy old pool if params differ
            cls.destroy_pool()

            logger.info(
                f"Initializing DB connection pool "
                f"(host={params.host}, port={params.port}, size={params.pool_size})"
            )

            try:
                cls._pool = MySQLConnectionPool(
                    pool_name="mypool",
                    pool_size=params.pool_size,
                    host=params.host,
                    port=params.port,
                    user=params.user,
                    password=params.password,   # not logged
                    database=params.database,
                    charset=params.charset,
                    allow_local_infile=params.allow_local_infile,
                    use_pure=True,
                )
                cls._pool_params = params

            except MySQLError as e:
                logger.exception("Failed to initialize connection pool")
                raise DatabaseConnectionError(f"Pool initialization failed: {e}") from e

    # ----------------------------------------------------------------------
    # SAFE POOL TEARDOWN
    # ----------------------------------------------------------------------
    @classmethod
    def destroy_pool(cls) -> None:
        """
        Safe and MySQL-connector-compliant teardown.
        Does NOT touch internal attributes of MySQLConnectionPool.
        """
        if cls._pool:
            logger.info("Destroying DB connection pool...")

        cls._pool = None
        cls._pool_params = None

    # ----------------------------------------------------------------------
    # CURSOR CONTEXT MANAGER
    # ----------------------------------------------------------------------
    @staticmethod
    @contextmanager
    def cursor(conn: MySQLConnection, buffered: bool = True):
        cur = conn.cursor(buffered=buffered)
        try:
            yield cur
        finally:
            cur.close()

    # ----------------------------------------------------------------------
    # CONNECTION CONTEXT MANAGER
    # ----------------------------------------------------------------------
    @classmethod
    @contextmanager
    def get_connection(
        cls,
        autocommit: bool = False
    ) -> Generator[MySQLConnection, None, None]:

        if not cls._pool:
            raise DatabaseConnectionError("Connection pool not initialized.")

        conn = None
        try:
            conn = cls._pool.get_connection()
            conn.autocommit = autocommit

            yield conn

            if not autocommit:
                conn.commit()

        except MySQLError as e:
            if conn and not autocommit:
                conn.rollback()
            raise DatabaseConnectionError(f"DB connection failed: {e}") from e

        finally:
            if conn:
                conn.close()

    # ----------------------------------------------------------------------
    # TEST CONNECTION
    # ----------------------------------------------------------------------
    @classmethod
    def test_connection(cls, config_obj: Dict[str, Any]) -> None:
        """
        Tests DB connection.
        Raises DatabaseConnectionError if anything fails.
        """
        try:
            cls.initialize_pool(config_obj)

            with cls.get_connection(autocommit=True) as conn:
                with cls.cursor(conn) as cur:
                    cur.execute("SELECT 1")
                    result = cur.fetchone()

                    if not result or result[0] != 1:
                        raise DatabaseConnectionError("Unexpected test query result")

        except Exception as e:
            logger.exception("Database connection test failed")
            raise DatabaseConnectionError(f"Connection test failed: {e}") from e

import logging
from pathlib import Path
from typing import Dict, Any, List, Tuple
from mysql.connector import Error as MySQLError
from src.libs.database.connection import DatabaseConnection
from src.libs.utils.exceptions import DataLoadError, ValidationError

logger = logging.getLogger("pipeline.loader")


class DataLoader:
    """
    Handles bulk data loading into MySQL using LOAD DATA LOCAL INFILE.

    Security & Safety:
    - Validates and sanitizes SQL identifiers
    - Uses parameterized queries where possible
    - Requires allow_local_infile=True in DatabaseConnection config
    """

    # Allowed MySQL data types for COLUMN_DEFINITIONS
    DTYPE_WHITELIST = [
        "INT", "BIGINT", "DECIMAL", "NUMERIC", "FLOAT", "DOUBLE",
        "VARCHAR", "CHAR", "TEXT", "DATE", "DATETIME", "TIMESTAMP",
        "BOOLEAN", "TINYINT", "SMALLINT", "MEDIUMINT"
    ]

    @staticmethod
    def _sanitize_identifier(name: str) -> str:
        """Validate and quote SQL identifiers (alphanumeric + underscore)."""
        if not name or not all(c.isalnum() or c == "_" for c in name):
            raise ValidationError(f"Invalid SQL identifier: '{name}'")
        return f"`{name}`"

    @staticmethod
    def _sanitize_dtype(dtype: str) -> str:
        """Basic whitelist validation for column types (with optional size)."""
        import re

        dtype_upper = dtype.upper().strip()
        # Extract base type (before parentheses)
        match = re.match(r"^([A-Z]+)", dtype_upper)
        if not match:
            raise ValidationError(f"Invalid SQL type definition: '{dtype}'")
        base_type = match.group(1)
        if base_type not in DataLoader.DTYPE_WHITELIST:
            raise ValidationError(f"Unsupported SQL type: '{base_type}'")
        return dtype_upper

    @staticmethod
    def _validate_schema_config(schema_config: List[Any]) -> List[Tuple[str, str]]:
        """Validate COLUMN_DEFINITIONS format and sanitize."""
        # Assume schema_config has been validated by ConfigReader; we still
        # sanitize types and names here.
        validated = []
        for idx, item in enumerate(schema_config):
            # Assume structure (name, type) is valid; sanitize values
            name, dtype = item
            validated.append((name.strip(), DataLoader._sanitize_dtype(dtype)))
        return validated

    @staticmethod
    def _clear_cursor(cursor):
        """Safely clear any remaining result sets from MySQL cursor."""
        try:
            while cursor.nextset():
                pass
        except Exception:
            pass

    @staticmethod
    def _get_create_table_sql(tablename: str, config_obj: Dict[str, Any]) -> str:
        """Generate CREATE TABLE SQL with validated identifiers and types."""
        schema_config = config_obj.get("COLUMN_DEFINITIONS", [])
        validated_schema = DataLoader._validate_schema_config(schema_config)
        safe_table = DataLoader._sanitize_identifier(tablename)

        # Start with auto-increment primary key
        column_defs = ["`id` BIGINT AUTO_INCREMENT PRIMARY KEY"]
        for name, dtype in validated_schema:
            safe_name = DataLoader._sanitize_identifier(name)
            column_defs.append(f"{safe_name} {dtype}")

        columns_sql = ",\n    ".join(column_defs)
        return f"""
        CREATE TABLE IF NOT EXISTS {safe_table} (
            {columns_sql}
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """

    @staticmethod
    def _execute_admin_query(query: str, config_obj: Dict[str, Any]) -> None:
        """Execute DDL/DML queries with proper resource management."""
        try:
            DatabaseConnection.initialize_pool(config_obj)
            with DatabaseConnection.get_connection() as conn:
                with DatabaseConnection.cursor(conn, buffered=True) as cursor:
                    cursor.execute(query)
                    DataLoader._clear_cursor(cursor)
        except MySQLError as e:
            logger.error(f"Admin query failed: {e}")
            raise DataLoadError(f"Database operation failed: {e}") from e

    @staticmethod
    def create_table(
        tablename: str, config_obj: Dict[str, Any], drop_if_exists: bool = False
    ) -> None:
        """Create table based on COLUMN_DEFINITIONS. Drop by default is False."""
        safe_table = DataLoader._sanitize_identifier(tablename)

        if drop_if_exists:
            logger.info(f"Dropping table {tablename} if exists…")
            DataLoader._execute_admin_query(
                f"DROP TABLE IF EXISTS {safe_table}", config_obj
            )

        create_sql = DataLoader._get_create_table_sql(tablename, config_obj)
        logger.info(f"Creating table {tablename}…")
        DataLoader._execute_admin_query(create_sql, config_obj)

    @staticmethod
    def get_row_count(tablename: str, config_obj: Dict[str, Any]) -> int:
        """Get row count for a table; raises DataLoadError if query fails."""
        try:
            DatabaseConnection.initialize_pool(config_obj)
            safe_table = DataLoader._sanitize_identifier(tablename)
            with DatabaseConnection.get_connection() as conn:
                with DatabaseConnection.cursor(conn, buffered=True) as cursor:
                    cursor.execute(f"SELECT COUNT(*) FROM {safe_table}")
                    row = cursor.fetchone()
                    return row[0] if row else 0
        except MySQLError as e:
            logger.error(f"Failed to get row count for {tablename}: {e}")
            raise DataLoadError(f"Row count query failed: {e}") from e

    @staticmethod
    def optimize_table(tablename: str, config_obj: Dict[str, Any]) -> None:
        """Optimize table for query performance."""
        safe_table = DataLoader._sanitize_identifier(tablename)
        logger.info(f"Optimizing table {tablename}…")
        DataLoader._execute_admin_query(f"OPTIMIZE TABLE {safe_table}", config_obj)

    @staticmethod
    def load_csv_file(
        csv_file: Path,
        tablename: str,
        config_obj: Dict[str, Any],
        recreate_table: bool = True,
        verify_load: bool = True,
        delimiter: str = "\t",
        skip_rows: int = 1,
    ) -> int:
        """Load CSV into database with LOAD DATA LOCAL INFILE and reliable row count."""

        if not csv_file.exists():
            raise DataLoadError(f"CSV file not found: {csv_file}")

        if recreate_table:
            DataLoader.create_table(tablename, config_obj, drop_if_exists=True)

        csv_path = csv_file.absolute()
        file_size_mb = csv_path.stat().st_size / (1024 * 1024)
        logger.info(f"Loading {file_size_mb:.1f} MB from {csv_path.name}…")

        validated_schema = DataLoader._validate_schema_config(
            config_obj.get("COLUMN_DEFINITIONS", [])
        )
        field_names = [name for name, _ in validated_schema]

        safe_table = DataLoader._sanitize_identifier(tablename)
        safe_fields = ", ".join(DataLoader._sanitize_identifier(f) for f in field_names)

        load_query = f"""
        LOAD DATA LOCAL INFILE %s
        INTO TABLE {safe_table}
        CHARACTER SET utf8mb4
        FIELDS TERMINATED BY %s
        LINES TERMINATED BY '\\n'
        IGNORE %s ROWS
        ({safe_fields})
        """

        import time

        DatabaseConnection.initialize_pool(config_obj)

        # Get pre-load count if verification enabled
        pre_count = DataLoader.get_row_count(tablename, config_obj) if verify_load else 0

        start_time = time.time()
        try:
            with DatabaseConnection.get_connection() as conn:
                with DatabaseConnection.cursor(conn, buffered=True) as cursor:
                    cursor.execute(load_query, (str(csv_path), delimiter, skip_rows))
                    DataLoader._clear_cursor(cursor)
                    # Capture rowcount before cursor closes
                    cursor_rowcount = cursor.rowcount
        except MySQLError as e:
            logger.error(f"Data load failed: {e}")
            raise DataLoadError(f"Failed to load data: {e}") from e

        elapsed = time.time() - start_time

        # Determine actual rows loaded
        if verify_load:
            post_count = DataLoader.get_row_count(tablename, config_obj)
            rows_loaded = post_count - pre_count
        else:
            rows_loaded = cursor_rowcount

        # Log performance
        rows_per_sec = rows_loaded / elapsed if elapsed > 0 else 0
        logger.info(
            f"Loaded {rows_loaded:,} rows in {elapsed:.1f}s ({rows_per_sec:.0f} rows/sec)"
        )

        DataLoader.optimize_table(tablename, config_obj)
        return rows_loaded

    @staticmethod
    def load_pipeline_data(
        csv_file: Path, config_obj: Dict[str, Any], tablename: str = None
    ) -> int:
        """Convenience wrapper for pipeline data loading."""
        if tablename is None:
            tablename = config_obj.get("job_mapping", {}).get("table_name")

        return DataLoader.load_csv_file(
            csv_file=csv_file, tablename=tablename, config_obj=config_obj
        )

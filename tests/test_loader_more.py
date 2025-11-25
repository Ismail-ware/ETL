import os
import sqlite3
import tempfile
from pathlib import Path

import pandas as pd
import pytest

from src.libs.database.loader import DataLoader
from src.libs.utils.exceptions import ValidationError, DataLoadError


def test_get_create_table_sql():
    # Using DataLoader._get_create_table_sql should return a properly formed SQL string
    config = {"COLUMN_DEFINITIONS": [("a", "INT"), ("b", "VARCHAR(32)")]}
    sql = DataLoader._get_create_table_sql("test_table", config)
    assert "CREATE TABLE IF NOT EXISTS `test_table`" in sql
    assert "`a` INT" in sql
    assert "`b` VARCHAR(32)" in sql


def test_loader_invalid_dtype(tmp_path):
    df = pd.DataFrame({'a': [1]})
    csv_path = tmp_path / 'x.csv'
    df.to_csv(csv_path, index=False)

    schema = [("a", "UNSUPPORTED_TYPE")]
    with pytest.raises(ValidationError):
        DataLoader._validate_schema_config(schema)

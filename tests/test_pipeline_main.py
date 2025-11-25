import os
import sys
import json
from pathlib import Path
import tempfile

import pytest

from src.libs.utils.exceptions import ValidationError


def write_config(tmpdir, config_data, env_name='dev'):
    # Write config into project config path so main() picks it up
    project_root = Path(__file__).resolve().parents[1]
    cfg_dir = project_root / 'config' / 'env' / env_name
    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = cfg_dir / 'config.json'
    cfg_path.write_text(json.dumps(config_data))
    return cfg_path


def test_main_valid_config_dry_run(tmp_path, monkeypatch):
    # Construct minimal valid config
    cfg = {
        "job_mapping": {
            "zip_archive": {"file_name": "archive.zip", "checksum": "{zip_checksum}"},
            "file_extract": {"file_name": "data.csv", "checksum": "{csv_checksum}"},
            "source_url": "http://example.com/archive.zip",
            "table_name": "users"
        },
        "paths": {"data_dir": str(tmp_path / 'data'), "results_dir": str(tmp_path / 'results')},
        "database_params": {"host": "localhost", "port": 3306, "user": "u", "password": "p", "database": "pp"},
        "COLUMN_DEFINITIONS": [["id", "INT"], ["name", "VARCHAR(255)"]],
        "job_params": {"download_timeout": 30, "max_retries": 1, "chunk_size": 1024, "max_download_mb": 10}
    }

    # Use realistic placeholder checksums (64 hex chars)
    cfg['job_mapping']['zip_archive']['checksum'] = 'a' * 64
    cfg['job_mapping']['file_extract']['checksum'] = 'b' * 64
    cfg_path = write_config(tmp_path, cfg)

    monkeypatch.setenv('PIPELINE_ENV', 'dev')
    # Mock DB test to be a no-op (avoid contacting db in test)
    from src.libs.database.connection import DatabaseConnection
    monkeypatch.setattr(DatabaseConnection, 'test_connection', lambda config_obj: True)

    # Run main with --dry-run to prevent actual download/load
    sys_argv = sys.argv.copy()
    try:
        sys.argv = [sys.argv[0], '--dry-run']
        from pipelines.big_five_pipeline import main
        rc = main()
        assert rc == 0
    finally:
        sys.argv = sys_argv


def test_main_invalid_config_fails(tmp_path, monkeypatch):
    # Missing required keys: database_params
    cfg = {
        "job_mapping": {
            "zip_archive": {"file_name": "archive.zip", "checksum": ""},
            "file_extract": {"file_name": "data.csv", "checksum": ""},
            "source_url": "http://example.com/archive.zip",
            "table_name": "users"
        },
        "paths": {"data_dir": str(tmp_path / 'data'), "results_dir": str(tmp_path / 'results')},
        # database_params missing
        "COLUMN_DEFINITIONS": [["id", "INT"], ["name", "VARCHAR(255)"]],
        "job_params": {"download_timeout": 30, "max_retries": 1, "chunk_size": 1024, "max_download_mb": 10}
    }

    cfg['job_mapping']['zip_archive']['checksum'] = 'fff' * 21 + 'f'
    cfg_path = write_config(tmp_path, cfg)
    monkeypatch.setenv('PIPELINE_ENV', 'dev')

    # Run main to see it exit due to config validation
    sys_argv = sys.argv.copy()
    try:
        sys.argv = [sys.argv[0], '--dry-run']
        from pipelines import big_five_pipeline
        rc = big_five_pipeline.main()
        # Main returns 1 on failure
        assert rc == 1
    finally:
        sys.argv = sys_argv

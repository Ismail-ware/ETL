import json
import os
import re
import logging
from pathlib import Path
from typing import Any, Dict
from src.libs.utils.exceptions import ValidationError


class ConfigReader:
    """
    Reads JSON configuration with environment variable substitution.
    """
    
    def __init__(self, config_path: str):
        """
        Load and parse configuration file.
        
        Args:
            config_path: Path to JSON config file
        """
        self.config_path = Path(config_path)
        
        if not self.config_path.exists():
            raise FileNotFoundError(f"Config file not found: {config_path}")
        
        with open(self.config_path, 'r') as f:
            self._raw_config = json.load(f)
        
        # Substitute environment variables
        self._config = self._substitute_env_vars(self._raw_config)

    def validate(self) -> None:
        """
        Validate required configuration keys and their types.
        Raises ValidationError if validation fails.
        """
        required_keys = [
            'job_mapping.zip_archive.file_name',
            'job_mapping.zip_archive.checksum',
            'job_mapping.file_extract.file_name',
            'job_mapping.file_extract.checksum',
            'job_mapping.source_url',
            'job_mapping.table_name',
            'paths.data_dir',
            'paths.results_dir',
            'database_params.host',
            'database_params.port',
            'database_params.user',
            'database_params.password',
            'database_params.database',
            'COLUMN_DEFINITIONS',
        ]
        
        missing = []
        for key in required_keys:
            value = self.get(key)
            if value is None or (isinstance(value, str) and not value.strip()):
                missing.append(key)
        
        if missing:
            raise ValidationError(
                f"Configuration validation failed. Missing or empty keys:\n  - " +
                "\n  - ".join(missing)
            )
        
        self._validate_types()

        logger = logging.getLogger(__name__)
        logger.info("Configuration validation passed")
    
    def _validate_types(self) -> None:
        """Validate data types of critical config values."""
        
        # Validate URLs
        source_url = self.get('job_mapping.source_url')
        if not isinstance(source_url, str) or not source_url.startswith(('http://', 'https://')):
            raise ValidationError(f"Invalid source_url: must be HTTP(S) URL, got '{source_url}'")
        
        # Validate database port
        db_port = self.get('database_params.port')
        try:
            db_port = int(db_port)  # coerce string to int
        except (ValueError, TypeError):
            raise ValidationError(f"Database port must be an integer, got {db_port}")

        if not (1 <= db_port <= 65535):
            raise ValidationError(f"Invalid database port: must be 1-65535, got {db_port}")
        
        # Validate COLUMN_DEFINITIONS structure
        columns = self.get('COLUMN_DEFINITIONS', [])
        if not isinstance(columns, list) or len(columns) == 0:
            raise ValidationError("COLUMN_DEFINITIONS must be a non-empty list")
        
        for idx, col in enumerate(columns):
            if not isinstance(col, (list, tuple)) or len(col) != 2:
                raise ValidationError(
                    f"COLUMN_DEFINITIONS[{idx}] invalid: expected [name, type], got {col}"
                )
        
        params_to_check = {
                'job_params.download_timeout': (int, 1, 3600),
                'job_params.max_retries': (int, 1, 10),
                'job_params.chunk_size': (int, 1024, 1048576),
                'job_params.max_download_mb': (int, 1, 10000),
            }
        
        for key, (expected_type, min_val, max_val) in params_to_check.items():
            value = self.get(key)
            if value is not None:
                if not isinstance(value, expected_type):
                    raise ValidationError(f"{key} must be {expected_type.__name__}, got {type(value).__name__}")
                if not (min_val <= value <= max_val):
                    raise ValidationError(f"{key} must be between {min_val} and {max_val}, got {value}")
                    

    def _substitute_env_vars(self, obj: Any) -> Any:
        """Recursively substitute ${VAR} with env values."""
        if isinstance(obj, dict):
            return {k: self._substitute_env_vars(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [self._substitute_env_vars(item) for item in obj]
        elif isinstance(obj, str):
            return self._resolve_env_string(obj)
        else:
            return obj
    
    def _resolve_env_string(self, value: str) -> str:
        """Resolve ${VAR} or ${VAR:default} in string."""
        pattern = r'\$\{([^}:]+)(?::([^}]*))?\}'
        
        def replacer(match):
            var_name = match.group(1)
            default_value = match.group(2)
            
            env_value = os.getenv(var_name)
            
            if env_value is not None:
                return env_value
            elif default_value is not None:
                return default_value
            else:
                raise ValidationError(
                    f"Required environment variable not set: {var_name}"
                )
        
        return re.sub(pattern, replacer, value)
    
    def get(self, key: str, default: Any = None) -> Any:
        """
        Get config value using dot notation.
        """
        keys = key.split('.')
        value = self._config
        
        for k in keys:
            if isinstance(value, dict) and k in value:
                value = value[k]
            else:
                return default
        
        return value
import logging
import sys
import os
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any

from src.libs.utils.config_reader import ConfigReader
from src.libs.utils.logger import setup_logging
from src.libs.utils.exceptions import PipelineError
from src.libs.utils.make_classes import make_classes
from src.libs.database.connection import DatabaseConnection
from src.libs.database.loader import DataLoader
from src.libs.ingestion.downloader import FileDownloader
from src.libs.ingestion.extractor import ArchiveExtractor
from src.libs.analytics.reporter import AnalyticsReporter


class BigFivePipeline:
    """
    Main ETL pipeline for Big Five personality data.
    
    Features:
    - Early configuration validation
    - Comprehensive error handling with stack traces
    - Atomic operations with cleanup
    - Optional dry-run mode
    """
    
    def __init__(self, config_obj: ConfigReader, dry_run: bool = False):
        """
        Initialize pipeline with configuration and setup logging.
        
        Args:
            config_obj: Validated configuration object (validation done in ConfigReader)
            dry_run: If True, only run pre-flight checks without modifying data
        
        Raises:
            PipelineError: If initialization fails
        """
        self.config = config_obj
        self.dry_run = dry_run
        self.logger = setup_logging(config_obj)
        
        if self.dry_run:
            self.logger.info("DRY-RUN MODE enabled - no changes will be made")
        
        #Load configuration values (already validated by ConfigReader)
        self.zip_file_props = self.config.get('job_mapping.zip_archive', {})
        self.data_file_props = self.config.get('job_mapping.file_extract', {})
        self.zip_filename = self.zip_file_props.get('file_name')
        self.target_filename = self.data_file_props.get('file_name')
        self.source_url = self.config.get('job_mapping.source_url')
        self.table_name = self.config.get('job_mapping.table_name')
        
        # Setup paths and ensure they exist
        self.data_dir = Path(self.config.get('paths.data_dir', 'data/raw'))
        self.results_dir = Path(self.config.get('paths.results_dir', 'results'))
        
        if not self.dry_run:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            self.results_dir.mkdir(parents=True, exist_ok=True)
        
        # Load job parameters with defaults
        self.download_timeout = self.config.get('job_params.download_timeout', 300)
        self.max_retries = self.config.get('job_params.max_retries', 3)
        self.chunk_size = self.config.get('job_params.chunk_size', 65536)
        self.max_download_mb = self.config.get('job_params.max_download_mb', 5000)
        
        # Initialize downloader
        self.downloader = FileDownloader(
            timeout=self.download_timeout,
            max_retries=self.max_retries,
            chunk_size=self.chunk_size,
            max_download_mb=self.max_download_mb
        )
        
        self.logger.info("Pipeline initialization complete")
    
    def run(self) -> Dict[str, Any]:
        """
        Execute complete pipeline.
        
        Returns:
            Dictionary containing pipeline results and statistics
            
        Raises:
            PipelineError: If pipeline execution fails
        """
        self.logger.info("BIG FIVE PERSONALITY DATA PIPELINE - START", extra={"phase": "start"})
        
        start_time = datetime.now()
        
        try:
            # Pre-flight checks (runtime validation only)
            self.logger.info("[Pre-flight] Testing runtime resources...")
            self._run_preflight_checks()
            
            if self.dry_run:
                self.logger.info("Dry-run completed - all checks passed")
                return {'status': 'dry-run-success'}
            
            # Stage 1: Download
            self.logger.info("[Stage 1/5] Downloading data archive...")
            zip_file = self._download_data()
            
            # Stage 2: Extract
            self.logger.info("[Stage 2/5] Extracting data file...")
            csv_file = self._extract_data(zip_file)
            
            # Stage 3: Load
            self.logger.info("[Stage 3/5] Loading data into database...")
            row_count = self._load_data(csv_file)
            
            # Stage 4: Analytics
            self.logger.info("[Stage 4/5] Generating analytics reports...")
            results = self._generate_reports()
            
            # Stage 5: Validation
            self.logger.info("[Stage 5/5] Validating results...")
            self._validate_results(results)
            
            # Success summary
            elapsed = (datetime.now() - start_time).total_seconds()
            self.logger.info(
                "PIPELINE COMPLETED SUCCESSFULLY",
                extra={
                    "phase": "complete",
                    "duration_seconds": elapsed,
                    "row_count": row_count,
                    "reports_count": len(results),
                },
            )
            self.logger.info(f"Duration: {elapsed:.1f}s | Records processed: {row_count:,} | Reports generated: {len(results)}")
            
            return {
                'status': 'success',
                'duration_seconds': elapsed,
                'row_count': row_count,
                'reports': results
            }
            
        except PipelineError as e:
            elapsed = (datetime.now() - start_time).total_seconds()
            self.logger.error(
                "PIPELINE FAILED",
                extra={"phase": "failed", "duration_seconds": elapsed},
            )
            self.logger.exception("Pipeline error details:")
            raise
            
        except Exception as e:
            elapsed = (datetime.now() - start_time).total_seconds()
            self.logger.error(
                "PIPELINE FAILED (unexpected)",
                extra={"phase": "failed_unexpected", "duration_seconds": elapsed},
            )
            self.logger.exception("Unexpected error details:")
            raise PipelineError(f"Unexpected error: {e}") from e
    
    def _run_preflight_checks(self) -> None:
        """
        Run runtime validation checks.
        
        Note: Configuration structure validation happens in ConfigReader.
        This only validates runtime resources (database, filesystem, etc.)
        """
        # Test database connection
        self.logger.info("Testing database connection...")
        DatabaseConnection.test_connection(self.config)
        
        # Verify directories are accessible
        if not self.dry_run:
            self.logger.info("Verifying directory access...")
            if not self.data_dir.exists():
                raise PipelineError(f"Data directory does not exist: {self.data_dir}")
            if not self.results_dir.exists():
                raise PipelineError(f"Results directory does not exist: {self.results_dir}")
            
            # Test write permissions
            test_file = self.data_dir / '.test_write'
            try:
                test_file.touch()
                test_file.unlink()
            except Exception as e:
                raise PipelineError(f"No write access to data directory: {e}") from e
        
        self.logger.info("All pre-flight checks passed")
    
    def _download_data(self) -> Path:
        """
        Download data archive.
        
        Returns:
            Path to downloaded ZIP file
        """
        zip_file = self.data_dir / self.zip_filename
        expected_checksum = self.zip_file_props.get('checksum')
        
        self.downloader.download(
            url=self.source_url,
            destination=zip_file,
            expected_checksum=expected_checksum,
            skip_if_valid=True
        )
        
        return zip_file
    
    def _extract_data(self, zip_file: Path) -> Path:
        """
        Extract CSV from archive.
        
        Args:
            zip_file: Path to ZIP archive
            
        Returns:
            Path to extracted CSV file
        """
        # Derive internal path structure
        directory_prefix = zip_file.stem
        full_internal_target = f"{directory_prefix}/{self.target_filename}"
        
        # Destination for extracted file
        csv_file = self.data_dir / self.target_filename
        expected_checksum = self.data_file_props.get('checksum')
        
        ArchiveExtractor.extract_from_zip(
            zip_path=zip_file,
            target_file=full_internal_target,
            destination=csv_file,
            expected_checksum=expected_checksum,
            skip_if_valid=True
        )
        
        return csv_file
    
    def _load_data(self, csv_file: Path) -> int:
        """
        Load data into database.
        
        Args:
            csv_file: Path to CSV file
            
        Returns:
            Number of rows loaded
        """
        row_count = DataLoader.load_pipeline_data(
            csv_file=csv_file,
            config_obj=self.config,
            tablename=self.table_name
        )
        
        return row_count
    
    def _generate_reports(self) -> Dict[str, Any]:
        """
        Generate all analytical reports.
        
        Returns:
            Dictionary containing report results
        """
        reporter = AnalyticsReporter(self.table_name, config_obj=self.config)
        results = reporter.generate_all_reports(verify_results=True)
        
        return results
    
    def _validate_results(self, results: Dict[str, Any]) -> None:
        """
        Validate pipeline results meet minimum thresholds.
        
        Args:
            results: Dictionary of pipeline results
            
        Raises:
            PipelineError: If validation fails
        """
        # Validate row count
        min_expected_rows = 100000
        actual_rows = results.get('count', 0)
        if actual_rows < min_expected_rows:
            raise PipelineError(
                f"Row count validation failed: {actual_rows:,} rows "
                f"(expected >= {min_expected_rows:,})"
            )
        
        # Validate country diversity
        min_expected_countries = 50
        country_times = results.get('country_times', [])
        actual_countries = len(country_times)
        if actual_countries < min_expected_countries:
            raise PipelineError(
                f"Country diversity validation failed: {actual_countries} countries "
                f"(expected >= {min_expected_countries})"
            )
        
        self.logger.info("All validation checks passed")


def main() -> int:
    """
    Entry point for pipeline execution.
    
    Returns:
        0 on success, non-zero on failure
    """
    # Setup basic logger for pre-initialization errors
    basic_logger = logging.getLogger(__name__)
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s'
    )
    
    #Parse command line arguments
    dry_run = '--dry-run' in sys.argv
    
    #Load configuration
    initialized_config = None
    try:
        # Determine config file path
        env_name = os.environ.get('PIPELINE_ENV', 'prod')
        config_path = Path(f'config/env/{env_name}/config.json')
        
        # Validate config file exists
        if not config_path.exists():
            basic_logger.critical(f"Config file not found: {config_path}")
            print(f"FATAL: Config file not found at {config_path}", file=sys.stderr)
            return 1
        
        # Initialize ConfigReader
        basic_logger.info(f"Loading configuration from {config_path}")
        initialized_config = ConfigReader(config_path)
        # Validate configuration immediately to fail fast for missing/invalid keys
        initialized_config.validate()
        
    except Exception as e:
        basic_logger.exception("Failed to load configuration")
        print(f"FATAL: Configuration error: {e}", file=sys.stderr)
        return 1
    
    #Initialize and run pipeline
    pipeline = None
    try:
        pipeline = BigFivePipeline(
            config_obj=initialized_config,
            dry_run=dry_run
        )
        results = pipeline.run()
        make_classes()
        
        # Success
        return 0
        
        
    except PipelineError as e:
        if pipeline and hasattr(pipeline, 'logger'):
            pipeline.logger.error(f"Pipeline failed: {e}")
        else:
            basic_logger.error(f"Pipeline failed: {e}")
            print(f"FATAL: Pipeline error: {e}", file=sys.stderr)
        return 1
        
    except Exception as e:
        if pipeline and hasattr(pipeline, 'logger'):
            pipeline.logger.exception("Unexpected pipeline failure")
        else:
            basic_logger.exception("Unexpected pipeline failure")
            print(f"FATAL: Unexpected error: {e}", file=sys.stderr)
        return 1


if __name__ == '__main__':
    exit_code = main()
    sys.exit(exit_code)
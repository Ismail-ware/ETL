import logging
import csv
from pathlib import Path
from typing import Dict, Any
import pandas as pd
from mysql.connector import Error as MySQLError
from src.libs.database.connection import DatabaseConnection
from src.libs.analytics.queries import AnalyticsQueries 
from src.libs.utils.exceptions import QueryError


logger = logging.getLogger('pipeline.reporter')

class AnalyticsReporter:
    """
    Generates analytical reports from database by executing SQL queries
    and writing the results to files.
    """
    
    def __init__(self, tablename: str, config_obj: Any):
        """
        Initialize reporter with table name and configuration.
        
        Args:
            tablename: Table to query
            config_obj: The global configuration object (ConfigReader)
        """
        self.tablename = tablename
        self.config = config_obj # STORE THE CONFIG OBJECT HERE
        self.queries = AnalyticsQueries()
        # NOTE: If DatabaseConnection pool needs initialization, it must be done 
        # using self.config before the first connection is made.
    
    def _execute_query(self, query: str) -> pd.DataFrame:
        """
        Execute query and return results as DataFrame using pandas.
        """
        try:
            # Ensure DB pool is initialized if the connection module relies on it
            DatabaseConnection.initialize_pool(self.config)
            
            # The 'with DatabaseConnection()' context manager must provide a 
            # connection object compatible with pd.read_sql
            with DatabaseConnection.get_connection() as conn: 
                df = pd.read_sql(query, conn)
            return df
            
        except (MySQLError, pd.errors.DatabaseError) as e:
            logger.error(f"Query execution failed: {e}")
            raise QueryError(f"Failed to execute query: {e}")
    
    def _compare_results(
        self,
        output_file: Path,
        expected_suffix: str = "-correct"
    ) -> bool:
        """
        Compare output with expected results (for verification stage).
        """
        expected_file = output_file.parent / f"{output_file.name}{expected_suffix}"
        
        if not expected_file.exists():
            logger.warning(f"No expected results file found: {expected_file}")
            return True
        
        try:
            with open(output_file, 'r') as f1, open(expected_file, 'r') as f2:
                generated = f1.read().strip()
                expected = f2.read().strip()
            
            match = generated == expected
            
            if match:
                logger.info(f"Results match expected: {output_file.name}")
            else:
                logger.error(f"Results MISMATCH: {output_file.name}")
                
                # Show first difference
                for i, (line1, line2) in enumerate(zip(generated.split('\n'), expected.split('\n')), 1):
                    if line1 != line2:
                        logger.debug(f"First difference at line {i}:")
                        logger.debug(f"  Generated: {line1}")
                        logger.debug(f"  Expected:  {line2}")
                        break
            
            return match
            
        except Exception as e:
            logger.error(f"Error during result comparison: {e}")
            return False
    
    def total_record_count(
        self,
        output_path: Path,
        verify_results: bool = True
    ) -> int:
        """
        Generate total record count report.
        """
        logger.info("Generating total count report...")
        
        query = self.queries.total_count(self.tablename)
        df = self._execute_query(query)
        
        # Write to CSV
        output_path.parent.mkdir(parents=True, exist_ok=True) # Ensure directory exists
        df.to_csv(output_path, index=False, header=False, quoting=csv.QUOTE_ALL)
        
        count = df['count'].iloc[0]
        logger.info(f"Total records: {count:,}")
        logger.info(f"Results written: {output_path.name}")
        
        if verify_results:
            self._compare_results(output_path)
        
        return count
    
    def times_by_country(
        self,
        output_path: Path,
        verify_results: bool = True
    ) -> pd.DataFrame:
        """
        Generate average test time by country report.
        """
        logger.info("Generating country times report...")
        
        query = self.queries.average_time_by_country(self.tablename)
        df = self._execute_query(query)
        df['average_number_seconds'] = df['average_number_seconds'].apply(
        lambda x: f"{x:.9f}"
    )
        
        # Write to CSV
        output_path.parent.mkdir(parents=True, exist_ok=True) # Ensure directory exists
        df.to_csv(output_path, index=False, header=False, quoting=csv.QUOTE_ALL, lineterminator='\n')
        
        logger.info(f"Calculated times for {len(df)} countries")
        logger.info(f"Results written: {output_path.name}")
        
        if verify_results:
            self._compare_results(output_path)
        
        return df
    
    def uniques_by_country(
        self,
        output_path: Path,
        verify_results: bool = True
    ) -> pd.DataFrame:
        """
        Generate unique visitors by country report.
        """
        min_visitors = self.config.get('job_params.min_unique_visitors', 10000)
        logger.info(f"Generating unique visitors report (min={min_visitors:,})...")
        
        # NOTE: min_visitors must be retrieved from config if it is dynamic
        # For simplicity, we use the default of 10000 here unless specified otherwise
        
        query = self.queries.unique_visitors_by_country(self.tablename, min_visitors)
        df = self._execute_query(query)
        
        # Write to CSV
        output_path.parent.mkdir(parents=True, exist_ok=True) # Ensure directory exists
        df.to_csv(output_path, index=False, header=False, quoting=csv.QUOTE_ALL, lineterminator='\n')
        
        logger.info(f"Found {len(df)} countries with {min_visitors:,}+ unique visitors")
        logger.info(f"Results written: {output_path.name}")
        
        if verify_results:
            self._compare_results(output_path)
        
        return df
    
    def generate_all_reports(
        self,
        verify_results: bool = True
    ) -> Dict[str, Any]:
        """
        Generate all standard reports using configuration for output file paths.
        """
        results = {}
        
        # 1. FIX: Retrieve the base directory and file names directly

        # Get the results directory, defaulting to 'results'
        results_dir_path = Path(self.config.get('paths.results_dir', 'results'))
        
        # Retrieve filenames, providing a default string if the config is missing
        count_filename = self.config.get('output_files.counts', 'total_count.csv')
        times_filename = self.config.get('output_files.country_times', 'country_times.csv')
        uniques_filename = self.config.get('output_files.country_uniques', 'country_uniques.csv')
                
        # 2. Pass the constructed Path objects
        
        results['count'] = self.total_record_count(
            results_dir_path / count_filename, # This join is now (Path / str)
            verify_results
        )
        
        results['country_times'] = self.times_by_country(
            results_dir_path / times_filename,
            verify_results
        )
        
        results['country_uniques'] = self.uniques_by_country(
            results_dir_path / uniques_filename,
            verify_results=verify_results
        )
        
        return results
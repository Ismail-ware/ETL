from typing import Dict


class AnalyticsQueries:
    """Centralized SQL query definitions."""
    
    @staticmethod
    def total_count(tablename: str) -> str:
        """Get total row count."""
        return f"SELECT COUNT(*) as count FROM {tablename}"
    
    @staticmethod
    def average_time_by_country(tablename: str) -> str:
        """
        Calculate average test completion time per country.
        
        Returns records with:
        - country_code: ISO 2-letter country code
        - average_number_seconds: Average test duration
        
        Sorted alphabetically by country code.
        """
        return f"""
        SELECT 
            country AS country_code,
            AVG(testelapse) AS average_number_seconds
        FROM {tablename}
        WHERE country IS NOT NULL
          AND country != ''
          AND testelapse IS NOT NULL
        GROUP BY country
        ORDER BY country ASC
        """
    
    @staticmethod
    def unique_visitors_by_country(tablename: str, min_visitors: int = 10000) -> str:
        """
        Count unique visitors per country (IPC=1).
        
        Args:
            tablename: Table name
            min_visitors: Minimum unique visitors threshold
            
        Returns records with:
        - country_code: ISO 2-letter country code
        - unique_visitors: Count of unique visitors
        
        Filtered to countries with >= min_visitors.
        Sorted by visitor count (descending), then country code.
        """
        return f"""
        SELECT 
            country AS country_code,
            COUNT(*) AS unique_visitors
        FROM {tablename}
        WHERE IPC = 1
          AND country IS NOT NULL
          AND country != ''
        GROUP BY country
        HAVING COUNT(*) >= {min_visitors}
        ORDER BY unique_visitors DESC, country ASC
        """
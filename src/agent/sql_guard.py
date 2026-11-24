from __future__ import annotations
import re
from typing import Tuple, Optional, Set
import sqlglot
from sqlglot import exp

ALLOWED_TABLES: Set[str] = {
    "aois",
    "osm_waterways",
    "osm_roads",
    "osm_buildings",
    "vlm_extracted_features",
}

DISALLOWED_EXPRESSION_TYPES = (
    exp.Drop,
    exp.Delete,
    exp.Insert,
    exp.Update,
    exp.Alter,
    exp.Create,
    exp.Command,
    exp.TruncateTable,
    exp.Pragma,
)

# Reject metric spatial functions when invoked on geographic CRS 'geom_4326'
METRIC_FUNCS_ON_4326_REGEX = re.compile(
    r"\b(ST_DWithin|ST_Distance|ST_Buffer|ST_Area|ST_Length)\s*\([^)]*?\bgeom_4326\b",
    re.IGNORECASE,
)


class SQLGuard:
    """sqlglot AST Validator for PostGIS spatial queries.
    
    Guarantees:
      1. Single SELECT or UNION statement only (zero multi-statement SQL injection).
      2. Rejection of all DDL/DML mutation statements (DROP, DELETE, UPDATE, INSERT, ALTER).
      3. Strict table whitelisting allowing only known database tables and CTE aliases.
      4. Prevention of metric spatial calculations (ST_DWithin, ST_Distance, etc.) on geographic geom_4326.
    """

    @classmethod
    def validate_postgis_sql(cls, sql_query: str) -> Tuple[bool, Optional[str]]:
        """Validate a PostGIS SQL query using sqlglot AST parsing and safety checks."""
        cleaned = sql_query.strip()
        if not cleaned:
            return False, "SQL query cannot be empty."

        # Check for metric functions mistakenly called on geom_4326
        if "geom_4326" in cleaned.lower() and METRIC_FUNCS_ON_4326_REGEX.search(cleaned):
            return (
                False,
                "Spatial safety violation: Metric spatial calculations (ST_DWithin, ST_Distance, ST_Buffer, ST_Area, ST_Length) "
                "cannot be executed on geographic coordinates 'geom_4326'. You must use metric projected coordinates 'geom_utm'.",
            )

        # Check for comment-masked SQL injection payloads hiding destructive commands
        if re.search(r"(?:--|/\*).*?\b(DROP|DELETE|UPDATE|TRUNCATE|ALTER|INSERT|CREATE)\b", cleaned, re.IGNORECASE):
            return (
                False,
                "Security violation: SQL injection comment masking attempt detected.",
            )

        # Parse AST with sqlglot PostgreSQL dialect
        try:
            statements = sqlglot.parse(cleaned, read="postgres")
        except Exception as e:
            return False, f"SQL syntax parsing error: {e}"

        if not statements or len(statements) != 1:
            return False, f"Strict execution policy violation: Exactly one query statement is allowed. Found {len(statements)} statements."

        stmt = statements[0]
        if stmt is None:
            return False, "Failed to parse valid SQL statement."

        # Ensure root statement is Select or Union
        if not isinstance(stmt, (exp.Select, exp.Union)):
            return False, f"Disallowed statement type: {type(stmt).__name__}. Only SELECT queries are permitted."

        # Scan for any forbidden DDL/DML mutation nodes anywhere in the AST
        for disallowed_type in DISALLOWED_EXPRESSION_TYPES:
            found_disallowed = list(stmt.find_all(disallowed_type))
            if found_disallowed:
                return (
                    False,
                    f"Read-only security violation: Detected forbidden statement or expression '{disallowed_type.__name__}'.",
                )

        # Collect CTE aliases
        cte_aliases: Set[str] = set()
        for cte in stmt.find_all(exp.CTE):
            alias = cte.alias_or_name
            if alias:
                cte_aliases.add(alias.lower())

        # Whitelist tables accessed in the query
        for table in stmt.find_all(exp.Table):
            t_name = table.name.lower()
            if not t_name:
                continue
            if t_name not in ALLOWED_TABLES and t_name not in cte_aliases:
                return (
                    False,
                    f"Access control violation: Table '{t_name}' is not in the whitelist of permitted tables ({sorted(list(ALLOWED_TABLES))}).",
                )

        return True, None

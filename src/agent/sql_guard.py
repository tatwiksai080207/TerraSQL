from __future__ import annotations
import re
from typing import List, Optional, Set, Tuple
import sqlglot
from sqlglot import exp

ALLOWED_TABLES: Set[str] = {
    "aois",
    "osm_waterways",
    "osm_roads",
    "osm_buildings",
    "vlm_extracted_features",
    "imagery_assets",
    "gis_layers",
    "spatial_analysis_features",
}

DISALLOWED_FUNCTIONS: Set[str] = {
    "pg_sleep",
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "pg_stat_file",
    "pg_terminate_backend",
    "pg_cancel_backend",
    "pg_reload_conf",
    "set_config",
    "dblink",
    "dblink_exec",
    "dblink_connect",
    "lo_import",
    "lo_export",
    "lo_get",
    "lo_put",
    "copy_to",
    "query_to_xml",
    "inet_server_addr",
    "inet_client_addr",
    "current_setting",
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
      3. Strict table whitelisting allowing only approved spatial tables and CTE aliases.
      4. Blacklist blocking dangerous Postgres system, file-read, sleep, and network functions.
      5. Prevention of metric spatial calculations (ST_DWithin, ST_Distance, etc.) on geographic geom_4326.
      6. Optional AOI scope verification preventing cross-tenant leakage outside permitted AOIs.
    """

    @classmethod
    def validate_postgis_sql(
        cls,
        sql_query: str,
        allowed_aoi_ids: Optional[Set[str]] = None,
        required_aoi_id: Optional[str] = None,
    ) -> Tuple[bool, Optional[str]]:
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
        if re.search(r"(?:--|/\*).*?\b(DROP|DELETE|UPDATE|TRUNCATE|ALTER|INSERT|CREATE|GRANT|REVOKE)\b", cleaned, re.IGNORECASE):
            return (
                False,
                "Security violation: SQL injection comment masking attempt detected.",
            )

        # Reject SELECT ... INTO table creation attempts
        if re.search(r"\bSELECT\b[\s\S]+?\bINTO\s+(?:TEMP(?:ORARY)?\s+)?[a-zA-Z_]", cleaned, re.IGNORECASE):
            return False, "Read-only security violation: SELECT INTO statements are disallowed."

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

        # Scan function invocations against dangerous Postgres functions blacklist
        for fn in stmt.find_all(exp.Func):
            fname = (fn.sql_name() if hasattr(fn, "sql_name") else fn.name or "").lower()
            if fname in DISALLOWED_FUNCTIONS:
                return False, f"Security violation: Function '{fname}' is prohibited in analytical queries."
        for anon in stmt.find_all(exp.Anonymous):
            aname = (anon.name or "").lower()
            if aname in DISALLOWED_FUNCTIONS:
                return False, f"Security violation: Function '{aname}' is prohibited in analytical queries."

        # Reject locking clauses (FOR UPDATE / FOR SHARE)
        if list(stmt.find_all(exp.Lock)):
            return False, "Read-only security violation: Row-locking clauses are disallowed."

        # Collect CTE aliases
        cte_aliases: Set[str] = set()
        for cte in stmt.find_all(exp.CTE):
            alias = cte.alias_or_name
            if alias:
                cte_aliases.add(alias.lower())

        # Whitelist tables accessed in the query & disallow non-public system schemas (pg_catalog, information_schema)
        referenced_spatial_tables: Set[str] = set()
        for table in stmt.find_all(exp.Table):
            schema_name = (table.db or "").lower()
            if schema_name and schema_name not in ("public",):
                return False, f"Access control violation: Schema '{schema_name}' is not accessible."
            t_name = table.name.lower()
            if not t_name:
                continue
            if t_name not in ALLOWED_TABLES and t_name not in cte_aliases:
                return (
                    False,
                    f"Access control violation: Table '{t_name}' is not in the whitelist of permitted tables ({sorted(list(ALLOWED_TABLES))}).",
                )
            if t_name in ALLOWED_TABLES:
                referenced_spatial_tables.add(t_name)

        # Enforce AOI scoping when required
        if allowed_aoi_ids is not None or required_aoi_id is not None:
            cte_names = set()
            for cte in stmt.find_all(exp.CTE):
                if cte.alias_or_name:
                    cte_names.add(cte.alias_or_name.lower())
            ok_scope, scope_err = cls._validate_aoi_scope(
                stmt=stmt,
                required_aoi_id=required_aoi_id,
                allowed_aoi_ids=allowed_aoi_ids,
                cte_aliases=cte_names,
            )
            if not ok_scope:
                return False, scope_err

        return True, None

    @classmethod
    def _expr_enforces_aoi(cls, expr: Optional[exp.Expression], permitted: Optional[Set[str]]) -> bool:
        """Return True iff boolean AST subtree guarantees aoi_id stays strictly inside permitted set."""
        if expr is None:
            return False
        while isinstance(expr, exp.Paren):
            expr = expr.this
        if isinstance(expr, exp.And):
            return cls._expr_enforces_aoi(expr.left, permitted) or cls._expr_enforces_aoi(expr.right, permitted)
        if isinstance(expr, exp.Or):
            return cls._expr_enforces_aoi(expr.left, permitted) and cls._expr_enforces_aoi(expr.right, permitted)
        if isinstance(expr, exp.EQ):
            left, right = expr.left, expr.right
            lit_val = None
            if isinstance(left, exp.Column) and left.name.lower() == "aoi_id" and isinstance(right, exp.Literal):
                lit_val = str(right.name)
            elif isinstance(right, exp.Column) and right.name.lower() == "aoi_id" and isinstance(left, exp.Literal):
                lit_val = str(left.name)
            if lit_val is None:
                return False
            return permitted is None or lit_val in permitted
        if isinstance(expr, exp.In):
            this_expr = expr.this
            if isinstance(this_expr, exp.Column) and this_expr.name.lower() == "aoi_id":
                vals = [str(e.name) for e in (expr.expressions or []) if isinstance(e, exp.Literal)]
                return bool(vals) and (permitted is None or all(v in permitted for v in vals))
        return False

    @classmethod
    def _direct_physical_tables(cls, sel: exp.Select, cte_aliases: Set[str]) -> Set[str]:
        tables: Set[str] = set()
        from_clause = sel.args.get("from_")
        sources: List[Optional[exp.Expression]] = [from_clause.this if from_clause else None]
        for j in sel.args.get("joins") or []:
            sources.append(j.this)
        for src in sources:
            if isinstance(src, exp.Table):
                t_name = (src.name or "").lower()
                if t_name in ALLOWED_TABLES and t_name not in cte_aliases:
                    tables.add(t_name)
        return tables

    @classmethod
    def _validate_aoi_scope(
        cls,
        stmt: exp.Expression,
        required_aoi_id: Optional[str],
        allowed_aoi_ids: Optional[Set[str]],
        cte_aliases: Optional[Set[str]] = None,
    ) -> Tuple[bool, Optional[str]]:
        """Verify EVERY SELECT/UNION branch filters aoi_id conjunctively within permitted AOIs."""
        permitted: Optional[Set[str]] = None
        if allowed_aoi_ids is not None and required_aoi_id is not None:
            if required_aoi_id not in allowed_aoi_ids:
                return False, f"Authorization violation: Access denied for AOI '{required_aoi_id}'."
            permitted = {required_aoi_id}
        elif required_aoi_id is not None:
            permitted = {required_aoi_id}
        elif allowed_aoi_ids is not None:
            permitted = set(allowed_aoi_ids)

        found_aoi_literals: Set[str] = set()
        for eq_node in stmt.find_all(exp.EQ):
            left, right = eq_node.left, eq_node.right
            col_name = None
            lit_val = None
            if isinstance(left, exp.Column) and left.name.lower() == "aoi_id" and isinstance(right, exp.Literal):
                col_name = "aoi_id"
                lit_val = right.name
            elif isinstance(right, exp.Column) and right.name.lower() == "aoi_id" and isinstance(left, exp.Literal):
                col_name = "aoi_id"
                lit_val = left.name
            if col_name and lit_val is not None:
                found_aoi_literals.add(str(lit_val))
                if permitted is not None and lit_val not in permitted:
                    return False, f"Authorization violation: Query references unauthorized AOI '{lit_val}'."

        for in_node in stmt.find_all(exp.In):
            this_expr = in_node.this
            if isinstance(this_expr, exp.Column) and this_expr.name.lower() == "aoi_id":
                for expr in in_node.expressions or []:
                    if isinstance(expr, exp.Literal):
                        found_aoi_literals.add(str(expr.name))
                        if permitted is not None and expr.name not in permitted:
                            return False, f"Authorization violation: Query IN clause references unauthorized AOI '{expr.name}'."

        if required_aoi_id is not None and required_aoi_id not in found_aoi_literals:
            return False, f"Scope violation: Query must explicitly filter by aoi_id = '{required_aoi_id}'."

        # Verify every individual SELECT subquery and UNION branch enforces conjunctive AOI filtering
        cte_set = cte_aliases or set()
        for sel in stmt.find_all(exp.Select):
            direct_tables = cls._direct_physical_tables(sel, cte_set)
            if not direct_tables:
                continue
            where_clause = sel.args.get("where")
            if where_clause is None or not cls._expr_enforces_aoi(where_clause.this, permitted):
                return (
                    False,
                    f"Scope violation: Query branch accessing {sorted(direct_tables)} lacks a conjunctive WHERE aoi_id scope predicate.",
                )

        return True, None

    @classmethod
    def apply_row_limit(cls, sql_query: str, max_rows: int = 1000) -> str:
        """Append a bounded LIMIT clause on outer SELECT queries lacking one."""
        cleaned = sql_query.strip().rstrip(";")
        try:
            statements = sqlglot.parse(cleaned, read="postgres")
            if len(statements) == 1 and isinstance(statements[0], exp.Select):
                stmt = statements[0]
                if stmt.args.get("limit") is None:
                    return f"{cleaned} LIMIT {int(max_rows)}"
        except Exception:
            pass
        return cleaned

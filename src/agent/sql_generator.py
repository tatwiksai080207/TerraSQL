from __future__ import annotations
from decimal import Decimal
import re
import time
from typing import Tuple, Dict, Any, List, Optional, Set
from openai import APIError, AuthenticationError
from sqlalchemy import text
from sqlglot import exp
from db.connection import get_readonly_engine
from src.config import settings
from src.agent.llm_client import LLMClient, LLMUnavailableError
from src.agent.schemas import QueryPlan, SQLResponse
from src.agent.sql_guard import SQLGuard

SQL_SYSTEM_PROMPT = """You are an expert PostGIS spatial SQL engineer writing secure, high-performance spatial queries for TerraSQL.

Database Schema:
1. 'aois' (aoi_id TEXT PRIMARY KEY, name TEXT, utm_epsg INT, bbox_utm GEOMETRY(Polygon, 0), bbox_4326 GEOMETRY(Polygon, 4326))
   (Notice: in table 'aois', the boundary columns are 'bbox_utm' and 'bbox_4326', NOT geom_utm or geom_4326)
2. 'osm_waterways' (id SERIAL, aoi_id TEXT, name TEXT, waterway_type TEXT, geom_utm GEOMETRY(Geometry, 0), geom_4326 GEOMETRY(Geometry, 4326))
3. 'osm_roads' (id SERIAL, aoi_id TEXT, name TEXT, highway_type TEXT, geom_utm GEOMETRY(Geometry, 0), geom_4326 GEOMETRY(Geometry, 4326))
   (Notice: osm_roads uses 'highway_type', NOT 'road_type')
4. 'osm_buildings' (id SERIAL, aoi_id TEXT, name TEXT, building_type TEXT, area_sqm FLOAT, geom_utm GEOMETRY(Geometry, 0), geom_4326 GEOMETRY(Geometry, 4326))
5. 'vlm_extracted_features' (id SERIAL, aoi_id TEXT, class_label TEXT, confidence FLOAT, area_sqm FLOAT, geom_utm GEOMETRY(MultiPolygon, 0), geom_4326 GEOMETRY(MultiPolygon, 4326))
   (Notice: vlm_extracted_features does NOT have a 'name' column; use id, class_label, confidence, area_sqm)

Strict Rules:
1. ALWAYS filter every referenced table by `aoi_id = '{aoi_id}'`.
2. ALWAYS use `geom_utm` for all metric calculations (ST_DWithin, ST_Distance, ST_Area, ST_Buffer, ST_Intersects, ST_Touches).
   NEVER use `geom_4326` for distance or area checks.
3. For queries returning feature geometries, include `ST_AsGeoJSON(geom_4326) AS geojson` (or `ST_AsGeoJSON(t.geom_4326) AS geojson`) in the SELECT clause. For pure scalar counts or aggregations, you do NOT need to join the 'aois' table; simply query the target table directly.
4. ALWAYS use `SELECT DISTINCT t.id, ...` or `WHERE EXISTS (...)` so spatial joins against multi-segment roads or waterways never return duplicate polygons for the same feature.
5. Output ONLY the raw executable SQL query string. Do NOT wrap in markdown fences (```sql). Do NOT write conversational explanations.
"""


class SQLGenerator:
    """Schema-aware Text-to-PostGIS query generator with SQLGuard validation and self-healing retry loop."""

    def __init__(self, llm_client: Optional[LLMClient] = None, engine=None) -> None:
        self.llm = llm_client or LLMClient()
        self.engine = engine or get_readonly_engine()

    def generate_and_execute(
        self,
        plan: QueryPlan,
        max_retries: int = 2,
        allowed_aoi_ids: Optional[Set[str]] = None,
        required_aoi_id: Optional[str] = None,
        include_explain_plan: bool = False,
    ) -> SQLResponse:
        """Generate, validate, and execute PostGIS SQL once with self-healing retry loop."""
        prompt = (
            f"Generate PostGIS spatial SQL for target AOI '{plan.aoi_id}'.\n"
            f"User Prompt: {plan.raw_query}\n"
            f"Known OSM Layers: {plan.known_osm_layers}\n"
            f"Unmapped VLM Targets: {plan.unmapped_vlm_targets}\n"
            f"Spatial Operations: {plan.spatial_operations}\n"
        )

        current_prompt = prompt
        retries = 0
        total_llm_ms = 0.0
        cleaned_sql = ""
        using_fallback = False

        while retries <= max_retries:
            t_llm_start = time.perf_counter()
            try:
                raw_sql = self.llm.generate_text(
                    prompt=current_prompt,
                    system_prompt=SQL_SYSTEM_PROMPT.format(aoi_id=plan.aoi_id),
                    temperature=0.0,
                )
            except AuthenticationError as auth_exc:
                return SQLResponse(
                    sql="",
                    is_valid=False,
                    execution_error=f"LLM provider authentication failed: {auth_exc}",
                    retries=retries,
                    llm_latency_ms=round(total_llm_ms + (time.perf_counter() - t_llm_start) * 1000, 2),
                )
            except (LLMUnavailableError, APIError):
                raw_sql = self._fallback_count_sql(plan)
                using_fallback = True
                if not raw_sql:
                    return SQLResponse(
                        sql="",
                        is_valid=False,
                        execution_error="The language model is unavailable. Offline queries support simple counts of existing features.",
                        retries=retries,
                        llm_latency_ms=round(total_llm_ms + (time.perf_counter() - t_llm_start) * 1000, 2),
                    )
            total_llm_ms += (time.perf_counter() - t_llm_start) * 1000.0
            cleaned_sql = self._clean_sql(raw_sql)

            # Step 1: SQLGuard AST validation + AOI scoping
            is_valid, guard_err = SQLGuard.validate_postgis_sql(
                cleaned_sql,
                allowed_aoi_ids=allowed_aoi_ids,
                required_aoi_id=required_aoi_id,
            )
            if not is_valid:
                print(f"[SQLGenerator] SQLGuard validation error (attempt {retries + 1}): {guard_err}")
                if using_fallback or retries == max_retries:
                    return SQLResponse(
                        sql=cleaned_sql,
                        is_valid=False,
                        guard_error=guard_err,
                        retries=retries,
                        llm_latency_ms=round(total_llm_ms, 2),
                    )
                current_prompt = (
                    f"{prompt}\n\nYour previous SQL query failed security validation:\n"
                    f"Query: {cleaned_sql}\n"
                    f"Validation Error: {guard_err}\n"
                    "Please fix the error and output valid PostGIS SQL adhering strictly to the safety guidelines."
                )
                retries += 1
                continue

            bounded_sql = SQLGuard.apply_row_limit(cleaned_sql, max_rows=settings.MAX_QUERY_ROWS)

            # Step 2: Single read-only execution via PostGIS (eliminates EXPLAIN ANALYZE duplicate run)
            try:
                columns, rows, explain_data, pg_ms = self._execute_readonly(
                    bounded_sql,
                    include_explain_plan=include_explain_plan,
                )
                scalar_result = None
                if len(rows) == 1 and len(columns) == 1:
                    scalar_result = rows[0][columns[0]]
                return SQLResponse(
                    sql=bounded_sql,
                    is_valid=True,
                    retries=retries,
                    columns=columns,
                    rows=rows,
                    row_count=len(rows),
                    scalar_result=scalar_result,
                    explain_analyze=explain_data,
                    llm_latency_ms=round(total_llm_ms, 2),
                    postgis_latency_ms=round(pg_ms, 2),
                )
            except Exception as e:
                db_err = str(e)
                print(f"[SQLGenerator] Database execution error (attempt {retries + 1}): {db_err}")
                if using_fallback or retries == max_retries:
                    return SQLResponse(
                        sql=bounded_sql,
                        is_valid=False,
                        execution_error=db_err,
                        retries=retries,
                        llm_latency_ms=round(total_llm_ms, 2),
                    )
                current_prompt = (
                    f"{prompt}\n\nYour previous SQL query produced a database execution error:\n"
                    f"Query: {bounded_sql}\n"
                    f"Postgres Error: {db_err}\n"
                    "Please fix the query syntax/semantics and output valid executable PostGIS SQL."
                )
                retries += 1

        return SQLResponse(
            sql=cleaned_sql,
            is_valid=False,
            execution_error="Exceeded maximum self-healing retry attempts.",
            retries=retries,
            llm_latency_ms=round(total_llm_ms, 2),
        )

    @staticmethod
    def _fallback_count_sql(plan: QueryPlan) -> Optional[str]:
        """Answer simple inventory counts without asking a remote provider."""
        match = re.fullmatch(
            r"(?:how many|count(?: the)?)\s+(storage tanks?|warehouses?|industrial buildings?|solar panels?|buildings?|roads?|waterways?)"
            rf"(?:\s+(?:exist|are there))?(?:\s+in\s+(?:this AOI|{re.escape(plan.aoi_id)}))?[.?!]?",
            plan.raw_query.strip(),
            re.IGNORECASE,
        )
        if not match:
            return None
        feature = match[1].lower().removesuffix("s")
        table = {"building": "osm_buildings", "road": "osm_roads", "waterway": "osm_waterways"}.get(feature)
        aoi = exp.Literal.string(plan.aoi_id).sql(dialect="postgres")
        if table:
            return f"SELECT COUNT(*) AS count FROM {table} WHERE aoi_id = {aoi}"
        label = exp.Literal.string(feature).sql(dialect="postgres")
        return f"SELECT COUNT(*) AS count FROM vlm_extracted_features WHERE aoi_id = {aoi} AND LOWER(class_label) = {label}"

    @staticmethod
    def _serialize_cell(val: Any) -> Any:
        if isinstance(val, Decimal):
            return float(val)
        return val

    def _execute_readonly(
        self,
        sql_query: str,
        include_explain_plan: bool = False,
    ) -> Tuple[List[str], List[Dict[str, Any]], Optional[Dict[str, Any]], float]:
        """Execute validated query ONCE using read-only role with statement timeout."""
        t_pg_start = time.perf_counter()
        with self.engine.connect() as conn:
            conn.execute(text(f"SET statement_timeout = '{int(settings.QUERY_TIMEOUT_MS)}';"))
            result = conn.execute(text(sql_query))
            keys = [str(k) for k in result.keys()]
            rows = [
                {k: self._serialize_cell(v) for k, v in zip(keys, row)}
                for row in result.fetchall()
            ]

            explain_data = None
            if include_explain_plan:
                try:
                    # Planner-only EXPLAIN (without ANALYZE) so SQL never executes twice!
                    exp_res = conn.execute(text(f"EXPLAIN (FORMAT JSON) {sql_query}"))
                    exp_row = exp_res.fetchone()
                    if exp_row and exp_row[0]:
                        explain_data = exp_row[0][0] if isinstance(exp_row[0], list) else exp_row[0]
                except Exception:
                    explain_data = None

            pg_ms = (time.perf_counter() - t_pg_start) * 1000.0
            return keys, rows, explain_data, pg_ms

    @staticmethod
    def _clean_sql(raw_text: str) -> str:
        """Strip markdown fences and whitespace from LLM output."""
        text_str = raw_text.strip()
        if text_str.startswith("```sql"):
            text_str = text_str[6:]
        elif text_str.startswith("```"):
            text_str = text_str[3:]
        if text_str.endswith("```"):
            text_str = text_str[:-3]
        return text_str.strip().rstrip(";")

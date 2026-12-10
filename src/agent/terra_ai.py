from __future__ import annotations

import json
import re
import uuid
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text

from db.connection import get_admin_engine
from src.agent.llm_client import LLMClient
from src.agent.tools import ToolExecutionResult, execute_validated_tool
from src.auth.dependencies import AuthenticatedUser


class AgentTurnRouting(BaseModel):
    """Structured tool routing plan chosen by Terra AI."""
    tool_name: str = Field(
        description=(
            "Exact tool from: query_spatial_database, list_layers, detect_objects, filter_features, "
            "create_buffer, calculate_area, calculate_distance, find_nearest_features, intersect_layers, "
            "compare_imagery, generate_statistics, highlight_features, fly_to_location, export_results, "
            "search_location, create_aoi, none"
        )
    )
    tool_args: Dict[str, Any] = Field(default_factory=dict)
    follow_up_questions: List[str] = Field(default_factory=list)
    direct_explanation: str = ""


_ROUTER_PROMPT = """You are Terra AI, the contextual geospatial intelligence assistant inside TerraSQL 2.0.
Given the user message, conversation history, active AOI, visible layers, and selected features, choose the best validated tool to invoke.

Allowed tools:
- query_spatial_database: { "query": "<standalone natural language spatial question referencing context>" }
- list_layers: { "aoi_id": "<aoi>" }
- detect_objects: { "target_labels": ["<class>"], "cleaning_mode": "python_morph|grass" }
- filter_features: { "class_label": "<optional>", "min_area_sqm": 0, "min_confidence": 0 }
- create_buffer: { "source_layer": "osm_waterways|osm_roads|osm_buildings|vlm_extracted_features", "distance_meters": 200 }
- calculate_area: { "aoi_id": "<aoi>" }
- find_nearest_features: { "reference_layer": "osm_waterways|osm_roads|osm_buildings", "limit": 10 }
- calculate_distance: { "reference_layer": "osm_waterways|osm_roads|osm_buildings" }
- intersect_layers: { "layer_a": "...", "layer_b": "..." }
- compare_imagery: { "aoi_id": "<aoi>" }
- generate_statistics: { "aoi_id": "<aoi>" }
- search_location: { "query": "<place name or coordinates>" }
- fly_to_location: { "aoi_id": "<aoi>", "lon": <optional>, "lat": <optional> }
- export_results: { "aoi_id": "<aoi>" }
- none: Use ONLY for pure methodological explanations that require no database or map tool.

Provide 2-3 concise suggested follow_up_questions. Rewrite pronouns like 'those' or 'it' into explicit spatial intent in tool_args.query!"""


def create_or_get_conversation(
    conversation_id: Optional[str],
    aoi_id: Optional[str],
    project_id: Optional[str],
    user_id: Optional[str],
    title: str = "New Terra AI Session",
) -> str:
    eng = get_admin_engine()
    if conversation_id:
        with eng.connect() as conn:
            found = conn.execute(
                text("SELECT aoi_id, user_id FROM conversations WHERE id = :id;"),
                {"id": conversation_id},
            ).fetchone()
        if not found:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        if found.user_id != user_id:
            raise HTTPException(status_code=403, detail="Only the conversation owner can continue it.")
        if found.aoi_id != aoi_id:
            raise HTTPException(status_code=409, detail="This conversation belongs to another AOI.")
        return conversation_id

    cid = f"conv_{uuid.uuid4().hex[:10]}"
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO conversations (id, project_id, aoi_id, user_id, title)
                VALUES (
                    :id, (SELECT project_id FROM aois WHERE aoi_id = :aoi), :aoi, :uid, :title
                );
                """
            ),
            {"id": cid, "aoi": aoi_id, "uid": user_id, "title": title[:120]},
        )
    return cid


def save_conversation_message(
    conversation_id: str,
    role: str,
    content: str,
    tool_calls: Optional[List[Dict[str, Any]]] = None,
    result_meta: Optional[Dict[str, Any]] = None,
) -> str:
    mid = f"msg_{uuid.uuid4().hex[:12]}"
    eng = get_admin_engine()
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO messages (id, conversation_id, role, content, tool_calls_json, result_meta_json)
                VALUES (:id, :cid, :role, :content, CAST(:tc AS jsonb), CAST(:meta AS jsonb));
                """
            ),
            {
                "id": mid,
                "cid": conversation_id,
                "role": role,
                "content": content,
                "tc": json.dumps(tool_calls or []),
                "meta": json.dumps(result_meta or {}),
            },
        )
        conn.execute(
            text("UPDATE conversations SET updated_at = NOW() WHERE id = :cid;"),
            {"cid": conversation_id},
        )
    return mid


def load_conversation_messages(conversation_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    eng = get_admin_engine()
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT id, role, content, tool_calls_json, result_meta_json, created_at
                FROM messages
                WHERE conversation_id = :cid
                ORDER BY created_at ASC
                LIMIT :lim;
                """
            ),
            {"cid": conversation_id, "lim": limit},
        ).fetchall()
    return [
        {
            "id": r.id,
            "role": r.role,
            "content": r.content,
            "tool_calls": r.tool_calls_json or [],
            "result_meta": r.result_meta_json or {},
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


class TerraAIAssistant:
    """Contextual multi-turn conversational GIS assistant orchestrating typed tools and PostGIS SQL."""

    def __init__(self, llm_client: Optional[LLMClient] = None) -> None:
        self.llm = llm_client or LLMClient()

    def _heuristic_route(self, user_message: str, aoi_id: str) -> AgentTurnRouting:
        q = user_message.lower().strip()
        if any(w in q for w in ("detect ", "run detection", "extract new", "segment ")):
            target = "storage tank"
            for candidate in ("solar panel", "warehouse", "industrial building", "storage tank", "shipping container"):
                if candidate in q:
                    target = candidate
                    break
            return AgentTurnRouting(
                tool_name="detect_objects",
                tool_args={"aoi_id": aoi_id, "target_labels": [target]},
                follow_up_questions=[f"List all {target} features in {aoi_id}", "Compute area statistics by class"],
            )
        if q.startswith("fly to ") or "zoom to " in q:
            return AgentTurnRouting(
                tool_name="fly_to_location",
                tool_args={"aoi_id": aoi_id},
                follow_up_questions=["Show layers in this AOI", "Filter largest features"],
            )
        if "search place" in q or "locate " in q:
            place = re.sub(r"^(search place|locate)\s+", "", q).strip()
            return AgentTurnRouting(tool_name="search_location", tool_args={"query": place})
        if "export" in q or "download geopackage" in q or "gpkg" in q:
            return AgentTurnRouting(tool_name="export_results", tool_args={"aoi_id": aoi_id})
        if "list layers" in q or "what layers" in q or "available layers" in q:
            return AgentTurnRouting(
                tool_name="list_layers",
                tool_args={"aoi_id": aoi_id},
                follow_up_questions=["Find storage tanks within 500m of waterways", "Compute area breakdown"],
            )
        if "buffer" in q and ("water" in q or "road" in q):
            m = re.search(r"(\d+)\s*m", q)
            dist = float(m.group(1)) if m else 250.0
            src = "osm_waterways" if "water" in q else "osm_roads"
            return AgentTurnRouting(tool_name="create_buffer", tool_args={"source_layer": src, "distance_meters": dist})
        if "nearest" in q and ("water" in q or "road" in q or "building" in q):
            ref = "osm_waterways" if "water" in q else ("osm_roads" if "road" in q else "osm_buildings")
            return AgentTurnRouting(tool_name="find_nearest_features", tool_args={"reference_layer": ref, "limit": 10})
        if "statistics" in q or "area breakdown" in q or "summary stats" in q:
            return AgentTurnRouting(tool_name="generate_statistics", tool_args={"aoi_id": aoi_id})
        if "compare imagery" in q or "spectral bands" in q:
            return AgentTurnRouting(tool_name="compare_imagery", tool_args={"aoi_id": aoi_id})

        return AgentTurnRouting(
            tool_name="query_spatial_database",
            tool_args={"query": user_message, "aoi_id": aoi_id},
            follow_up_questions=[
                "Export the current results as GeoPackage",
                "Show nearest distance to osm_waterways",
            ],
        )

    def handle_turn(
        self,
        user_message: str,
        aoi_id: str,
        conversation_id: Optional[str] = None,
        project_id: Optional[str] = "proj_terrasql_demo",
        visible_layers: Optional[List[str]] = None,
        selected_feature_ids: Optional[List[str]] = None,
        confirmed_tool: Optional[Dict[str, Any]] = None,
        user: Optional[AuthenticatedUser] = None,
    ) -> Dict[str, Any]:
        """Process one conversational turn, persist history, run validated GIS tool, and return rich structured payload."""
        cid = create_or_get_conversation(
            conversation_id=conversation_id,
            aoi_id=aoi_id,
            project_id=project_id,
            user_id=user.id if user else None,
            title=user_message[:60],
        )
        history = load_conversation_messages(cid, limit=10)
        save_conversation_message(cid, "user", user_message)

        # If caller explicitly confirmed a pending tool (e.g. detect_objects), execute directly
        if confirmed_tool and confirmed_tool.get("tool_name"):
            tool_name = str(confirmed_tool["tool_name"])
            tool_args = dict(confirmed_tool.get("tool_args") or {})
            if tool_name == "create_aoi" and project_id:
                tool_args.setdefault("project_id", project_id)
            tool_res = execute_validated_tool(
                tool_name=tool_name,
                args=tool_args,
                aoi_id=aoi_id,
                user=user,
                confirmed=True,
            )
            assistant_text = tool_res.summary
            follow_ups = ["List layers in active AOI", "Generate statistics summary"]
            save_conversation_message(
                cid,
                "assistant",
                assistant_text,
                tool_calls=[{"tool_name": tool_res.tool_name, "status": tool_res.status}],
                result_meta={"tool_result": tool_res.model_dump(), "follow_ups": follow_ups},
            )
            return {
                "conversation_id": cid,
                "assistant_message": assistant_text,
                "tool_result": tool_res.model_dump(),
                "follow_up_questions": follow_ups,
            }

        # Build context prompt for contextual resolution across turns
        hist_snippet = "\n".join(f"{m['role']}: {m['content']}" for m in history[-6:])
        ctx_prompt = (
            f"Active AOI: {aoi_id}\n"
            f"Visible Layers: {visible_layers or []}\n"
            f"Selected Features: {selected_feature_ids or []}\n"
            f"Recent Conversation:\n{hist_snippet}\n\n"
            f"Current User Message: {user_message}"
        )

        # Prefer fast deterministic route for obvious GIS actions; use LLM router for complex conversational phrasing
        heuristic = self._heuristic_route(user_message, aoi_id)
        routing = heuristic
        if heuristic.tool_name == "query_spatial_database" and len(history) > 0:
            try:
                routing = self.llm.generate_structured(
                    prompt=ctx_prompt,
                    schema=AgentTurnRouting,
                    system_prompt=_ROUTER_PROMPT,
                )
            except Exception:
                routing = heuristic

        if routing.tool_name == "none":
            assistant_text = routing.direct_explanation or (
                "I can query PostGIS layers, detect objects on imagery, measure distances/buffers, inspect spectral bands, or export GeoPackages for your active AOI."
            )
            tool_res = ToolExecutionResult(
                tool_name="none",
                factual_basis="assistant_explanation",
                summary=assistant_text,
            )
        else:
            tool_res = execute_validated_tool(
                tool_name=routing.tool_name,
                args=routing.tool_args,
                aoi_id=aoi_id,
                user=user,
                confirmed=False,
            )
            assistant_text = tool_res.summary

        follow_ups = routing.follow_up_questions or [
            "Show association rules for this query",
            "Generate area statistics in this AOI",
        ]

        save_conversation_message(
            cid,
            "assistant",
            assistant_text,
            tool_calls=[{"tool_name": tool_res.tool_name, "status": tool_res.status, "factual_basis": tool_res.factual_basis}],
            result_meta={
                "factual_basis": tool_res.factual_basis,
                "sql": tool_res.sql,
                "map_action": tool_res.map_action,
                "follow_ups": follow_ups,
            },
        )

        return {
            "conversation_id": cid,
            "assistant_message": assistant_text,
            "tool_result": tool_res.model_dump(),
            "follow_up_questions": follow_ups,
        }

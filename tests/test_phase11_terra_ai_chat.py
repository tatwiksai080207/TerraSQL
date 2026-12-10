from __future__ import annotations

import sys
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import text

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from db.connection import get_admin_engine
from src.agent.tools import execute_validated_tool
from src.api.main import app

client = TestClient(app)


def test_terra_ai_tool_safety_and_confirmation_gate():
    """Verify disallowed tools are blocked and costly GPU detect_objects requires explicit confirmation."""
    blocked = execute_validated_tool("exec_python", {"code": "print(1)"}, "houston_tanks", None)
    assert blocked.status == "error"
    assert "not in the approved" in blocked.summary

    gated = execute_validated_tool(
        "detect_objects",
        {"target_labels": ["solar panel"], "cleaning_mode": "python_morph"},
        "houston_tanks",
        None,
        confirmed=False,
    )
    assert gated.status == "confirmation_required"
    assert "Confirm to start" in gated.summary

    stats = execute_validated_tool("generate_statistics", {"aoi_id": "houston_tanks"}, "houston_tanks", None)
    assert stats.status == "ok"
    assert stats.factual_basis == "postgis_computed"
    assert len(stats.data["rows"]) >= 1

    buf = execute_validated_tool(
        "create_buffer",
        {"source_layer": "osm_waterways", "distance_meters": 150.0},
        "houston_tanks",
        None,
    )
    assert buf.status == "ok"
    assert buf.geojson and len(buf.geojson["features"]) >= 1


def test_conversational_persistence_and_streaming_chat():
    """Verify multi-turn conversation storage, SSE streaming chat endpoint, and clean teardown."""
    conv_id = None
    try:
        # Turn 1 via standard chat endpoint using list_layers tool (zero LLM key cost)
        r1 = client.post(
            "/api/v2/chat",
            json={
                "message": "What layers are available in houston_tanks?",
                "aoi_id": "houston_tanks",
                "visible_layers": ["aoi_boundary", "osm_waterways", "vlm_extracted_features"],
            },
        )
        assert r1.status_code == 200, r1.text
        d1 = r1.json()
        conv_id = d1["conversation_id"]
        assert d1["tool_result"]["tool_name"] == "list_layers"
        assert d1["tool_result"]["data"]["counts"]["vlm_extracted_features"] >= 80
        assert len(d1["follow_up_questions"]) >= 1
        wrong_aoi = client.post(
            "/api/v2/chat",
            json={"message": "List layers", "aoi_id": "bengaluru_peenya", "conversation_id": conv_id},
        )
        assert wrong_aoi.status_code == 409

        # Turn 2 via SSE streaming endpoint reusing conversation_id
        r2 = client.post(
            "/api/v2/chat/stream",
            json={
                "message": "Compute summary stats for this AOI",
                "aoi_id": "houston_tanks",
                "conversation_id": conv_id,
            },
        )
        assert r2.status_code == 200
        assert "text/event-stream" in r2.headers["content-type"]
        body_text = r2.text
        assert '"type": "token"' in body_text
        assert '"type": "result"' in body_text

        # Verify persisted message history (2 user turns + 2 assistant turns = 4 messages)
        hist = client.get(f"/api/v2/conversations/{conv_id}")
        assert hist.status_code == 200
        assert len(hist.json()["messages"]) == 4

        # Clean delete via API
        del_res = client.delete(f"/api/v2/conversations/{conv_id}")
        assert del_res.status_code == 200
        conv_id = None

    finally:
        if conv_id:
            with get_admin_engine().begin() as conn:
                conn.execute(text("DELETE FROM conversations WHERE id = :cid;"), {"cid": conv_id})

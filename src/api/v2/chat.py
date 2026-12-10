from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, AsyncIterator, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from db.connection import get_admin_engine
from src.agent.terra_ai import TerraAIAssistant, load_conversation_messages
from src.auth.dependencies import AuthenticatedUser, check_aoi_access, get_accessible_aoi_ids, get_optional_user

router = APIRouter(prefix="/api/v2", tags=["Terra AI Assistant"])
logger = logging.getLogger(__name__)


class ChatTurnRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    aoi_id: str
    project_id: Optional[str] = "proj_terrasql_demo"
    conversation_id: Optional[str] = None
    visible_layers: List[str] = Field(default_factory=list)
    selected_feature_ids: List[str] = Field(default_factory=list)
    confirmed_tool: Optional[Dict[str, Any]] = None


@router.get("/conversations")
def list_conversations(
    aoi_id: Optional[str] = Query(default=None),
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """List persisted Terra AI conversations scoped strictly to the authenticated user."""
    if aoi_id:
        check_aoi_access(aoi_id, user, require_write=False)
    if user is None:
        return {"conversations": []}
    eng = get_admin_engine()
    clauses = ["aoi_id = ANY(:allowed_aois)", "user_id = :uid"]
    params: Dict[str, Any] = {"allowed_aois": sorted(get_accessible_aoi_ids(user)), "uid": user.id}
    if aoi_id:
        clauses.append("aoi_id = :aoi")
        params["aoi"] = aoi_id

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                f"""
                SELECT id, project_id, aoi_id, title, created_at, updated_at
                FROM conversations
                {where_sql}
                ORDER BY updated_at DESC
                LIMIT 30;
                """
            ),
            params,
        ).fetchall()
    return {
        "conversations": [
            {
                "id": r.id,
                "project_id": r.project_id,
                "aoi_id": r.aoi_id,
                "title": r.title,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            }
            for r in rows
        ]
    }


@router.get("/conversations/{conversation_id}")
def get_conversation_detail(
    conversation_id: str,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """Retrieve persisted multi-turn messages for a conversation."""
    eng = get_admin_engine()
    with eng.connect() as conn:
        conv = conn.execute(
            text("SELECT id, project_id, aoi_id, user_id, title FROM conversations WHERE id = :cid;"),
            {"cid": conversation_id},
        ).fetchone()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    if conv.user_id and (not user or (conv.user_id != user.id and user.role != "admin")):
        raise HTTPException(status_code=403, detail="Access denied to private conversation.")
    if conv.aoi_id:
        check_aoi_access(conv.aoi_id, user, require_write=False)

    msgs = load_conversation_messages(conversation_id, limit=50)
    return {
        "conversation": {
            "id": conv.id,
            "project_id": conv.project_id,
            "aoi_id": conv.aoi_id,
            "title": conv.title,
        },
        "messages": msgs,
    }


@router.delete("/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: str,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, str]:
    eng = get_admin_engine()
    with eng.begin() as conn:
        conv = conn.execute(text("SELECT user_id, aoi_id FROM conversations WHERE id = :cid;"), {"cid": conversation_id}).fetchone()
        if not conv:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        if conv.user_id and (not user or (conv.user_id != user.id and user.role != "admin")):
            raise HTTPException(status_code=403, detail="Cannot delete another user's conversation.")
        if conv.aoi_id:
            check_aoi_access(conv.aoi_id, user, require_write=False)
        conn.execute(text("DELETE FROM conversations WHERE id = :cid;"), {"cid": conversation_id})
    return {"status": "deleted", "id": conversation_id}


@router.post("/chat")
def post_chat_turn(
    payload: ChatTurnRequest,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> Dict[str, Any]:
    """Execute one contextual Terra AI conversational turn and persist to PostgreSQL."""
    check_aoi_access(payload.aoi_id, user, require_write=False)
    assistant = TerraAIAssistant()
    return assistant.handle_turn(
        user_message=payload.message,
        aoi_id=payload.aoi_id,
        conversation_id=payload.conversation_id,
        project_id=payload.project_id,
        visible_layers=payload.visible_layers,
        selected_feature_ids=payload.selected_feature_ids,
        confirmed_tool=payload.confirmed_tool,
        user=user,
    )


@router.post("/chat/stream")
async def stream_chat_turn(
    payload: ChatTurnRequest,
    user: Optional[AuthenticatedUser] = Depends(get_optional_user),
) -> StreamingResponse:
    """Stream Terra AI conversational turn via Server-Sent Events (status -> tokens -> structured result)."""
    await asyncio.to_thread(check_aoi_access, payload.aoi_id, user, False)

    async def event_stream() -> AsyncIterator[str]:
        yield f"data: {json.dumps({'type': 'status', 'stage': 'Planning tool & checking context'})}\n\n"
        assistant = TerraAIAssistant()
        try:
            result = await asyncio.to_thread(
                assistant.handle_turn,
                user_message=payload.message,
                aoi_id=payload.aoi_id,
                conversation_id=payload.conversation_id,
                project_id=payload.project_id,
                visible_layers=payload.visible_layers,
                selected_feature_ids=payload.selected_feature_ids,
                confirmed_tool=payload.confirmed_tool,
                user=user,
            )
        except HTTPException as exc:
            yield f"data: {json.dumps({'type': 'error', 'message': exc.detail})}\n\n"
            return
        except Exception:
            logger.exception("Chat stream failed for AOI %s", payload.aoi_id)
            yield f"data: {json.dumps({'type': 'error', 'message': 'Chat processing failed.'})}\n\n"
            return

        # Stream assistant reply cleanly word-by-word for responsive UX
        words = str(result.get("assistant_message") or "").split(" ")
        for idx in range(0, len(words), 4):
            chunk = " ".join(words[idx : idx + 4]) + (" " if idx + 4 < len(words) else "")
            yield f"data: {json.dumps({'type': 'token', 'token': chunk})}\n\n"
            await asyncio.sleep(0.015)

        yield f"data: {json.dumps({'type': 'result', 'payload': result})}\n\n"
        yield f"data: {json.dumps({'type': 'done'})}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")

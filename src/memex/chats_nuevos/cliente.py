"""El botón del aviso → el API. El asistente corre en otro contenedor y la traída de WhatsApp vive
en el proceso del API (su cliente vivo), así que la decisión siempre pasa por
`POST /chats-nuevos/{id}/decision` (`MEMEX_BASE_URL`, default http://localhost:8787)."""

from __future__ import annotations

import os

import httpx


def _base_url() -> str:
    return os.environ.get("MEMEX_BASE_URL", "http://localhost:8787").rstrip("/")


async def decidir_por_api(chat_row_id: int, decision: str) -> str:
    """Manda la decisión y devuelve la frase para el chat («Listo: …»)."""
    async with httpx.AsyncClient(base_url=_base_url(), timeout=30.0) as api:
        r = await api.post(f"/chats-nuevos/{chat_row_id}/decision", json={"decision": decision})
    if r.status_code == 404:
        return "Ese grupo ya no está en la lista."
    r.raise_for_status()
    return str(r.json().get("mensaje") or "Listo.")

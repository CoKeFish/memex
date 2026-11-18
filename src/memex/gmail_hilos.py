"""Ponerle el hilo de Gmail a los correos YA guardados, para que «Abrir en Gmail» abra el correo.

Los correos nuevos lo traen desde la ingesta (`ingestors/imap/gmail_ids` explica el porqué). Los de
antes no: este camino se lo pregunta a Gmail por IMAP, por UID y en tandas, y lo deja en
`inbox.payload.gmail_thrid`. No usa modelo ni cuesta. Un UID solo vale dentro de la UIDVALIDITY con
la que se guardó: si la carpeta cambió, esos correos se dejan como están (siguen abriendo por
búsqueda). Superficies: `POST /inbox/gmail-hilos` y `memex-inspect gmail-hilos`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy import text

from memex.db import connection
from memex.ingestors.imap.gmail_ids import GMAIL_SERVERS, PAYLOAD_KEY
from memex.logging import get_logger

_log = get_logger("memex.gmail_hilos")

#: Fila de un correo pendiente → cliente IMAP de su fuente, como contexto (`with`).
Abrir = Callable[[dict[str, Any]], Any]


def _pendientes(user_id: int) -> list[dict[str, Any]]:
    """Los correos de fuentes IMAP de Gmail que todavía no tienen el hilo, con su fuente."""
    with connection() as conn:
        rows = (
            conn.execute(
                text(
                    """
                    SELECT i.id, i.external_id, i.payload->>'folder' AS folder,
                           s.id AS source_id, s.type, s.config, s.account_id
                      FROM inbox i JOIN sources s ON s.id = i.source_id
                     WHERE i.user_id = :u AND s.type = 'imap'
                       AND lower(s.config->>'server') = ANY(:srv)
                       AND coalesce(i.payload->>:k, '') = ''
                     ORDER BY i.id
                    """
                ),
                {"u": user_id, "srv": sorted(GMAIL_SERVERS), "k": PAYLOAD_KEY},
            )
            .mappings()
            .all()
        )
    return [dict(r) for r in rows]


def backfill(user_id: int, *, abrir: Abrir | None = None) -> dict[str, int]:
    """Completa el hilo de los correos que no lo tienen. Devuelve cuántos faltaban, cuántos
    quedaron, cuántos no tienen hilo (ya no están en la cuenta) y cuántos son de una carpeta que
    cambió. `abrir` es inyectable para los tests."""
    pendientes = _pendientes(user_id)
    out = {"pendientes": len(pendientes), "resueltos": 0, "sin_hilo": 0, "carpeta_cambio": 0}
    if not pendientes:
        return out
    abrir = abrir or _abrir_cliente(user_id)

    por_fuente: dict[int, list[dict[str, Any]]] = {}
    for r in pendientes:
        por_fuente.setdefault(int(r["source_id"]), []).append(r)

    for filas in por_fuente.values():
        # (carpeta, uidvalidity) → [(inbox_id, uid)]
        grupos: dict[tuple[str, int], list[tuple[int, int]]] = {}
        for r in filas:
            partes = str(r["external_id"]).split(":")
            if len(partes) != 4 or partes[0] != "imap" or not r["folder"]:
                out["sin_hilo"] += 1
                continue
            try:
                clave = (str(r["folder"]), int(partes[2]))
                grupos.setdefault(clave, []).append((int(r["id"]), int(partes[3])))
            except ValueError:
                out["sin_hilo"] += 1
        with abrir(filas[0]) as cliente:
            for (carpeta, uidvalidity), items in grupos.items():
                if cliente.folder_uidvalidity(carpeta) != uidvalidity:
                    out["carpeta_cambio"] += len(items)
                    continue
                hilos = cliente.gmail_thread_ids(carpeta, [uid for _, uid in items])
                pares = [(iid, hilos[uid]) for iid, uid in items if uid in hilos]
                out["sin_hilo"] += len(items) - len(pares)
                out["resueltos"] += _guardar(user_id, pares)
    _log.info("gmail_hilos.backfill", user_id=user_id, **out)
    return out


def _guardar(user_id: int, pares: list[tuple[int, str]]) -> int:
    if not pares:
        return 0
    with connection() as conn:
        conn.execute(
            text(
                "UPDATE inbox SET payload = payload || jsonb_build_object(CAST(:k AS text), "
                "CAST(:h AS text)) WHERE id = :id AND user_id = :u"
            ),
            [{"k": PAYLOAD_KEY, "h": hilo, "id": iid, "u": user_id} for iid, hilo in pares],
        )
    return len(pares)


def _abrir_cliente(user_id: int) -> Abrir:
    """Cliente IMAP real de la fuente de una fila, con los secretos del vault."""
    from memex import sources as source_registry
    from memex.ingestors.imap.client import ImapClient
    from memex.ingestors.imap.source import ImapSource
    from memex.sources.resolver import build_resolved_env

    def abrir(fila: dict[str, Any]) -> Any:
        cfg = dict(fila["config"] or {})
        with connection() as conn:
            env = build_resolved_env(
                conn,
                user_id=user_id,
                source_type=str(fila["type"]),
                cfg=cfg,
                account_id=fila["account_id"],
            )
        source = source_registry.resolve(str(fila["type"]))(cfg, env=env)
        if not isinstance(source, ImapSource):
            raise RuntimeError(f"la fuente tipo {fila['type']!r} no es IMAP")
        return ImapClient(source.cfg)

    return abrir

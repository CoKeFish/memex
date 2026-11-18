"""Política de recordatorio por elemento: «recuérdamelo cada N días» y/o «no antes de <fecha>».

Para lo que sigue vivo pero con lo que el dueño no puede hacer nada por ahora (la condonación de
un crédito que depende de un tercero, una tarea que espera a otro). Silenciar un asunto lo cierra;
esto es más suave: el elemento sigue abierto y el resumen matutino lo menciona con la frecuencia
que el dueño fijó (`cada_dias`), o recién a partir de una fecha (`desde`), o las dos cosas.

Aplica a las tres clases de cosas que el resumen lista (`kind`): `asunto`, `tarea` y `pago`. Una
tarea sin política propia hereda la de su asunto. Los PLAZOS concretos (un asunto que vence dentro
de la ventana, una tarea que vence hoy o en los próximos días) se avisan siempre: la política manda
sobre lo repetitivo (novedades, vencidas, panorama semanal, pagos fallidos), no sobre una fecha
límite. Determinista, sin LLM. Tabla `recordatorio_politicas` (0116).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.core.localtime import local_today
from memex.logging import get_logger

_log = get_logger("memex.notifications.recordatorios")

KINDS: tuple[str, ...] = ("asunto", "tarea", "pago")


@dataclass(frozen=True)
class Politica:
    kind: str
    item_id: int
    #: Cada cuántos días volver a mencionarlo; None = la cadencia general (después de `desde`).
    cada_dias: int | None
    #: No mencionarlo antes de este día; None = desde ya.
    desde: date | None
    nota: str
    #: El día en que se fijó: ancla de «cada N días» cuando no hay `desde`.
    set_on: date
    updated_at: datetime | None = None

    def toca(self, today: date, *, default: bool) -> bool:
        """¿Hoy se menciona? `default` = lo que diría la regla general sin política."""
        if self.desde is not None and today < self.desde:
            return False
        if self.cada_dias is None:
            return default
        anchor = self.desde if self.desde is not None else self.set_on
        dias = (today - anchor).days
        if dias < 0:
            return False
        if self.desde is None and dias == 0:
            return False  # el día que lo fijó ya lo sabe
        return dias % self.cada_dias == 0

    def describe(self) -> str:
        if self.cada_dias is not None and self.desde is not None:
            return f"cada {self.cada_dias} días desde el {self.desde:%d/%m}"
        if self.cada_dias is not None:
            return f"cada {self.cada_dias} días"
        assert self.desde is not None
        return f"no antes del {self.desde:%d/%m}"


def toca(pol: Politica | None, today: date, *, default: bool) -> bool:
    return default if pol is None else pol.toca(today, default=default)


def motivo(pol: Politica) -> str:
    """La línea del resumen cuando lo trae la política y no un motivo propio."""
    base = f"recordatorio {pol.describe()}"
    return f"{base} · {pol.nota}" if pol.nota else base


def as_dict(pol: Politica | None) -> dict[str, Any] | None:
    if pol is None:
        return None
    return {
        "kind": pol.kind,
        "item_id": pol.item_id,
        "cada_dias": pol.cada_dias,
        "desde": pol.desde,
        "nota": pol.nota,
        "set_on": pol.set_on,
        "descripcion": pol.describe(),
    }


def _validate(kind: str, cada_dias: int | None, desde: date | None) -> None:
    if kind not in KINDS:
        raise ValueError(f"kind inválido: {kind!r} (esperado {', '.join(KINDS)})")
    if cada_dias is not None and cada_dias < 1:
        raise ValueError("cada_dias debe ser ≥ 1")
    if cada_dias is None and desde is None:
        raise ValueError("hace falta cada_dias o desde (o las dos)")


def _from_row(r: Any) -> Politica:
    return Politica(
        kind=str(r["kind"]),
        item_id=int(r["item_id"]),
        cada_dias=int(r["cada_dias"]) if r["cada_dias"] is not None else None,
        desde=r["desde"],
        nota=str(r["nota"] or ""),
        set_on=r["set_on"],
        updated_at=r["updated_at"],
    )


def get_policies(conn: Connection, user_id: int, kind: str) -> dict[int, Politica]:
    """Todas las políticas de una clase, por id del elemento (una consulta por productor)."""
    rows = (
        conn.execute(
            text(
                "SELECT kind, item_id, cada_dias, desde, nota, set_on, updated_at "
                "FROM recordatorio_politicas WHERE user_id = :u AND kind = :k"
            ),
            {"u": user_id, "k": kind},
        )
        .mappings()
        .all()
    )
    return {int(r["item_id"]): _from_row(r) for r in rows}


def get_policy(conn: Connection, user_id: int, kind: str, item_id: int) -> Politica | None:
    r = (
        conn.execute(
            text(
                "SELECT kind, item_id, cada_dias, desde, nota, set_on, updated_at "
                "FROM recordatorio_politicas WHERE user_id = :u AND kind = :k AND item_id = :i"
            ),
            {"u": user_id, "k": kind, "i": item_id},
        )
        .mappings()
        .first()
    )
    return _from_row(r) if r else None


def set_policy(
    conn: Connection,
    user_id: int,
    kind: str,
    item_id: int,
    *,
    cada_dias: int | None,
    desde: date | None,
    nota: str = "",
    today: date | None = None,
) -> Politica:
    """Fija (o reemplaza) la política del elemento. `today` ancla «cada N días» (default: hoy)."""
    _validate(kind, cada_dias, desde)
    set_on = today or local_today()
    conn.execute(
        text(
            "INSERT INTO recordatorio_politicas "
            "(user_id, kind, item_id, cada_dias, desde, nota, set_on) "
            "VALUES (:u, :k, :i, :c, :d, :n, :s) "
            "ON CONFLICT (user_id, kind, item_id) DO UPDATE SET cada_dias = EXCLUDED.cada_dias, "
            "desde = EXCLUDED.desde, nota = EXCLUDED.nota, set_on = EXCLUDED.set_on, "
            "updated_at = NOW()"
        ),
        {"u": user_id, "k": kind, "i": item_id, "c": cada_dias, "d": desde, "n": nota, "s": set_on},
    )
    pol = get_policy(conn, user_id, kind, item_id)
    assert pol is not None
    _log.info(
        "recordatorios.set", kind=kind, item_id=item_id, cada_dias=cada_dias, desde=str(desde)
    )
    return pol


def clear_policy(conn: Connection, user_id: int, kind: str, item_id: int) -> bool:
    """Vuelve a la cadencia general. False si no había política."""
    n = conn.execute(
        text(
            "DELETE FROM recordatorio_politicas WHERE user_id = :u AND kind = :k AND item_id = :i"
        ),
        {"u": user_id, "k": kind, "i": item_id},
    ).rowcount
    if n:
        _log.info("recordatorios.clear", kind=kind, item_id=item_id)
    return bool(n)


def parse_desde(raw: str | None) -> date | None:
    """`YYYY-MM-DD` → date (None si vacío). Para CLI y API con texto."""
    if raw is None or not raw.strip():
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError as e:
        raise ValueError(f"fecha inválida {raw!r}: usa YYYY-MM-DD") from e

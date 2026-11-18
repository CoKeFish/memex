"""Suscripciones: deducir del historial de cargos QUÉ se repite y CUÁNDO se renueva.

Determinista, sin LLM (regla del proyecto: la herramienta según el problema). Agrupa los egresos
consolidados por proveedor + moneda y busca una cadencia. Lo aprendido de los cargos reales:

- **El indicio fuerte es el DÍA DEL MES, no el monto.** Nubix cobra siempre el día 1 con importes
  entre 5 y 37 USD (factura por uso): es una suscripción. OpenAI repite 10,00 USD exactos en fechas
  sueltas (15 abr, 17 abr, 20 may, 21 ago): son recargas de saldo, no una renovación. Una regla
  tipo «mismo monto cada mes» se equivoca en los dos sentidos.
- **La ingesta tiene huecos**, así que exigir meses consecutivos descartaría suscripciones reales.
  Se tolera que falten meses y eso baja la `confidence`, no descalifica.
- Por eso el detector PROPONE con una confianza y el usuario confirma (`pinned`) o descarta
  (`status='descartada'`, que ya no se vuelve a proponer). Nunca pisa lo que el usuario tocó.
- **Lo que el recibo DECLARA no espera al segundo cobro** (2026-10-01). Un recibo que dice «plan
  mensual, se renueva el 1 de noviembre» ya es la suscripción: el extractor lo anota
  (`billing_period`, `renews_on`, `product` en el `metadata` de la cruda) y acá nace con
  `source='declarada'`. Inferir por ritmo queda para lo que nadie declara. El `product` (la app,
  el plan) es el nombre visible cuando quien cobra es una razón social o un intermediario.
- **El dueño administra**: alta a mano (`create_manual`), corrección (`update_subscription`) y
  cancelación. Lo que toca queda fijado; el detector solo le refresca los hechos.

La regla de renovación se guarda en líneas RFC 5545 y se expande con el motor del calendario
(`modules.calendar.recurrence`), que es puro: sin esto habría dos implementaciones de recurrencia.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from memex.core.localtime import local_today
from memex.logging import get_logger

# Motor de recurrencia del calendario: PURO (dateutil + zona local, sin DB ni tablas de calendario).
# Se reusa a propósito para que «cada mes el día 1» signifique lo mismo en agenda y en finanzas.
from memex.modules.calendar.recurrence import RecurrenceSpec, describe, next_occurrences, to_rrule
from memex.modules.identidades.normalize import normalize_match

_log = get_logger("memex.modules.finance.subscriptions")

#: Mínimo de cargos para siquiera mirar un proveedor.
MIN_CHARGES = 2
#: Cuántos días de corrimiento se toleran respecto del día de cobro (el 1 y el 31 son "vecinos":
#: la distancia es circular, porque un cobro del 31 cae el 1 del mes siguiente en meses cortos).
ANCHOR_TOLERANCE_DAYS = 2
#: Fracción mínima que debe encajar en el día de cobro para llamarlo mensual. Se exige sobre los
#: MESES (el patrón se repite) y sobre los CARGOS (la mayoría del gasto con ese proveedor sigue el
#: patrón): sin lo segundo, unas recargas sueltas que por azar caen cerca del mismo día pasarían.
MIN_MONTHLY_RATIO = 0.6
#: Separación máxima entre dos cobros consecutivos del patrón para seguir llamándolo mensual. Tres
#: cargos del día 9 con un año de diferencia son ANUALES, no mensuales; pero la ingesta tiene
#: huecos, así que se toleran hasta ~3 meses salteados.
MAX_MONTHLY_GAP_DAYS = 130
#: Bandas de intervalo (en días) para las cadencias no mensuales.
YEARLY_BAND = (330, 400)
WEEKLY_BAND = (6, 8)
BIWEEKLY_BAND = (13, 16)
#: Cargos mínimos para aceptar una cadencia CORTA (semanal/quincenal). Con solo dos, un intervalo
#: dentro de la banda no dice nada: dos cuotas de una matrícula separadas 6 días, o dos recargas de
#: saldo, pasarían por "semanal". Con cuatro hay tres intervalos seguidos, o sea un ritmo. Lo anual
#: se queda en dos: que dos cobros caigan a ~365 días por casualidad es muy improbable.
MIN_CHARGES_SHORT_CADENCE = 4
#: Dispersión relativa del monto a partir de la cual se considera que cobra por uso.
AMOUNT_VARIES_SPREAD = 0.25
#: Confianza mínima para proponer la suscripción.
MIN_CONFIDENCE = 0.5
#: Cuántos periodos puede pasar sin cobro antes de marcarla `sin_cobros`.
STALE_PERIODS = 2
#: Días nominales de cada cadencia (para vencimiento y totales mensuales).
_PERIOD_DAYS = {"monthly": 31, "yearly": 366, "weekly": 7, "biweekly": 14}


@dataclass(frozen=True)
class Cadence:
    """Cadencia inferida de una serie de fechas de cobro."""

    #: `monthly` | `yearly` | `weekly` | `biweekly`.
    kind: str
    #: Día del mes en que cobra (solo `monthly`); None en las demás.
    anchor_day: int | None
    #: Cuántos periodos distintos respaldan el patrón.
    support: int
    confidence: float
    #: Líneas RFC 5545, listas para `next_occurrences`.
    recurrence: tuple[str, ...]
    #: Texto legible («mensual, el día 1»).
    label: str

    @property
    def period_days(self) -> int:
        return _PERIOD_DAYS[self.kind]


def _dom_distance(a: int, b: int) -> int:
    """Distancia CIRCULAR entre días del mes: el 31 y el 1 están a 1, no a 30 (un cobro del 31 cae
    el 1 en meses de 30 y en febrero)."""
    d = abs(a - b)
    return min(d, 31 - d)


def _months(days: Sequence[date]) -> set[tuple[int, int]]:
    return {(d.year, d.month) for d in days}


def _aligned(days: Sequence[date], anchor: int) -> list[date]:
    """Cargos que caen en el día de cobro (con tolerancia)."""
    return sorted(d for d in days if _dom_distance(d.day, anchor) <= ANCHOR_TOLERANCE_DAYS)


def _best_anchor(days: Sequence[date]) -> tuple[int, int]:
    """Día de cobro más respaldado y en cuántos MESES distintos cae (contar meses, no cargos, evita
    que dos cobros del mismo mes inflen el patrón)."""
    best_day, best_support = 0, 0
    for candidate in sorted({d.day for d in days}):
        support = len(_months(_aligned(days, candidate)))
        if support > best_support:
            best_day, best_support = candidate, support
    return best_day, best_support


def _intervals(days: Sequence[date]) -> list[int]:
    ordered = sorted(days)
    return [(b - a).days for a, b in pairwise(ordered)]


def _confidence(ratio: float, support: int, amount_stable: bool) -> float:
    """Qué tan creíble es el patrón: cuánto del historial encaja (`ratio`) y cuánta repetición hay
    (`support`), con un empujón si además el monto es estable. Sin decimales de más: es una señal
    para ordenar y decidir, no una probabilidad."""
    count_factor = min(support, 6) / 6
    score = 0.55 * ratio + 0.45 * count_factor + (0.05 if amount_stable else 0.0)
    return round(min(score, 0.99), 2)


def infer_cadence(days: Sequence[date], *, amount_stable: bool = False) -> Cadence | None:
    """Cadencia de una serie de fechas de cobro, o None si no hay patrón (cargos sueltos).

    Prioriza el día del mes; si no hay, prueba las bandas anual/quincenal/semanal por intervalo.
    """
    unique = sorted(set(days))
    if len(unique) < MIN_CHARGES:
        return None

    # 1. Mensual: la mayoría de los meses con cargo caen en el mismo día. Cuatro condiciones, cada
    #    una para descartar un falso positivo visto en datos reales:
    #      a) al menos 2 meses distintos    — varios cargos de un mismo mes no prueban nada mensual;
    #      b) la mayoría de los MESES encaja — el patrón se repite;
    #      c) la mayoría de los CARGOS encaja — si casi todo el gasto queda fuera del patrón, son
    #         compras sueltas que por azar rozaron el día (recargas de saldo);
    #      d) 3 meses de respaldo, o un encaje perfecto con 2 — dos coincidencias sobre tres meses
    #         es ruido, pero dos cargos que caen los dos en el mismo día ya dicen algo.
    anchor, support = _best_anchor(unique)
    total_months = len(_months(unique))
    aligned = _aligned(unique, anchor)
    months_ratio = support / total_months if total_months else 0.0
    charges_ratio = len(aligned) / len(unique)
    gaps_aligned = _intervals(aligned)
    monthly_rhythm = not gaps_aligned or statistics.median(gaps_aligned) <= MAX_MONTHLY_GAP_DAYS
    if (
        support >= MIN_CHARGES
        and months_ratio >= MIN_MONTHLY_RATIO
        and charges_ratio >= MIN_MONTHLY_RATIO
        and (support >= 3 or months_ratio >= 0.999)
        and monthly_rhythm
    ):
        # Día 29-31: en los meses que no lo tienen, el cobro cae el último día. `BYMONTHDAY=-1` es
        # la lectura útil; con `BYMONTHDAY=31` la regla SALTEA febrero y la renovación se iría al
        # mes siguiente.
        monthday = -1 if anchor >= 29 else anchor
        spec = RecurrenceSpec(freq="monthly", byday=())
        rrule = to_rrule(spec) + f";BYMONTHDAY={monthday}"
        label = describe_rule((rrule,))
        return Cadence(
            kind="monthly",
            anchor_day=anchor,
            support=support,
            confidence=_confidence(min(months_ratio, charges_ratio), support, amount_stable),
            recurrence=(rrule,),
            label=label,
        )

    # 2. Cadencias por intervalo: TODOS los intervalos deben caer en la banda (un solo cargo fuera
    #    de ritmo ya delata que son compras sueltas, no una renovación).
    gaps = _intervals(unique)
    if not gaps:
        return None
    median = statistics.median(gaps)
    for kind, (lo, hi), spec, min_charges in (
        ("yearly", YEARLY_BAND, RecurrenceSpec(freq="yearly"), MIN_CHARGES),
        (
            "biweekly",
            BIWEEKLY_BAND,
            RecurrenceSpec(freq="weekly", interval=2),
            MIN_CHARGES_SHORT_CADENCE,
        ),
        ("weekly", WEEKLY_BAND, RecurrenceSpec(freq="weekly"), MIN_CHARGES_SHORT_CADENCE),
    ):
        if len(unique) >= min_charges and lo <= median <= hi and all(lo <= g <= hi for g in gaps):
            support = len(unique)
            return Cadence(
                kind=kind,
                anchor_day=None,
                support=support,
                confidence=_confidence(1.0, support, amount_stable),
                recurrence=(to_rrule(spec),),
                label=describe([to_rrule(spec)]),
            )
    return None


def describe_rule(recurrence: Sequence[str]) -> str:
    """Texto legible de la regla, con el día de cobro incluido. `describe` del calendario no muestra
    `BYMONTHDAY` (allí la fecha la lleva el evento), pero acá el día ES la respuesta a «¿cuándo se
    renueva?»."""
    if not recurrence:
        return ""
    base = describe(list(recurrence))
    rule = " ".join(str(line) for line in recurrence).upper()
    if "BYMONTHDAY=-1" in rule:
        return f"{base}, el último día del mes"
    match = re.search(r"BYMONTHDAY=(\d+)", rule)
    return f"{base}, el día {int(match.group(1))}" if match else base


def _amount_stats(amounts: Sequence[float]) -> tuple[float, bool]:
    """(monto típico, ¿varía?). La mediana aguanta un cargo atípico mejor que el promedio."""
    typical = float(statistics.median(amounts))
    if typical <= 0:
        return typical, False
    spread = (max(amounts) - min(amounts)) / typical
    return typical, spread > AMOUNT_VARIES_SPREAD


def next_renewal(
    cadence: Cadence, first_charge: date, last_charge: date, *, today: date
) -> date | None:
    """Próxima renovación: la siguiente ocurrencia de la regla DESPUÉS del último cobro, nunca en el
    pasado (si se saltó varias, interesa la que viene)."""
    after = max(last_charge + timedelta(days=1), today)
    upcoming = next_occurrences(first_charge, list(cadence.recurrence), after=after, limit=1)
    return upcoming[0] if upcoming else None


@dataclass
class DetectStats:
    """Resumen de una corrida del detector."""

    providers: int = 0  # grupos proveedor+moneda mirados
    detected: int = 0  # con cadencia reconocida (inferida o declarada)
    declared: int = 0  # de las detectadas, cuántas salen de lo que DECLARA un recibo
    created: int = 0
    updated: int = 0
    refreshed: int = 0  # fijadas por el usuario: solo se les refrescan los hechos (cobros, fecha)
    removed: int = 0  # propuestas viejas que esta corrida ya no reconoce
    skipped_user_owned: int = 0  # fijadas, canceladas o descartadas: no se pisan


#: Confianza de una suscripción que el propio recibo declara («se renueva automáticamente»): alta,
#: pero no 1 (el modelo pudo leer mal); 1.0 queda para lo que carga el dueño.
DECLARED_CONFIDENCE = 0.9
#: Fracción de los cargos de un proveedor que debe ser de UN producto declarado para que ese
#: producto se quede con la clave llana del proveedor. Por debajo, el producto es UNA de las
#: cosas que le pagás a ese proveedor (una membresía entre muchas compras sueltas) y lleva su
#: propia clave, sin arrastrar las compras al monto típico.
PRODUCT_SHARE_FOR_PLAIN_KEY = 0.6
#: Rubros en los que cobrar cada periodo es lo normal. El ritmo solo no alcanza para INFERIR una
#: suscripción: con los extractos del banco cargados, el restaurante de siempre, una transferencia
#: a una persona o los rendimientos de una cuenta también caen «el mismo día cada mes». Eso es un
#: hábito, no un compromiso de pago. No aplica a lo que un recibo declara ni a lo que carga el
#: dueño: ahí alguien ya dijo que se repite.
RECURRING_CATEGORIES = frozenset({"software", "servicios", "entretenimiento", "educacion", "salud"})


def declared_cadence(period: str, anchor: date, *, support: int = 1) -> Cadence:
    """Cadencia a partir de lo que DECLARA un recibo (o escribe el dueño): el periodo y una fecha
    ancla (la próxima renovación si se sabe, si no el último cobro). No hace falta ritmo previo."""
    if period == "monthly":
        monthday = -1 if anchor.day >= 29 else anchor.day
        rrule = to_rrule(RecurrenceSpec(freq="monthly", byday=())) + f";BYMONTHDAY={monthday}"
        return Cadence(
            kind="monthly",
            anchor_day=anchor.day,
            support=support,
            confidence=DECLARED_CONFIDENCE,
            recurrence=(rrule,),
            label=describe_rule((rrule,)),
        )
    specs = {
        "yearly": RecurrenceSpec(freq="yearly"),
        "weekly": RecurrenceSpec(freq="weekly"),
        "biweekly": RecurrenceSpec(freq="weekly", interval=2),
    }
    if period not in specs:
        raise ValueError(f"periodo inválido: {period!r}; válidos: {', '.join(_PERIOD_DAYS)}")
    rrule = to_rrule(specs[period])
    return Cadence(
        kind=period,
        anchor_day=None,
        support=support,
        confidence=DECLARED_CONFIDENCE,
        recurrence=(rrule,),
        label=describe([rrule]),
    )


def period_of(recurrence: Sequence[str]) -> str:
    """El periodo (`monthly` | `yearly` | `weekly` | `biweekly`) de una regla guardada; '' si no
    hay regla. Lo usa el formulario de edición para mostrar lo que hay."""
    rule = " ".join(str(line) for line in recurrence).upper()
    if "FREQ=MONTHLY" in rule:
        return "monthly"
    if "FREQ=YEARLY" in rule:
        return "yearly"
    if "FREQ=WEEKLY" in rule:
        return "biweekly" if "INTERVAL=2" in rule else "weekly"
    return ""


def _charge_rows(conn: Connection, user_id: int) -> list[dict[str, Any]]:
    """Egresos consolidados que pueden formar parte de una suscripción: pagos (un reembolso no es
    una renovación) en los que la plata SALIÓ (`completada`), más los `pendiente` que DECLARAN un
    cobro periódico (un contrato o alta de plan: todavía no hay cargo, pero ya hay suscripción).
    Lo declarado (`product`, `billing_period`, `renews_on`) vive en el `metadata` de las crudas."""
    return [
        dict(r)
        for r in conn.execute(
            text(
                """
                SELECT c.id, c.counterparty, c.counterparty_identity_id, c.amount, c.currency,
                       c.category, c.status, c.occurred_at::date AS charged_on,
                       d.product, d.billing_period, d.renews_on
                FROM mod_finance_consolidated c
                LEFT JOIN LATERAL (
                    SELECT max(NULLIF(t.metadata->>'product', '')) AS product,
                           max(NULLIF(t.metadata->>'billing_period', '')) AS billing_period,
                           max(NULLIF(t.metadata->>'renews_on', '')) AS renews_on
                    FROM mod_finance_transaction_links l
                    JOIN mod_finance_transactions t ON t.id = l.transaction_id
                    WHERE l.consolidated_id = c.id
                ) d ON TRUE
                WHERE c.user_id = :uid AND NOT c.deleted AND c.direction = 'egreso'
                  AND c.kind = 'pago'
                  AND c.counterparty IS NOT NULL AND c.counterparty <> ''
                  AND (c.status = 'completada'
                       OR (c.status = 'pendiente' AND d.billing_period IS NOT NULL
                           AND c.resolution IS NULL))
                ORDER BY c.occurred_at
                """
            ),
            {"uid": user_id},
        )
        .mappings()
        .all()
    ]


def _provider_key(row: dict[str, Any]) -> str:
    """Clave natural del proveedor: la identidad del directorio si la hay (absorbe las variantes de
    nombre ya deduplicadas), si no el nombre normalizado."""
    ident = row.get("counterparty_identity_id")
    if ident is not None:
        return f"ident:{int(ident)}"
    return "name:" + normalize_match(str(row["counterparty"]))


def _product_norm(row: dict[str, Any]) -> str:
    return normalize_match(str(row.get("product") or ""))


def _parse_day(raw: object) -> date | None:
    if isinstance(raw, date):
        return raw
    try:
        return date.fromisoformat(str(raw)[:10]) if raw else None
    except ValueError:
        return None


def _declared_subgroups(
    rows: Sequence[dict[str, Any]],
) -> list[tuple[str, list[dict[str, Any]]]]:
    """Parte los cargos de un proveedor por lo que algún recibo DECLARA periódico. Devuelve
    `(producto normalizado, miembros)`:

    - con producto: los miembros son los cargos de ESE producto (lo declaren o no). Una membresía
      declarada no arrastra el resto de lo que le comprás al mismo proveedor;
    - sin producto (''): el recibo dice «esto se repite» del proveedor en sí, así que los miembros
      son todos sus cargos que no pertenecen a un producto declarado.
    """
    products = sorted({_product_norm(r) for r in rows if r.get("billing_period")})
    named = {p for p in products if p}
    out: list[tuple[str, list[dict[str, Any]]]] = []
    for p in products:
        if p:
            members = [r for r in rows if _product_norm(r) == p]
        else:
            members = [r for r in rows if _product_norm(r) not in named]
        out.append((p, members))
    return out


def _declared_key(
    existing: dict[tuple[str, str], dict[str, Any]],
    key: str,
    currency: str,
    product: str,
    *,
    share: float,
    plain_taken: bool,
) -> str:
    """Clave de una suscripción declarada. Sin producto es la del proveedor. Con producto se
    prefiere la que YA existe (la clave no debe cambiar de un mes a otro); si es nueva, se queda
    con la llana cuando casi todo lo que cobra ese proveedor es ese producto, y si no lleva la
    suya (`<proveedor>|p:<producto>`)."""
    if not product:
        return key
    suffixed = f"{key}|p:{product}"
    if (suffixed, currency) in existing:
        return suffixed
    plain = existing.get((key, currency))
    if plain_taken:
        return suffixed
    if plain is not None:
        same = normalize_match(str(plain.get("product") or "")) in ("", product)
        return key if same and share >= PRODUCT_SHARE_FOR_PLAIN_KEY else suffixed
    return key if share >= PRODUCT_SHARE_FOR_PLAIN_KEY else suffixed


def _load_existing(conn: Connection, user_id: int) -> dict[tuple[str, str], dict[str, Any]]:
    return {
        (str(r["provider_key"]), str(r["currency"])): dict(r)
        for r in conn.execute(
            text(
                "SELECT id, provider_key, currency, product, status, pinned, recurrence, "
                "next_renewal_on FROM mod_finance_subscriptions WHERE user_id = :uid"
            ),
            {"uid": user_id},
        ).mappings()
    }


def _provider_of(rows: Sequence[dict[str, Any]]) -> tuple[str, int | None]:
    # El nombre más largo suele ser el más informativo ("Nubix Holdings" > "Nubix").
    provider = max((str(r["counterparty"]) for r in rows), key=len)
    identity = next(
        (r["counterparty_identity_id"] for r in rows if r["counterparty_identity_id"]), None
    )
    return provider, int(identity) if identity is not None else None


def detect(conn: Connection, user_id: int, *, today: date | None = None) -> DetectStats:
    """Recorre el historial de cargos y propone/actualiza suscripciones. Idempotente: reconoce por
    `(provider_key, currency)`. Dos caminos:

    - **declarada**: algún recibo dice que el cobro se repite (`billing_period`). Nace del PRIMER
      recibo, con el periodo y la renovación que declara, sin esperar a que haya ritmo;
    - **inferida**: dos o más cargos con cadencia (`infer_cadence`), sobre lo que no reclamó una
      declarada.

    Lo que el dueño tocó manda: una `descartada` o `cancelada` no se vuelve a proponer, y a una
    fijada (`pinned`) solo se le refrescan los HECHOS (cobros vistos, próxima renovación), nunca
    el nombre, el monto, la regla ni el estado.
    """
    today = today or local_today()
    stats = DetectStats()

    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in _charge_rows(conn, user_id):
        groups.setdefault((_provider_key(row), str(row["currency"])), []).append(row)
    existing = _load_existing(conn, user_id)
    seen: set[tuple[str, str]] = set()  # lo que ESTA corrida reconoció como suscripción

    for (key, currency), rows in sorted(groups.items()):
        paid = [r for r in rows if r["status"] == "completada"]
        subgroups = _declared_subgroups(rows)
        if not subgroups and len(paid) < MIN_CHARGES:
            continue
        stats.providers += 1
        plain_taken = False
        claimed: set[int] = set()
        for product, members in subgroups:
            sub_key = _declared_key(
                existing,
                key,
                currency,
                product,
                share=len(members) / len(rows),
                plain_taken=plain_taken,
            )
            plain_taken = plain_taken or sub_key == key
            claimed.update(int(r["id"]) for r in members)
            _store_declared(conn, user_id, stats, existing, sub_key, currency, members, today, seen)
        if plain_taken:
            continue
        rest = [r for r in paid if int(r["id"]) not in claimed]
        if len(rest) >= MIN_CHARGES:
            _store_inferred(conn, user_id, stats, existing, key, currency, rest, today, seen)

    stats.removed = _drop_stale_proposals(conn, user_id, existing, seen)
    stats.updated += _roll_renewals(conn, user_id, today)
    _log.info(
        "finance.subscriptions.detect",
        user_id=user_id,
        providers=stats.providers,
        detected=stats.detected,
        declared=stats.declared,
        created=stats.created,
        updated=stats.updated,
        refreshed=stats.refreshed,
        removed=stats.removed,
    )
    return stats


def _main_category(rows: Sequence[dict[str, Any]]) -> str:
    """El rubro de la mayoría de los cargos (el más frecuente)."""
    counts = Counter(str(r.get("category") or "otros") for r in rows)
    return counts.most_common(1)[0][0]


def _drop_stale_proposals(
    conn: Connection,
    user_id: int,
    existing: dict[tuple[str, str], dict[str, Any]],
    seen: set[tuple[str, str]],
) -> int:
    """Borra las PROPUESTAS del detector que esta corrida ya no reconoce: los cargos cambiaron de
    proveedor al deduplicarse, se re-leyeron con otro producto, o dejaron de calificar. El detector
    recalcula todo cada vez, así que una fila que no produjo es un resto viejo (antes quedaba para
    siempre, duplicando a la nueva). Nunca toca lo del dueño: fijadas, canceladas, descartadas."""
    gone = [
        int(row["id"])
        for key, row in existing.items()
        if key not in seen and not row["pinned"] and row["status"] in ("activa", "sin_cobros")
    ]
    if gone:
        conn.execute(
            text("DELETE FROM mod_finance_subscriptions WHERE user_id = :uid AND id = ANY(:ids)"),
            {"uid": user_id, "ids": gone},
        )
    return len(gone)


def _user_owned(
    conn: Connection,
    stats: DetectStats,
    row: dict[str, Any] | None,
    *,
    first: date | None,
    last: date | None,
    recurrence: Sequence[str],
    charge_ids: Sequence[int],
    today: date,
) -> bool:
    """True si la suscripción es del dueño y el detector no debe escribirla. A una fijada y viva
    le refresca los hechos; una descartada o cancelada queda como está."""
    if row is None:
        return False
    if row["status"] in ("descartada", "cancelada"):
        stats.skipped_user_owned += 1
        return True
    if not row["pinned"]:
        return False
    stats.skipped_user_owned += 1
    stats.refreshed += 1
    rule = [str(x) for x in (row["recurrence"] or [])] or list(recurrence)
    renewal = row["next_renewal_on"]
    # La fecha que puso el dueño vale mientras siga adelante del último cobro; cuando ya se
    # cobró (o pasó), toca la siguiente de la regla.
    if rule and (renewal is None or renewal < today or (last is not None and renewal <= last)):
        start = first or last or today
        after = max(last + timedelta(days=1), today) if last is not None else today
        upcoming = next_occurrences(start, rule, after=after, limit=1)
        renewal = upcoming[0] if upcoming else renewal
    conn.execute(
        text(
            "UPDATE mod_finance_subscriptions SET first_charge_on = :first, "
            "last_charge_on = :last, charges = :n, next_renewal_on = :renewal, "
            "updated_at = NOW() WHERE id = :id"
        ),
        {
            "first": first,
            "last": last,
            "n": len(charge_ids),
            "renewal": renewal,
            "id": int(row["id"]),
        },
    )
    _replace_charges(conn, int(row["id"]), charge_ids)
    return True


def _store_inferred(
    conn: Connection,
    user_id: int,
    stats: DetectStats,
    existing: dict[tuple[str, str], dict[str, Any]],
    key: str,
    currency: str,
    rows: Sequence[dict[str, Any]],
    today: date,
    seen: set[tuple[str, str]],
) -> None:
    days = [r["charged_on"] for r in rows]
    typical, varies = _amount_stats([float(r["amount"]) for r in rows])
    cadence = infer_cadence(days, amount_stable=not varies)
    first, last = min(days), max(days)
    charge_ids = [int(r["id"]) for r in rows]
    if _user_owned(
        conn,
        stats,
        existing.get((key, currency)),
        first=first,
        last=last,
        recurrence=cadence.recurrence if cadence else (),
        charge_ids=charge_ids,
        today=today,
    ):
        return
    if cadence is None or cadence.confidence < MIN_CONFIDENCE:
        return
    if _main_category(rows) not in RECURRING_CATEGORIES:
        return  # hay ritmo, pero es un hábito (el restaurante de siempre), no una suscripción
    seen.add((key, currency))
    stats.detected += 1
    provider, identity = _provider_of(rows)
    stale = (today - last).days > STALE_PERIODS * cadence.period_days
    evidence = (
        f"{len(rows)} cargos entre {first.isoformat()} y {last.isoformat()}; {cadence.label}"
        + ("; el monto varía (cobra por uso)" if varies else "")
    )
    created = _upsert(
        conn,
        user_id,
        key=key,
        currency=currency,
        provider=provider,
        product="",
        source="inferida",
        identity_id=identity,
        typical=typical,
        varies=varies,
        cadence=cadence,
        first=first,
        last=last,
        renewal=next_renewal(cadence, first, last, today=today),
        status="sin_cobros" if stale else "activa",
        evidence=evidence,
        charge_ids=charge_ids,
    )
    stats.created += created
    stats.updated += not created


def _store_declared(
    conn: Connection,
    user_id: int,
    stats: DetectStats,
    existing: dict[tuple[str, str], dict[str, Any]],
    key: str,
    currency: str,
    members: Sequence[dict[str, Any]],
    today: date,
    seen: set[tuple[str, str]],
) -> None:
    """Suscripción que un recibo declara. Los `completada` son sus cobros; un `pendiente` declarado
    (contrato, alta de plan) aporta el periodo y el monto aunque todavía no haya cargo."""
    seen.add((key, currency))
    declared = [r for r in members if r.get("billing_period")]
    newest = max(declared, key=lambda r: r["charged_on"])
    paid = [r for r in members if r["status"] == "completada"]
    days = [r["charged_on"] for r in paid]
    first, last = (min(days), max(days)) if days else (None, None)
    declared_renewal = _parse_day(newest.get("renews_on"))
    anchor = declared_renewal or last or newest["charged_on"]
    amounts = [float(r["amount"]) for r in (paid or declared)]
    typical, varies = _amount_stats(amounts)
    # Con historial, el ritmo observado afina el día de cobro; si no coincide con lo declarado
    # (o no hay historial), manda lo que dice el recibo.
    observed = infer_cadence(days, amount_stable=not varies) if len(days) >= MIN_CHARGES else None
    period = str(newest["billing_period"])
    if observed is not None and observed.kind == period and declared_renewal is None:
        cadence = observed
    else:
        cadence = declared_cadence(period, anchor, support=max(len(days), 1))
    charge_ids = [int(r["id"]) for r in paid]
    if _user_owned(
        conn,
        stats,
        existing.get((key, currency)),
        first=first,
        last=last,
        recurrence=cadence.recurrence,
        charge_ids=charge_ids,
        today=today,
    ):
        return
    stats.detected += 1
    stats.declared += 1
    after = max(last + timedelta(days=1), today) if last is not None else today
    if declared_renewal is not None and declared_renewal >= after:
        renewal: date | None = declared_renewal
    else:
        upcoming = next_occurrences(
            first or newest["charged_on"], list(cadence.recurrence), after=after, limit=1
        )
        renewal = upcoming[0] if upcoming else None
    last_sign = last or newest["charged_on"]  # el último cobro o, sin cobros, el recibo
    stale = (today - last_sign).days > STALE_PERIODS * cadence.period_days
    provider, identity = _provider_of(members)
    product = next((str(r["product"]) for r in reversed(declared) if r.get("product")), "")
    evidence = f"el recibo del {newest['charged_on'].isoformat()} lo declara: {cadence.label}" + (
        f"; {len(paid)} cobros vistos" if len(paid) > 1 else ""
    )
    created = _upsert(
        conn,
        user_id,
        key=key,
        currency=currency,
        provider=provider,
        product=product,
        source="declarada",
        identity_id=identity,
        typical=typical,
        varies=varies,
        cadence=cadence,
        first=first,
        last=last,
        renewal=renewal,
        status="sin_cobros" if stale else "activa",
        evidence=evidence,
        charge_ids=charge_ids,
    )
    stats.created += created
    stats.updated += not created


def _roll_renewals(conn: Connection, user_id: int, today: date) -> int:
    """Una renovación ya pasada se corre a la siguiente de la regla: `next_renewal_on` responde
    «¿cuándo me vuelven a cobrar?», nunca queda en el pasado. Cubre las que el recorrido no visita
    (las cargadas a mano sin cobros vistos). Que no llegue el cobro lo dice `sin_cobros`."""
    rows = conn.execute(
        text(
            "SELECT id, recurrence, next_renewal_on FROM mod_finance_subscriptions "
            "WHERE user_id = :uid AND status IN ('activa', 'sin_cobros') "
            "AND next_renewal_on < :today AND cardinality(recurrence) > 0"
        ),
        {"uid": user_id, "today": today},
    ).all()
    moved = 0
    for sub_id, recurrence, renewal in rows:
        upcoming = next_occurrences(renewal, [str(x) for x in recurrence], after=today, limit=1)
        if not upcoming:
            continue
        conn.execute(
            text(
                "UPDATE mod_finance_subscriptions SET next_renewal_on = :d, updated_at = NOW() "
                "WHERE id = :id"
            ),
            {"d": upcoming[0], "id": int(sub_id)},
        )
        moved += 1
    return moved


def _replace_charges(conn: Connection, sub_id: int, charge_ids: Sequence[int]) -> None:
    """La evidencia se reemplaza entera: si un cargo dejó de pertenecer (se consolidó distinto), no
    queda colgado. El UNIQUE(consolidated_id) impide que dos suscripciones se peleen un cargo."""
    conn.execute(
        text("DELETE FROM mod_finance_subscription_charges WHERE subscription_id = :sid"),
        {"sid": sub_id},
    )
    for cid in charge_ids:
        conn.execute(
            text(
                "INSERT INTO mod_finance_subscription_charges (subscription_id, consolidated_id) "
                "VALUES (:sid, :cid) ON CONFLICT (consolidated_id) DO NOTHING"
            ),
            {"sid": sub_id, "cid": cid},
        )


def _upsert(
    conn: Connection,
    user_id: int,
    *,
    key: str,
    currency: str,
    provider: str,
    product: str,
    source: str,
    identity_id: int | None,
    typical: float,
    varies: bool,
    cadence: Cadence,
    first: date | None,
    last: date | None,
    renewal: date | None,
    status: str,
    evidence: str,
    charge_ids: Sequence[int],
) -> bool:
    """Inserta o actualiza la suscripción y reemplaza sus cargos de evidencia. True si la creó.
    `product` solo pisa cuando trae algo: un mes sin el nombre no borra el que ya se sabía."""
    row = conn.execute(
        text(
            """
            INSERT INTO mod_finance_subscriptions
              (user_id, provider, product, provider_identity_id, provider_key, currency,
               amount_typical, amount_varies, recurrence, first_charge_on, last_charge_on,
               next_renewal_on, status, source, confidence, charges, evidence)
            VALUES (:uid, :provider, :product, :ident, :key, :cur, :amount, :varies,
                    CAST(:rec AS TEXT[]), :first, :last, :renewal, :status, :source, :conf,
                    :charges, :evidence)
            ON CONFLICT (user_id, provider_key, currency) DO UPDATE SET
              provider = EXCLUDED.provider,
              product = CASE WHEN EXCLUDED.product <> '' THEN EXCLUDED.product
                             ELSE mod_finance_subscriptions.product END,
              source = EXCLUDED.source,
              provider_identity_id = EXCLUDED.provider_identity_id,
              amount_typical = EXCLUDED.amount_typical,
              amount_varies = EXCLUDED.amount_varies,
              recurrence = EXCLUDED.recurrence,
              first_charge_on = EXCLUDED.first_charge_on,
              last_charge_on = EXCLUDED.last_charge_on,
              next_renewal_on = EXCLUDED.next_renewal_on,
              -- Una cancelación declarada manda sobre lo que digan los cargos.
              status = CASE WHEN mod_finance_subscriptions.status = 'cancelada' THEN 'cancelada'
                            ELSE EXCLUDED.status END,
              confidence = EXCLUDED.confidence,
              charges = EXCLUDED.charges,
              evidence = EXCLUDED.evidence,
              updated_at = NOW()
            RETURNING id, (xmax = 0) AS inserted
            """
        ),
        {
            "uid": user_id,
            "provider": provider,
            "product": product,
            "source": source,
            "ident": identity_id,
            "key": key,
            "cur": currency,
            "amount": typical,
            "varies": varies,
            "rec": list(cadence.recurrence),
            "first": first,
            "last": last,
            "renewal": renewal,
            "status": status,
            "conf": cadence.confidence,
            "charges": len(charge_ids),
            "evidence": evidence,
        },
    ).one()
    _replace_charges(conn, int(row[0]), charge_ids)
    return bool(row[1])


def list_subscriptions(
    conn: Connection,
    user_id: int,
    *,
    include_inactive: bool = False,
    limit: int = 100,
    only_id: int | None = None,
) -> list[dict[str, Any]]:
    """Suscripciones ordenadas por la próxima renovación (lo que se viene primero). Por default
    oculta las canceladas y descartadas. `only_id` trae una sola (ver `get_subscription`)."""
    rows = (
        conn.execute(
            text(
                """
                SELECT s.id, s.provider, s.product, s.provider_identity_id, s.currency,
                       s.amount_typical, s.amount_varies, s.recurrence, s.first_charge_on,
                       s.last_charge_on, s.next_renewal_on, s.status, s.source, s.confidence,
                       s.charges, s.evidence, s.notes, s.pinned,
                       (s.next_renewal_on - CURRENT_DATE) AS days_until
                FROM mod_finance_subscriptions s
                WHERE s.user_id = :uid
                  AND (:all OR s.status IN ('activa', 'sin_cobros'))
                  AND (CAST(:id AS BIGINT) IS NULL OR s.id = :id)
                ORDER BY s.next_renewal_on NULLS LAST, s.provider
                LIMIT :limit
                """
            ),
            {"uid": user_id, "all": include_inactive, "limit": limit, "id": only_id},
        )
        .mappings()
        .all()
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        d["amount_typical"] = (
            float(d["amount_typical"]) if d["amount_typical"] is not None else None
        )
        d["recurrence"] = list(d["recurrence"] or [])
        d["cadence_human"] = describe_rule(d["recurrence"])
        d["period"] = period_of(d["recurrence"])
        # Cómo la conoce el dueño: el producto si se sabe (la app, el plan), si no quien cobra.
        d["name"] = d["product"] or d["provider"]
        d["days_until"] = int(d["days_until"]) if d["days_until"] is not None else None
        out.append(d)
    return out


def get_subscription(conn: Connection, user_id: int, subscription_id: int) -> dict[str, Any] | None:
    """Una suscripción con la misma forma que la lista (incluye canceladas y descartadas)."""
    rows = list_subscriptions(
        conn, user_id, include_inactive=True, limit=1, only_id=subscription_id
    )
    return rows[0] if rows else None


#: Estados que el dueño puede poner a mano.
USER_STATUSES: tuple[str, ...] = ("activa", "cancelada", "descartada")


def create_manual(
    conn: Connection,
    user_id: int,
    *,
    name: str,
    amount: float,
    currency: str,
    period: str,
    next_renewal_on: date,
    provider: str = "",
    notes: str = "",
) -> dict[str, Any]:
    """Alta a mano de una suscripción que el detector no ve (se paga por un medio que memex no
    lee, o todavía no hubo cobro). `name` es como la conoce el dueño; `provider`, quién cobra
    (default: el mismo nombre). Queda fijada: el detector solo le refresca los cobros que
    encuentre de ese proveedor. `ValueError` si los datos no sirven o ya existe una de ese
    proveedor en esa moneda."""
    name, provider = name.strip(), provider.strip()
    currency = currency.strip().upper()
    if not name:
        raise ValueError("falta el nombre de la suscripción")
    if amount <= 0:
        raise ValueError("el monto debe ser mayor que cero")
    if not currency:
        raise ValueError("falta la moneda")
    cadence = declared_cadence(period, next_renewal_on)
    who = provider or name
    # Misma clave que usaría el detector para ese proveedor, así sus cobros se le cuelgan solos:
    # la identidad del directorio si algún cargo suyo ya la resolvió, si no el nombre.
    ident = conn.execute(
        text(
            "SELECT counterparty_identity_id FROM mod_finance_consolidated "
            "WHERE user_id = :uid AND NOT deleted AND lower(counterparty) = lower(:who) "
            "AND counterparty_identity_id IS NOT NULL ORDER BY occurred_at DESC LIMIT 1"
        ),
        {"uid": user_id, "who": who},
    ).scalar()
    key = f"ident:{int(ident)}" if ident is not None else "name:" + normalize_match(who)
    row = conn.execute(
        text(
            """
            INSERT INTO mod_finance_subscriptions
              (user_id, provider, product, provider_identity_id, provider_key, currency,
               amount_typical, recurrence, next_renewal_on, status, source, confidence,
               evidence, notes, pinned)
            VALUES (:uid, :provider, :product, :ident, :key, :cur, :amount, CAST(:rec AS TEXT[]),
                    :renewal, 'activa', 'manual', 1.0, 'cargada a mano', :notes, TRUE)
            ON CONFLICT (user_id, provider_key, currency) DO NOTHING
            RETURNING id
            """
        ),
        {
            "uid": user_id,
            "provider": who,
            "product": name if name != who else "",
            "ident": int(ident) if ident is not None else None,
            "key": key,
            "cur": currency,
            "amount": amount,
            "rec": list(cadence.recurrence),
            "renewal": next_renewal_on,
            "notes": notes.strip(),
        },
    ).first()
    if row is None:
        raise ValueError(
            f"ya hay una suscripción de «{who}» en {currency}: corregí esa en vez de crear otra"
        )
    _log.info("finance.subscriptions.created_manual", user_id=user_id, subscription_id=int(row[0]))
    created = get_subscription(conn, user_id, int(row[0]))
    assert created is not None
    return created


def update_subscription(
    conn: Connection,
    user_id: int,
    subscription_id: int,
    *,
    name: str | None = None,
    amount: float | None = None,
    period: str | None = None,
    next_renewal_on: date | None = None,
    status: str | None = None,
    notes: str | None = None,
) -> dict[str, Any] | None:
    """Corrige una suscripción a mano y la FIJA (el detector deja de pisarla; le sigue refrescando
    los cobros). Solo cambia lo que se pasa. `period` rehace la regla anclada en la renovación
    (la nueva si viene, si no la que tenía, si no el último cobro). None si no existe;
    `ValueError` si un valor no sirve."""
    current = get_subscription(conn, user_id, subscription_id)
    if current is None:
        return None
    sets = ["pinned = TRUE", "updated_at = NOW()"]
    params: dict[str, Any] = {"id": subscription_id, "uid": user_id}
    if name is not None:
        if not name.strip():
            raise ValueError("el nombre no puede quedar vacío")
        sets.append("product = :product")
        params["product"] = name.strip() if name.strip() != current["provider"] else ""
    if amount is not None:
        if amount <= 0:
            raise ValueError("el monto debe ser mayor que cero")
        sets += ["amount_typical = :amount", "amount_varies = FALSE"]
        params["amount"] = amount
    if status is not None:
        if status not in USER_STATUSES:
            raise ValueError(f"estado inválido: {status!r}; válidos: {', '.join(USER_STATUSES)}")
        sets.append("status = :status")
        params["status"] = status
    if notes is not None:
        sets.append("notes = :notes")
        params["notes"] = notes.strip()
    if next_renewal_on is not None:
        sets.append("next_renewal_on = :renewal")
        params["renewal"] = next_renewal_on
    new_period = period or current["period"]
    if new_period and (period is not None or next_renewal_on is not None):
        anchor = next_renewal_on or current["next_renewal_on"] or current["last_charge_on"]
        if anchor is None:
            raise ValueError("para fijar el periodo hace falta la fecha de la próxima renovación")
        cadence = declared_cadence(new_period, anchor)
        sets.append("recurrence = CAST(:rec AS TEXT[])")
        params["rec"] = list(cadence.recurrence)
    conn.execute(
        text(
            f"UPDATE mod_finance_subscriptions SET {', '.join(sets)} "
            "WHERE id = :id AND user_id = :uid"
        ),
        params,
    )
    _log.info(
        "finance.subscriptions.updated",
        user_id=user_id,
        subscription_id=subscription_id,
        fields=sorted(k for k in params if k not in ("id", "uid")),
    )
    return get_subscription(conn, user_id, subscription_id)


def monthly_commitment(conn: Connection, user_id: int) -> list[dict[str, Any]]:
    """Cuánto compromete al mes cada moneda: el costo de las suscripciones activas normalizado a
    un mes (lo anual se divide por 12, lo semanal se multiplica por ~4,33). No convierte monedas:
    mezclar USD y COP con una tasa aproximada daría un número que parece exacto y no lo es."""
    subs = list_subscriptions(conn, user_id, limit=1000)
    per_currency: dict[str, dict[str, Any]] = {}
    for s in subs:
        if s["status"] != "activa" or s["amount_typical"] is None or not s["recurrence"]:
            continue
        rule = " ".join(s["recurrence"]).upper()
        if "FREQ=MONTHLY" in rule:
            factor = 1.0
        elif "FREQ=YEARLY" in rule:
            factor = 1 / 12
        elif "FREQ=WEEKLY" in rule:
            factor = 52 / 12 / (2 if "INTERVAL=2" in rule else 1)
        else:
            continue
        slot = per_currency.setdefault(
            s["currency"], {"currency": s["currency"], "monthly": 0.0, "subscriptions": 0}
        )
        slot["monthly"] += s["amount_typical"] * factor
        slot["subscriptions"] += 1
    for slot in per_currency.values():
        slot["monthly"] = round(slot["monthly"], 2)
    return sorted(per_currency.values(), key=lambda s: -s["monthly"])


def set_status(
    conn: Connection, user_id: int, subscription_id: int, status: str
) -> dict[str, Any] | None:
    """Cambia el estado a mano (cancelada / descartada / activa) y lo FIJA: el detector deja de
    pisarlo. Devuelve la fila o None si no existe."""
    row = conn.execute(
        text(
            "UPDATE mod_finance_subscriptions SET status = :st, pinned = TRUE, updated_at = NOW() "
            "WHERE id = :id AND user_id = :uid RETURNING id, provider, status"
        ),
        {"st": status, "id": subscription_id, "uid": user_id},
    ).first()
    return None if row is None else {"id": int(row[0]), "provider": row[1], "status": row[2]}

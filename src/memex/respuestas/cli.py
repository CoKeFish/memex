"""memex-respuestas — mensajes que piden respuesta, con borrador.

python -m memex.respuestas.cli run [--dias 14] [--limite 40] [--rehacer]
python -m memex.respuestas.cli candidatos [--dias 14]     # sin modelo: qué entraría
python -m memex.respuestas.cli list                       # las pendientes con su borrador
python -m memex.respuestas.cli borradores                 # dejar los borradores en Gmail
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import UTC, datetime, timedelta

from memex.db import connection
from memex.respuestas import service


def _say(s: str) -> None:
    sys.stdout.write(s + "\n")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="memex-respuestas", description=__doc__)
    p.add_argument("--user", type=int, default=1)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="Evalúa lo nuevo (llama al modelo) y cierra lo ya respondido.")
    r.add_argument("--dias", type=int, default=service.DIAS)
    r.add_argument("--limite", type=int, default=service.MAX_POR_CORRIDA)
    r.add_argument(
        "--rehacer",
        action="store_true",
        help="Vuelve a juzgar lo de la ventana (no toca lo marcado a mano ni lo ya respondido).",
    )
    c = sub.add_parser("candidatos", help="Lo que entraría a evaluación, sin llamar al modelo.")
    c.add_argument("--dias", type=int, default=service.DIAS)
    sub.add_parser("list", help="Las pendientes, con lo que piden y el borrador.")
    sub.add_parser("borradores", help="Deja en Gmail los borradores que faltan.")
    a = p.parse_args(argv)

    if a.cmd == "run":
        st = asyncio.run(service.run(a.user, dias=a.dias, limite=a.limite, rehacer=a.rehacer))
        _say(
            f"candidatos {st.candidatos} · ya respondidas {st.ya_respondidas} · juzgadas "
            f"{st.juzgadas} (por responder {st.pendientes}, no piden {st.no_requiere}) · "
            f"cerradas {st.cerradas} · errores {st.errores} · {st.llamadas} llamadas "
            f"USD {st.costo_usd:.4f}"
        )
        return 0
    if a.cmd == "candidatos":
        now = datetime.now(UTC)
        desde = now - timedelta(days=a.dias)
        with connection() as conn:
            persona = service.cargar_persona(conn, a.user, desde)
            cands = service.candidatos(conn, a.user, persona, desde=desde, ahora=now)
            _say(f"persona: correos={sorted(persona.correos)} nombres={sorted(persona.nombres)}")
            for k in cands:
                ya = service.respuesta_de(conn, a.user, k)
                p_ = k.payload
                de = (p_.get("from") or {}).get("email") or (p_.get("sender") or {}).get(
                    "display_name"
                )
                donde = p_.get("subject") or p_.get("chat_title") or ""
                _say(
                    f"[{k.inbox_id}] {k.occurred_at:%m-%d %H:%M} {k.canal}/{k.via}"
                    f"{' (YA RESPONDIDO)' if ya else ''}{f' +{len(k.cubre)}' if k.cubre else ''}"
                    f" {de} | {str(donde)[:70]}"
                )
            _say(f"{len(cands)} candidatos")
        return 0
    if a.cmd == "list":
        with connection() as conn:
            for x in service.pendientes(conn, a.user):
                plazo = f" · antes del {x['plazo']}" if x["plazo"] else ""
                _say(f"\n#{x['id']} [{x['urgencia']}] {x['de']} ({x['via']}) — {x['donde']}")
                _say(f"  Pide: {x['pide']}{plazo}")
                _say("  Borrador:\n    " + x["borrador"].replace("\n", "\n    "))
        return 0
    if a.cmd == "borradores":
        from memex.respuestas.borradores import dejar_en_gmail

        n = dejar_en_gmail(a.user)
        _say(f"{n} borradores en Gmail")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

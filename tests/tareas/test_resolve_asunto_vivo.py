"""A qué asunto se cuelga una tarea nueva por el NOMBRE que da el modelo: solo a uno vivo, y nunca
si es un aviso de seguridad (2026-09-30: dos avisos de seguridad del proveedor de correo salieron
en el resumen bajo un programa de ese proveedor cerrado hacía semanas)."""

from __future__ import annotations

from sqlalchemy import text

from memex.db import connection
from memex.modules.tareas.extract import resolve_asunto_for
from tests.tareas.test_extract import _asunto, _inbox, _source


def _cerrar(asunto_id: int) -> None:
    with connection() as c:
        c.execute(
            text("UPDATE mod_asuntos SET status = 'cerrado', closed_at = NOW() WHERE id = :a"),
            {"a": asunto_id},
        )


def test_el_nombre_solo_cuelga_de_un_asunto_vivo() -> None:
    src = _source()
    m = _inbox(src)
    vivo = _asunto("Programa de nube LatAm")
    cerrado = _asunto("Programa de nube LatAm 2025")
    _cerrar(cerrado)
    with connection() as c:
        assert resolve_asunto_for(c, 1, [m], "Programa de nube LatAm") == vivo
        assert resolve_asunto_for(c, 1, [m], "Programa de nube LatAm 2025") is None


def test_un_aviso_de_seguridad_no_se_cuelga_por_el_nombre() -> None:
    src = _source()
    m = _inbox(src)
    vivo = _asunto("Programa de nube LatAm")
    with connection() as c:
        assert resolve_asunto_for(c, 1, [m], "Programa de nube LatAm", category="otro") == vivo
        hinted = resolve_asunto_for(c, 1, [m], "Programa de nube LatAm", category="seguridad")
        assert hinted is None
        # con evidencia PROPIA del mensaje sí (el asignador ya decidió que ese correo es del asunto)
        c.execute(
            text(
                "INSERT INTO mod_asuntos_evidence "
                "(user_id, asunto_id, inbox_id, method, confidence) VALUES (1, :a, :i, 'llm', 0.9)"
            ),
            {"a": vivo, "i": m},
        )
        assert resolve_asunto_for(c, 1, [m], "", category="seguridad") == vivo

"""Vecinos por significado de identidades (`identidades.vecinos`): tercera fuente de candidatos
de merge, solo organizaciones y productos, dentro de su clase y su padre; nunca funde: encola para
el juez. Sin embedder, nada."""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from memex.db import connection
from memex.modules.identidades import vecinos
from memex.semantic.embedder import FixedEmbedder, use_embedder


def _mk(kind: str, name: str, *, parent: int | None = None, notes: str = "") -> int:
    with connection() as c:
        return int(
            c.execute(
                text(
                    "INSERT INTO mod_identidades (user_id, kind, display_name, parent_identity_id, "
                    "notes) VALUES (1, :k, :n, :p, :o) RETURNING id"
                ),
                {"k": kind, "n": name, "p": parent, "o": notes},
            ).scalar_one()
        )


class _ByName(FixedEmbedder):
    """Reconoce la ficha por el nombre («Nombre: <x>…»); lo demás, un eje propio y lejano."""

    def embed(self, texts: Any) -> list[list[float]]:
        self.calls += 1
        out: list[list[float]] = []
        for t in texts:
            low = t.lower()
            vec = next((v for k, v in self.vectors.items() if low.startswith(f"nombre: {k}")), None)
            if vec is None:
                vec = [0.0] * self.dim
                vec[4 + hash(low) % (self.dim - 4)] = 1.0
            out.append(list(vec))
        return out


def _emb() -> FixedEmbedder:
    pad = [0.0] * 6
    return _ByName(
        {
            "biblioteca central": [1.0, 0.0, 0.0, 0.0, *pad],
            "biblioteca mayor": [0.95, 0.3, 0.0, 0.0, *pad],  # ≈0,95 con la anterior
            "centro de servicios": [0.0, 0.0, 1.0, 0.0, *pad],
            "juan pérez": [0.0, 0.0, 0.0, 1.0, *pad],
            "juan perez": [0.0, 0.0, 0.0, 1.0, *pad],
        },
        dim=10,
    )


def _candidates(a: int, b: int) -> list[tuple[str, float]]:
    with connection() as c:
        return [
            (str(r[0]), float(r[1]))
            for r in c.execute(
                text(
                    "SELECT reason, score FROM mod_identidades_merge_candidates "
                    "WHERE identity_a_id = :a AND identity_b_id = :b"
                ),
                {"a": min(a, b), "b": max(a, b)},
            ).all()
        ]


def test_ficha_text_and_scope_same_kind_same_parent(conn: Any) -> None:
    uni = _mk("organizacion", "Universidad")
    inst = _mk("organizacion", "Instituto")
    bg_uni = _mk("organizacion", "Biblioteca Central", parent=uni, notes="Préstamos y salas")
    bj_uni = _mk("organizacion", "Biblioteca Mayor", parent=uni)
    bg_inst = _mk("organizacion", "Biblioteca Central", parent=inst)  # otra, de otro padre
    cs = _mk("organizacion", "Centro de servicios", parent=uni)
    with connection() as c:
        c.execute(
            text(
                "INSERT INTO mod_identidades_identifiers (user_id, identity_id, kind, platform, "
                "value, value_norm) VALUES (1, :i, 'domain', 'domain', 'biblio.example.edu', "
                "'biblio.example.edu')"
            ),
            {"i": bg_uni},
        )
        [f] = vecinos.load_fichas(c, 1, ids=[bg_uni])
    assert f.text() == (
        "Nombre: Biblioteca Central. Tipo: organización. Identificadores: biblio.example.edu. "
        "Notas: Préstamos y salas"
    )
    with use_embedder(_emb()), connection() as c:
        found = vecinos.semantic_candidates(c, 1, bg_uni)
        # la del mismo padre y nombre casi igual sí; la homónima de OTRO padre no compite
        assert [i for i, _ in found] == [bj_uni]
        assert found[0][1] > 0.9
        assert vecinos.semantic_candidates(c, 1, bg_inst) == []
        assert vecinos.semantic_candidates(c, 1, cs) == []  # lejos de todo
        # encolar para el juez: una fila con razón `semantic`, idempotente
        assert vecinos.propose_for(c, 1, bg_uni) == 1
        assert vecinos.propose_for(c, 1, bg_uni) == 1
    assert [r for r, _ in _candidates(bg_uni, bj_uni)] == ["semantic"]
    assert _candidates(bg_uni, bg_inst) == []
    with use_embedder(None), connection() as c:
        assert vecinos.semantic_candidates(c, 1, bg_uni) == []


def test_sweep_pairs_orgs_and_products_but_never_people(conn: Any) -> None:
    uni = _mk("organizacion", "Universidad")
    a = _mk("organizacion", "Biblioteca Central", parent=uni)
    b = _mk("organizacion", "Biblioteca Mayor", parent=uni)
    p1 = _mk("persona", "Juan Pérez")
    p2 = _mk("persona", "Juan Perez")
    with use_embedder(_emb()), connection() as c:
        stats = vecinos.sweep(c, 1)
    assert stats["pares"] == 1 and stats["identidades"] == 3  # las dos personas no entran
    assert [r for r, _ in _candidates(a, b)] == ["semantic"]
    assert _candidates(p1, p2) == []

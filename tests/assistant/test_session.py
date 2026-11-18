from __future__ import annotations

from memex.assistant.session import SessionStore, parse_confirmation


def test_parse_confirmation_short_messages_only() -> None:
    assert parse_confirmation("sí") == "yes"
    assert parse_confirmation("Si!") == "yes"
    assert parse_confirmation("dale") == "yes"
    assert parse_confirmation("ok, confirmo") == "yes"
    assert parse_confirmation("no") == "no"
    assert parse_confirmation("Cancelar.") == "no"
    assert parse_confirmation("sí, pero cambiá el monto") is None
    assert parse_confirmation("¿cuánto gasté?") is None
    assert parse_confirmation("") is None


def test_session_history_is_not_capped_and_isolated_per_chat() -> None:
    store = SessionStore(keep_turns=2, compact_at_turns=4)
    a = store.get(1)
    for i in range(6):
        a.add("usuario", f"m{i}")
        a.add("asistente", f"r{i}")
    # Nada se cae solo: la conversación dura hasta que se abre otra o se compacta.
    assert [t for r, t in a.snapshot() if r == "usuario"] == [f"m{i}" for i in range(6)]
    assert a.necesita_compactar()
    viejos, recientes = a.para_compactar()
    assert [m.texto for m in viejos if m.rol == "usuario"] == ["m0", "m1", "m2", "m3"]
    a.compactar("lo de antes", recientes, viejos)
    assert a.snapshot()[0][1].endswith("lo de antes")
    assert [t for r, t in a.snapshot()[1:] if r == "usuario"] == ["m4", "m5"]
    assert not a.necesita_compactar()

    assert a.deshacer() == "m5" and a.turnos == 1
    a.nueva()
    assert a.snapshot() == [] and a.deshacer() is None

    assert store.get(1) is a and store.get(2) is not a
    assert store.get(1, canal="app") is not a  # la app y Telegram no comparten conversación
    a.add_pending(["memex x"])
    assert store.get(2).pending == [] and a.pending == ["memex x"]


def test_pending_sets_have_their_own_token_and_are_capped() -> None:
    from memex.assistant.session import MAX_PENDING_SETS

    s = SessionStore().get(1)
    t1 = s.add_pending(["memex a"])
    t2 = s.add_pending(["memex b", "memex c"])
    assert t1 != t2 and s.pending == ["memex a", "memex b", "memex c"]
    assert s.take_pending(t1) == ["memex a"]  # por token
    assert s.take_pending("nope") is None  # token desconocido
    assert s.take_pending() == ["memex b", "memex c"]  # sin token: la más reciente
    assert s.take_pending() is None and s.pending == []
    for i in range(MAX_PENDING_SETS + 2):
        s.add_pending([f"memex {i}"])
    assert len(s.pending_sets) == MAX_PENDING_SETS and s.pending[0] == "memex 2"

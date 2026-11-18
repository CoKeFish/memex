"""CodexClient — wrapper experimental de `codex exec` con un stub de binario (sin red)."""

from __future__ import annotations

import asyncio
import sys
import textwrap
from decimal import Decimal
from pathlib import Path

import pytest

from memex.llm.client import ChatMessage, LLMClient, LLMError, LLMUsage
from memex.llm.codex import CodexClient, CodexError

#: Stub que imita `codex exec --json`: lee el prompt de stdin, emite JSONL por stdout (ruido +
#: dos `turn.completed` con usage ACUMULATIVO creciente) y escribe el mensaje final en el archivo
#: de `-o`; sale 0. `FAIL` en el prompt → exit 3 con stderr (camino de error).
_STUB = textwrap.dedent(
    """
    import json
    import sys

    args = sys.argv[1:]
    out_path = args[args.index("-o") + 1]
    prompt = sys.stdin.read()
    if "FAIL" in prompt:
        sys.stderr.write("boom del stub")
        sys.exit(3)
    if "JSONGONE" in prompt:
        # Como el CLI real con --json: el motivo va por STDOUT como eventos, stderr VACÍO.
        inner = json.dumps({"type": "error", "status": 400, "error": {
            "type": "invalid_request_error",
            "message": "The 'x' model is not supported when using Codex with a ChatGPT account."}})
        print(json.dumps({"type": "thread.started", "thread_id": "t1"}))
        print(json.dumps({"type": "error", "message": inner}))
        print(json.dumps({"type": "turn.failed", "error": {"message": inner}}))
        sys.exit(1)
    if "JSONQUOTA" in prompt:
        import os
        counter = os.environ["CODEX_STUB_COUNTER"]
        n = int(open(counter).read()) if os.path.exists(counter) else 0
        if n < 1:
            open(counter, "w").write(str(n + 1))
            print(json.dumps({"type": "turn.failed", "error": {
                "message": "You've hit your usage limit. Try again in 3 hours."}}))
            sys.exit(1)
    if "GONE" in prompt:
        sys.stderr.write("ERROR: The model `gpt-5.5` does not exist or you do not have access")
        sys.exit(1)
    if "BUSY" in prompt:
        # transitorio: falla las primeras 2 veces (contador en CODEX_STUB_COUNTER), luego OK
        import os
        counter = os.environ["CODEX_STUB_COUNTER"]
        n = int(open(counter).read()) if os.path.exists(counter) else 0
        if n < 2:
            open(counter, "w").write(str(n + 1))
            sys.stderr.write("ERROR: Reconnecting... stream disconnected (network)")
            sys.exit(1)
    print(json.dumps({"type": "thread.started", "thread_id": "t1"}))
    print("ruido no-json que debe ignorarse")
    print(json.dumps({"type": "turn.completed", "usage": {
        "input_tokens": 100, "cached_input_tokens": 0,
        "output_tokens": 10, "reasoning_output_tokens": 0}}))
    print(json.dumps({"type": "turn.completed", "usage": {
        "input_tokens": 12416, "cached_input_tokens": 11136,
        "output_tokens": 49, "reasoning_output_tokens": 42}}))
    with open(out_path, "w", encoding="utf-8") as f:
        f.write('{"verdicts": []}\\n')
        f.write("ARGS:" + "|".join(args))
    """
)


def _client(tmp_path: Path, **kwargs: object) -> CodexClient:
    stub = tmp_path / "codex_stub.py"
    stub.write_text(_STUB, encoding="utf-8")
    return CodexClient(binary=(sys.executable, str(stub)), **kwargs)  # type: ignore[arg-type]


def test_complete_captures_last_message_and_zero_cost(tmp_path: Path) -> None:
    c = _client(tmp_path)
    r = asyncio.run(c.complete([ChatMessage("system", "sos un portero"), ChatMessage("user", "x")]))
    assert r.content.startswith('{"verdicts": []}')
    # Flags pactados con codex exec 0.128: stdin (-), -o, ephemeral, sandbox read-only.
    assert "exec" in r.content and "--ephemeral" in r.content and "read-only" in r.content
    assert r.content.rstrip().endswith("|-")  # el prompt va por stdin
    assert r.model == "codex/default"
    assert "--json" in r.content  # stdout = JSONL estructurado (de ahí salen los tokens)
    assert r.cost_usd == Decimal(0)  # la suscripción no factura por token: USD no medido
    # usage del ÚLTIMO turn.completed (acumulativo: 12416, NO el primero 100 ni la suma 12516).
    assert r.usage.prompt_tokens == 12416
    assert r.usage.completion_tokens == 49
    assert r.usage.total_tokens == 12416 + 49
    assert r.usage.cache_hit_tokens == 11136
    assert r.usage.cache_miss_tokens == 12416 - 11136
    assert r.usage.reasoning_tokens == 42
    assert r.finish_reason == "stop"


def test_model_flag_is_constructor_not_per_call(tmp_path: Path) -> None:
    c = _client(tmp_path, model="gpt-5.1-codex")
    # el `model` por llamada se IGNORA (pertenece al proveedor default del gate)
    r = asyncio.run(c.complete([ChatMessage("user", "x")], model="claude-opus-4-8"))
    assert r.model == "codex/gpt-5.1-codex"
    assert "-m|gpt-5.1-codex" in r.content.replace("ARGS:", "|")


def test_nonzero_exit_raises_with_stderr_preview(tmp_path: Path) -> None:
    c = _client(tmp_path)
    with pytest.raises(CodexError) as exc:
        asyncio.run(c.complete([ChatMessage("user", "FAIL")]))
    assert "exit 3" in str(exc.value)
    assert exc.value.body == "boom del stub"


def test_codex_client_satisfies_llmclient_protocol() -> None:
    assert issubclass(CodexClient, LLMClient)


def test_codex_error_subclasses_llm_error() -> None:
    assert issubclass(CodexError, LLMError)


def test_build_gate_client_selects_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """El builder del gate respeta settings.provider (codex resuelve el binario del PATH)."""
    import shutil

    from memex.relevance.providers import build_gate_client
    from memex.relevance.settings import GateSettings

    monkeypatch.setattr(shutil, "which", lambda _: "C:/fake/codex.cmd")
    client = build_gate_client(GateSettings(provider="codex", codex_model="gpt-5.1"))
    assert isinstance(client, CodexClient)


def test_sandbox_from_env_and_validation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """El compose fija MEMEX_CODEX_SANDBOX=danger-full-access (el contenedor ES el sandbox)."""
    monkeypatch.setenv("MEMEX_CODEX_SANDBOX", "danger-full-access")
    c = _client(tmp_path)
    r = asyncio.run(c.complete([ChatMessage("user", "x")]))
    assert "danger-full-access" in r.content
    monkeypatch.setenv("MEMEX_CODEX_SANDBOX", "invalido")
    with pytest.raises(CodexError):
        _client(tmp_path)


#: Stub que devuelve el JSON envuelto en fences + prosa (codex hace esto a veces).
_FENCED_STUB = textwrap.dedent(
    """
    import sys

    args = sys.argv[1:]
    out_path = args[args.index("-o") + 1]
    sys.stdin.read()
    with open(out_path, "w", encoding="utf-8") as f:
        f.write('Claro, aca va:\\n```json\\n{"modules": ["finance"]}\\n```\\n')
    """
)


def _fenced_client(tmp_path: Path) -> CodexClient:
    stub = tmp_path / "codex_fenced_stub.py"
    stub.write_text(_FENCED_STUB, encoding="utf-8")
    return CodexClient(binary=(sys.executable, str(stub)))


def test_json_object_normalizes_fenced_output(tmp_path: Path) -> None:
    """JSON por prompt: con response_format=json_object, los fences/prosa se extraen."""
    c = _fenced_client(tmp_path)
    r = asyncio.run(c.complete([ChatMessage("user", "x")], response_format="json_object"))
    assert r.content == '{"modules": ["finance"]}'


def test_text_format_passes_fences_through(tmp_path: Path) -> None:
    """Sin json_object NO se sanea: el summarizer consume texto tal cual."""
    c = _fenced_client(tmp_path)
    r = asyncio.run(c.complete([ChatMessage("user", "x")]))
    assert r.content.startswith("Claro") and "```json" in r.content


#: Stub que emite JSONL SIN ningún `turn.completed` → el cliente degrada a LLMUsage(0,0,0).
_NO_USAGE_STUB = textwrap.dedent(
    """
    import json
    import sys

    args = sys.argv[1:]
    out_path = args[args.index("-o") + 1]
    sys.stdin.read()
    print(json.dumps({"type": "thread.started", "thread_id": "t1"}))
    print(json.dumps({"type": "item.completed", "item": {"type": "agent_message"}}))
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("hola")
    """
)


def test_usage_absent_degrades_to_zero(tmp_path: Path) -> None:
    """Sin `turn.completed`/usage en el stdout: usage en cero, sin romper la completion."""
    stub = tmp_path / "codex_no_usage_stub.py"
    stub.write_text(_NO_USAGE_STUB, encoding="utf-8")
    c = CodexClient(binary=(sys.executable, str(stub)))
    r = asyncio.run(c.complete([ChatMessage("user", "x")]))
    assert r.content == "hola"
    assert r.usage == LLMUsage(0, 0, 0)
    assert r.cost_usd == Decimal(0)


# ----- salud del proveedor: clasificación de fallos, espera por cuota, sonda --------- #


def test_classify_failure() -> None:
    from memex.llm.codex import (
        CodexBusyError,
        CodexQuotaError,
        CodexUnavailableError,
        classify_failure,
        parse_retry_after,
    )

    assert classify_failure("You've hit your usage limit") is CodexQuotaError
    assert classify_failure("rate limit exceeded (429)") is CodexQuotaError
    assert classify_failure("ERROR: Reconnecting... 3/5") is CodexBusyError
    assert parse_retry_after("You've hit your usage limit. Try again in 3 hours.") == 3 * 3600
    assert parse_retry_after("limit reached; resets in 45 minutes") == 45 * 60
    assert parse_retry_after("Try again in 1.5 h") == 1.5 * 3600
    assert parse_retry_after("sin pista") is None
    assert classify_failure("The model `x` does not exist or you do not have access") is (
        CodexUnavailableError
    )
    assert classify_failure("requires a newer version of Codex") is CodexUnavailableError
    assert classify_failure("boom desconocido") is CodexError


def test_unavailable_aborts_without_fallback(tmp_path: Path) -> None:
    from memex.llm.client import LLMQuotaError
    from memex.llm.codex import CodexUnavailableError
    from memex.llm.fallback import _should_fallback

    c = _client(tmp_path)
    with pytest.raises(CodexUnavailableError) as ei:
        asyncio.run(c.complete([ChatMessage("user", "GONE")]))
    assert isinstance(ei.value, LLMQuotaError)  # los workers abortan el run
    assert _should_fallback(ei.value) is False  # y NO se degrada a otro proveedor


def test_busy_waits_then_succeeds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # El stub falla 2 veces por RED y a la tercera responde: el cliente espera y reintenta la
    # misma llamada.
    monkeypatch.setenv("CODEX_STUB_COUNTER", str(tmp_path / "busy_count.txt"))
    c = _client(tmp_path, wait_s=0.01, wait_max_s=10.0)
    r = asyncio.run(c.complete([ChatMessage("user", "BUSY")]))
    assert r.content.startswith('{"verdicts": []}')
    assert (tmp_path / "busy_count.txt").read_text() == "2"


def test_busy_gives_up_after_wait_max(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from memex.llm.codex import CodexBusyError

    monkeypatch.setenv("CODEX_STUB_COUNTER", str(tmp_path / "busy_count.txt"))
    c = _client(tmp_path, wait_s=0.01, wait_max_s=0.0)
    with pytest.raises(CodexBusyError):
        asyncio.run(c.complete([ChatMessage("user", "BUSY")]))


def test_health_check_reports_alive_and_down(tmp_path: Path) -> None:
    from memex.llm.codex import health_check

    stub = tmp_path / "codex_stub.py"
    stub.write_text(_STUB, encoding="utf-8")
    ok, detail = asyncio.run(health_check(binary=(sys.executable, str(stub))))
    assert ok is False  # el stub responde JSON, no «OK»: la sonda exige la palabra
    assert "codex/default" in detail
    gone = tmp_path / "gone_stub.py"
    gone.write_text(
        "import sys\nsys.stderr.write('does not exist or you do not have access')\nsys.exit(1)\n",
        encoding="utf-8",
    )
    ok, detail = asyncio.run(health_check(binary=(sys.executable, str(gone))))
    assert ok is False and "CodexUnavailableError" in detail


def test_failure_reason_is_read_from_stdout_json_events(tmp_path: Path) -> None:
    """Con `--json` el CLI escribe el motivo como eventos por stdout y deja stderr vacío
    (verificado 2026-10-01). Leyendo solo stderr todo fallo llegaba sin motivo y sin clasificar."""
    from memex.llm.codex import CodexUnavailableError

    c = _client(tmp_path)
    with pytest.raises(CodexUnavailableError) as ei:  # «not supported» → exige acción humana
        asyncio.run(c.complete([ChatMessage("user", "JSONGONE")]))
    # El motivo queda en el MENSAJE (lo que se guarda en llm_calls y se ve en los logs), una vez.
    assert "model is not supported when using Codex" in str(ei.value)
    assert str(ei.value).count("not supported") == 1
    assert ei.value.body is not None and "not supported" in ei.value.body


def test_quota_reported_on_stdout_defers_without_waiting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """«Se acabó la cuota» dicho por stdout: el cliente NO espera ni cae a otro proveedor; levanta
    `CodexQuotaError` (un `LLMDeferError`) con el plazo que dijo el CLI, abre el corte del proceso
    y la siguiente llamada ni lanza el CLI. Una respuesta buena después lo cierra."""
    from memex.llm import breaker
    from memex.llm.client import LLMDeferError, LLMQuotaError
    from memex.llm.codex import BREAKER_KEY, CodexQuotaError
    from memex.llm.fallback import _should_fallback

    breaker.reset()
    monkeypatch.setenv("CODEX_STUB_COUNTER", str(tmp_path / "json_busy.txt"))
    c = _client(tmp_path, wait_s=0.01, wait_max_s=10.0)
    with pytest.raises(CodexQuotaError) as ei:
        asyncio.run(c.complete([ChatMessage("user", "JSONQUOTA")]))
    assert isinstance(ei.value, LLMDeferError) and isinstance(ei.value, LLMQuotaError)
    assert ei.value.retry_after_s == 3 * 3600  # «Try again in 3 hours»
    assert _should_fallback(ei.value) is False
    assert (tmp_path / "json_busy.txt").read_text() == "1"  # una sola corrida del CLI
    assert breaker.seconds_left(BREAKER_KEY) > 3 * 3600 - 5
    # Corte abierto: la siguiente llamada falla de una, sin lanzar el CLI (el contador no cambia).
    with pytest.raises(CodexQuotaError) as ei2:
        asyncio.run(c.complete([ChatMessage("user", "JSONQUOTA")]))
    assert ei2.value.retry_after_s is not None and ei2.value.retry_after_s > 0
    assert (tmp_path / "json_busy.txt").read_text() == "1"
    breaker.reset()
    # Con cuota de vuelta (el stub ya no falla), la llamada sale y el corte queda cerrado.
    r = asyncio.run(c.complete([ChatMessage("user", "JSONQUOTA")]))
    assert r.content.startswith('{"verdicts": []}')
    assert breaker.seconds_left(BREAKER_KEY) == 0.0


def test_stdout_errors_parsing() -> None:
    from memex.llm.codex import _stdout_errors

    assert _stdout_errors(b"") == ""
    assert _stdout_errors(b'ruido\n{"type":"turn.completed","usage":{}}\n') == ""
    out = b'{"type":"error","message":"boom"}\n{"type":"turn.failed","error":{"message":"boom"}}\n'
    assert _stdout_errors(out) == "boom"  # el mismo motivo repetido cuenta una vez
    assert _stdout_errors(b'{"type":"turn.failed","error":"plano"}') == "plano"

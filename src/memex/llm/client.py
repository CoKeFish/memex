"""Contrato provider-agnóstico de la capa LLM.

Define el Protocol `LLMClient` (la abstracción contra la que tipan los callers) y
los tipos de datos que viajan por él (`ChatMessage`, `LLMUsage`, `LLMResult`). Un
proveedor concreto (p. ej. `DeepSeekClient`) implementa este Protocol; los callers
NUNCA tipan contra la clase concreta, igual que el runner tipa contra `MemexSink`
y no contra `MemexServerClient`.

`LLMResult` está pensado para mapear 1:1 a los argumentos de
`memex.core.observability.record_llm_call` (model, prompt_tokens, completion_tokens,
cost_usd, latency_ms) — ese es el *seam* con los consumidores LLM (p. ej.
relations/summary.py; classifier a futuro), que queda fuera de alcance acá.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, Protocol, runtime_checkable

Role = Literal["system", "user", "assistant"]

#: Formato de salida pedido al modelo. "json_object" activa el modo JSON del
#: proveedor (el caller DEBE pedir JSON también en el prompt — requisito de DeepSeek).
ResponseFormat = Literal["text", "json_object"]


@dataclass(frozen=True)
class ChatMessage:
    """Un turno de la conversación enviado al modelo."""

    role: Role
    content: str


@dataclass(frozen=True)
class LLMUsage:
    """Conteo de tokens de una llamada.

    `cache_hit_tokens` + `cache_miss_tokens` particionan `prompt_tokens` (los hits
    son tokens de prompt servidos desde el cache del proveedor, más baratos).
    `reasoning_tokens` solo aplica a modelos con modo thinking/reasoner.
    """

    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cache_hit_tokens: int = 0
    cache_miss_tokens: int = 0
    reasoning_tokens: int = 0


@dataclass(frozen=True)
class LLMResult:
    """Resultado de una completion: texto + usage + costo calculado + latencia."""

    content: str
    model: str
    usage: LLMUsage
    cost_usd: Decimal
    latency_ms: int
    finish_reason: str | None = None


class LLMError(Exception):
    """Base de todos los errores de la capa LLM — los callers la atrapan genérica.

    `status_code` es el HTTP status cuando aplica, o 0 para errores lógicos / de
    configuración. Mismo shape que `ApifyError` para mantener la convención.
    """

    #: ¿Tiene sentido probar OTRO proveedor ante este error? Un error que exige acción humana
    #: sobre un proveedor elegido a propósito (p. ej. codex sin modelo) lo pone en False para que
    #: la cadena de fallback NO degrade el arbitraje en silencio.
    fallback_ok: bool = True

    def __init__(self, status_code: int, message: str, body: str | None = None) -> None:
        super().__init__(f"llm error {status_code}: {message}")
        self.status_code = status_code
        self.body = body


class LLMQuotaError(LLMError):
    """Saldo/cuota del proveedor agotada (HTTP 402) — NO reintentable.

    Distinta del resto de los 4xx: no tiene sentido reintentar ni seguir la corrida sin saldo.
    El cliente la levanta inmediato ante un 402 y los workers la DEJAN propagar (a diferencia de
    los errores best-effort por ventana/asset) para ABORTAR el run. Los CLIs la atrapan —ya sea
    como `LLMQuotaError` específica o como `LLMError` base— y salen con un mensaje accionable.
    """


class LLMDeferError(LLMQuotaError):
    """El proveedor no puede servir AHORA pero va a volver solo: el límite de uso de una
    suscripción que se reinicia a las pocas horas. No se espera adentro de la llamada ni se cae a
    otro proveedor (el arbitraje —qué juez decide qué— no se degrada en silencio): el trabajo que
    depende de él queda PENDIENTE para la siguiente corrida y lo demás sigue. Antes el cliente
    esperaba hasta 6 horas y, como el planificador hace una cosa a la vez, todo se detenía con él
    (decisión del dueño, 2026-10-02). `retry_after_s`: cuándo probar de nuevo, si se sabe."""

    fallback_ok = False

    def __init__(
        self,
        status_code: int,
        message: str,
        body: str | None = None,
        *,
        retry_after_s: float | None = None,
    ) -> None:
        super().__init__(status_code, message, body)
        self.retry_after_s = retry_after_s


class LLMDeadlineError(LLMError):
    """El proveedor no terminó la llamada dentro del tope de reloj de pared.

    Distinta de un timeout de lectura: el proveedor SÍ está mandando algo (keep-alive)
    pero la respuesta no llega nunca. Reintentarle al mismo no sirve —está enfermo—, así
    que se levanta con `status_code=0` para que la cadena de fallback pase al siguiente.
    """


@runtime_checkable
class LLMClient(Protocol):
    """Interfaz de chat-completion agnóstica del proveedor.

    Una implementación concreta aísla a su vendor (HTTP, auth, shapes) detrás de
    este único método. `model=None` usa el default de la config del proveedor;
    pasarlo explícito permite cambiar de modelo por llamada.
    """

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        model: str | None = None,
        response_format: ResponseFormat = "text",
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResult: ...

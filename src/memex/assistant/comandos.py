"""Los comandos del chat (`/nuevo`, `/sesiones`, …): manejar la conversación sin pasar por el
cerebro. Son del gateway, no del canal: sirven igual escritos en Telegram o en la app.
"""

from __future__ import annotations

#: canónico → (alias…). El primero de cada fila es el que se muestra.
_ALIAS: dict[str, tuple[str, ...]] = {
    "nuevo": ("nuevo", "nueva", "new", "reset"),
    "sesiones": ("sesiones", "conversaciones", "sessions"),
    "retomar": ("retomar", "resume"),
    "titulo": ("titulo", "título", "title"),
    "estado": ("estado", "status"),
    "deshacer": ("deshacer", "undo"),
    "reintentar": ("reintentar", "retry"),
    "parar": ("parar", "stop"),
    "compactar": ("compactar", "compress"),
    "cancelar": ("cancelar", "cancel"),
    "ayuda": ("ayuda", "help", "start"),
}
_CANONICO = {alias: canon for canon, aliases in _ALIAS.items() for alias in aliases}

#: (comando, descripción) para el menú del canal (Telegram: botón «/»).
MENU: tuple[tuple[str, str], ...] = (
    ("nuevo", "Empezar una conversación nueva (opcional: un título)"),
    ("sesiones", "Ver las conversaciones anteriores"),
    ("retomar", "Volver a una conversación: número o parte del título"),
    ("titulo", "Ver o cambiar el título de esta conversación"),
    ("estado", "Qué recuerda esta conversación y qué hay pendiente"),
    ("deshacer", "Sacar del contexto el último intercambio"),
    ("reintentar", "Repetir tu último mensaje"),
    ("parar", "Detener lo que esté haciendo ahora"),
    ("compactar", "Resumir lo conversado para aliviar el contexto"),
    ("cancelar", "Descartar la última propuesta sin confirmar"),
    ("ayuda", "Cómo usar el asistente"),
)

AYUDA = (
    "Soy el asistente de memex. Escribime en lenguaje natural, mandame una nota de voz o fotos "
    "(recibos, órdenes, pantallazos).\n"
    "Consulto y respondo; las escrituras te las propongo y solo las ejecuto si confirmás.\n\n"
    "Fotos seguidas las leo juntas, y si me escribís mientras trabajo sumo tu mensaje a lo que "
    "estaba haciendo y respondo una sola vez.\n\n"
    "La conversación sigue hasta que abras otra:\n"
    + "\n".join(f"/{name} — {desc}" for name, desc in MENU)
)


def parse(text: str) -> tuple[str, str] | None:
    """`/nuevo viaje a Lima` → ("nuevo", "viaje a Lima"); `/Sesiones@MiBot` → ("sesiones", "").
    Un `/algo` que no es comando conocido → ("", "algo"). Texto normal → None."""
    stripped = text.strip()
    if not stripped.startswith("/") or len(stripped) < 2 or stripped[1] in "/ ":
        return None
    head, _, arg = stripped[1:].partition(" ")
    name = head.split("@", 1)[0].lower()
    canon = _CANONICO.get(name)
    if canon is None:
        return "", name
    return canon, arg.strip()

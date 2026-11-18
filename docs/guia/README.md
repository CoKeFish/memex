# Guía de usuario de memex

memex junta en un solo lugar lo que llega por correo, chats, calendarios, extractos del banco,
documentos y fotos, y lo convierte en cosas con las que puedes actuar: tareas, eventos, personas,
movimientos de dinero y **asuntos** (los hilos de tu vida: un curso, un trámite, un proyecto). Te lo
devuelve por un panel web, por un asistente en Telegram y por un resumen cada mañana.

Esta guía describe **todas** las funciones desde el punto de vista de quien lo usa: qué hace cada
cosa, para qué sirve y cómo se usa (en el panel, por comando o hablándole al asistente). El detalle
técnico de cada módulo está en los demás documentos de `docs/`.

## Cómo fluye la información

```
fuentes ──► bandeja ──► ¿se procesa? ──► módulos ──► lo que ves
(correo, chats,          (filtros, tier,   (tareas, calendario,  (panel, asistente,
 calendario, banco,       juez de           asuntos, personas,    resumen matutino,
 documentos, fotos)       relevancia)       finanzas…)            avisos, comandos)
```

## Secciones

1. [Empezar y conectar tus fuentes](01-empezar-y-fuentes.md): arrancar memex, tu cuenta, correo,
   chats, WhatsApp, Notion, redes, documentos, carga e importación del historial.
2. [Qué se procesa: filtros y relevancia](02-filtros-y-relevancia.md): filtros, lista negra, el
   juez de relevancia, tus intereses, reglas, revisión y calidad.
3. [Procesamiento](03-procesamiento.md): el pipeline, el procesamiento automático, lotes, OCR,
   reproceso, modelos de IA y costos, prompts editables.
4. [Calendario, radar y lugares](04-calendario-radar-lugares.md): eventos, estados, recurrencia,
   conflictos, Google Calendar, el radar de oportunidades, transporte y lugares.
5. [Asuntos y tareas](05-asuntos-y-tareas.md): los hilos de tu vida y lo que tienes que hacer.
6. [Finanzas, bienestar y hackatones](06-finanzas-bienestar-hackatones.md): movimientos,
   suscripciones, pagos pendientes, hábitos y competencias.
7. [Personas y grafo](07-personas-y-grafo.md): directorio, organizaciones, jerarquía y el grafo de
   relaciones.
8. [Asistente y avisos](08-asistente-y-avisos.md): el asistente de Telegram, el comando `memex`,
   las notificaciones y el resumen de la mañana.
9. [El panel, tus datos y la observabilidad](09-panel-datos-y-observabilidad.md): navegación,
   inicio, datos, registros, métricas y costo, seguridad y privacidad.

El panel también existe como **app Android** (el mismo panel, más tu ubicación en segundo plano):
Para el día a día está la **app de uso diario** (`/app`: hoy, agenda, pendientes, plata, avisos y
«Anotar»); qué tiene y por qué, en [`docs/app-uso-diario.md`](../app-uso-diario.md).
cómo instalarla y conectarla al PC está en [`docs/movil.md`](../movil.md); qué necesita el PC para
seguir siendo el servidor, en [`docs/runbooks/pc-servidor.md`](../runbooks/pc-servidor.md).

## Tres ideas que atraviesan todo

- **Nada se inventa.** Cada tarea, evento o movimiento enlaza al mensaje de donde salió; puedes
  abrirlo y ver qué se extrajo y por qué.
- **Tu palabra manda.** Lo que corriges a mano (un estado, una fusión, una marca) no lo pisa ningún
  proceso automático.
- **Solo lo tuyo es tuyo.** Una tarea o un evento existe si va dirigido a ti (o a todos, como
  requisito); una cosa del mundo es un solo registro; un mensaje pertenece a su hilo.

## Índice de comandos

Cada comando acepta `-h` para ver sus opciones. Los de dominio (`memex-tareas`, `memex-asuntos`…)
tienen verbos de uso diario, que también pasan por `memex`, y verbos de mantenimiento, que solo
se corren con su propio comando.

| Comando | Para qué | Sección |
|---|---|---|
| `memex` | Interfaz del agente: registrar y consultar (lo que usa el asistente) | [8](08-asistente-y-avisos.md) |
| `memex-assistant` | Arrancar, probar y diagnosticar el asistente de Telegram | [8](08-asistente-y-avisos.md) |
| `memex-notifications` | Avisos: daemon, productores, canales, entregas | [8](08-asistente-y-avisos.md) |
| `memex-local-client` | Cliente local en tu PC: conectar, plugins, daemon, importación histórica | [1](01-empezar-y-fuentes.md) |
| `memex-imap` | Traer correo IMAP/Gmail y autorizar OAuth | [1](01-empezar-y-fuentes.md) |
| `memex-telegram` | Iniciar sesión, elegir chats y traer Telegram | [1](01-empezar-y-fuentes.md) |
| `memex-social` | Traer Instagram, Facebook y X; cuentas seguidas | [1](01-empezar-y-fuentes.md) |
| `memex-documentos` | Subir documentos desde la consola | [1](01-empezar-y-fuentes.md) |
| `memex-ingest-scheduler` | Agendador de ingesta (traer fuentes solo) | [1](01-empezar-y-fuentes.md) |
| `memex-sources` | Fundir dos fuentes que son la misma cuenta | [1](01-empezar-y-fuentes.md) |
| `memex-inbox-repair` | Corregir horas de mensajes guardadas con desfase | [1](01-empezar-y-fuentes.md) |
| `memex-filters` | Filtros de entrada (ignorar, archivar, conservar) | [2](02-filtros-y-relevancia.md) |
| `memex-classify` | Clasificar por tier lo que llegó (sin IA) | [2](02-filtros-y-relevancia.md) |
| `memex-relevance` | Juez de relevancia, intereses, reglas, revisión y candidatos | [2](02-filtros-y-relevancia.md) |
| `memex-scheduler` | Reloj de procesamiento: daemon y una pasada de un job | [3](03-procesamiento.md) |
| `memex-process` | Resumen + extracción de lo pendiente | [3](03-procesamiento.md) |
| `memex-extract` | Extracción, módulos habilitados, ruteo y revisión | [3](03-procesamiento.md) |
| `memex-ocr` | Leer imágenes y PDF pendientes | [3](03-procesamiento.md) |
| `memex-reprocess` | Rehacer etapas sobre mensajes ya guardados | [3](03-procesamiento.md) |
| `memex-llm` | Proveedor y modelo por paso, respaldos, salud de Codex | [3](03-procesamiento.md) |
| `memex-webcontext` | Buscar en la web qué es una organización o producto | [3](03-procesamiento.md) |
| `memex-inspect` | Leer decisiones, lanzar corridas y volver a traer correos | [3](03-procesamiento.md), [9](09-panel-datos-y-observabilidad.md) |
| `memex-calendar-sync` | Calendario: eventos, Google Calendar, duplicados, conflictos | [4](04-calendario-radar-lugares.md) |
| `memex-geo` | Lugares de referencia, mapas y ubicación | [4](04-calendario-radar-lugares.md) |
| `memex-transport` | «¿Llego a tiempo?» al próximo evento | [4](04-calendario-radar-lugares.md) |
| `memex-asuntos` | Asuntos: consultar, corregir, plan, recordatorios y mantenimiento | [5](05-asuntos-y-tareas.md) |
| `memex-tareas` | Tareas: crear, cerrar, recordar y mantenimiento | [5](05-asuntos-y-tareas.md) |
| `memex-finance` | Movimientos, suscripciones, pagos pendientes, rubros | [6](06-finanzas-bienestar-hackatones.md) |
| `memex-bienestar` | Registros de bienestar, hábitos y adherencia | [6](06-finanzas-bienestar-hackatones.md) |
| `memex-identidades` | Directorio de personas y organizaciones, jerarquía, curador | [7](07-personas-y-grafo.md) |
| `memex-graph` | Grafo de relaciones: confirmar, cúmulos, reconciliar | [7](07-personas-y-grafo.md) |

Procesos de fondo como servicio (perfiles de Docker): `scheduler`, `ingest-scheduler`,
`assistant`, `notifications` ([1](01-empezar-y-fuentes.md#encender-memex)).

API HTTP: todo lo que hace el panel pasa por el API (`http://localhost:8787`); la lista completa de
rutas, con opción de probarlas, está en `http://localhost:8787/docs`. Lo que solo existe por API (sin
botón en el panel) se marca «Por API» en la sección de cada función
([9](09-panel-datos-y-observabilidad.md#salud-del-servicio)).

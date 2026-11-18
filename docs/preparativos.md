# Preparativos

> **Estado (2026-10-20): solo el front, como vista previa.** La app (`/app/preparativos`, la
> sección «Prepárate» de Hoy y el chip «Preparar n de m» en cada evento) y la consola
> (`/preparativos`) ya muestran el sistema con datos **de ejemplo** armados sobre la agenda y las
> tareas reales. Lo que se marca (listo, no aplica, agregar, reglas) queda en el dispositivo
> (localStorage). La parte interna está por diseñar.

## Qué es

Lo que hay que hacer **antes** de algo de la agenda, avisado a tiempo:

- «Poner a cargar la tablet» la noche antes de cada clase.
- «Tienes tarea» el día antes de que venza.
- «Llevar la cédula y la cuota moderadora» antes de una cita médica, y cualquier otro requisito.

## Modelo (`frontend/src/lib/preparativos.ts`)

| Campo | Qué es |
|---|---|
| `texto` | Qué hacer, en imperativo corto. |
| `para` | El evento (una ocurrencia: id + día + hora) o la tarea que prepara. |
| `momento` | Cuándo avisa: `dia_antes` (18:00 del día anterior), `noche_antes` (21:00), `manana` (07:00 del día), `al_salir` (hora de salida del plan de viaje, o una hora antes). |
| `avisarEn` | La hora calculada del aviso. |
| `origen` | `manual` (lo marcó el dueño), `regla` (una regla suya), `correo` (lo pide un mensaje), `investigado` (fuente oficial en la web), `tarea` (una tarea que vence). |
| `estado` | `pendiente` · `listo` · `descartado` («no aplica»). |
| `evidencia`, `fuenteInboxIds`, `fuenteUrl`, `confianza` | Trazabilidad para la consola; «Ver mensaje» en la app. |

Una **regla** (`ReglaPreparativo`) genera un preparativo por cada ocurrencia de los eventos cuyo
título contiene un texto («cada clase de inglés: cargar la tablet la noche antes»). Se crea desde
la hoja de un evento con «Repetirlo para cada…» y se pausa o borra en `/app/preparativos`.

## Lo que falta (parte interna, a pensar)

1. **Guardar**: tabla de preparativos y reglas por usuario; API para listar, marcar, agregar, reglas.
2. **Del correo**: la extracción del calendario (o un módulo propio) saca los requisitos del mensaje
   que confirmó el evento, con evidencia, atados al evento.
3. **Investigado**: la investigación web (`asuntos plan` ya busca en fuentes oficiales) aplicada a
   eventos con requisitos típicos (vuelos, exámenes, trámites), con fuente y confianza.
4. **Avisos**: un productor de notificaciones que dispare en `avisarEn` (Telegram, y push cuando
   exista) y los incluya en el resumen del día.
5. **Ciclo de vida**: un evento cancelado o movido arrastra sus preparativos (mismo criterio que
   las tareas de eventos cancelados).

Cuando exista la API, se reemplazan `fetchPreparativos` y las escrituras de
`frontend/src/data/preparativos.ts`; las vistas no cambian.

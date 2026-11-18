# Procesamiento: cómo se digiere lo que entra

Esta sección explica qué le pasa a un mensaje desde que llega a la bandeja hasta que se convierte en
tareas, eventos, personas, movimientos o avances de un asunto, y cómo controlas ese proceso: qué
corre solo y qué a mano, cuánto se gasta, con qué modelo de IA, cómo rehacer algo y cómo leer por
qué el sistema decidió lo que decidió.

---

## 1. El flujo general

Qué hace: cada mensaje pasa por una cadena de **etapas**, siempre en el mismo orden. Cada etapa
anota que ya lo hizo, así que repetirla no vuelve a gastar (salvo que la fuerces).

1. **Ingesta**: el mensaje entra a la bandeja (ver sección 1). Lo que tus filtros descartan ni
   siquiera se guarda.
2. **Adjuntos** (`media`): se guardan las imágenes y archivos del mensaje.
3. **OCR** (`ocr`): se lee el texto de imágenes y PDF para que el resto del proceso lo vea como si
   fuera parte del mensaje.
4. **Clasificación** (`classify`): sin IA, por reglas. Le pone un **tier**: lista negra (no se
   procesa), lote (se procesa junto con otros mensajes de la misma fuente) o individual (se
   procesa solo).
5. **Relevancia** (`relevance`): el juez decide si vale la pena extraer algo del correo (sección 2).
6. **Extracción** (`extract`): la IA saca datos para cada módulo (tareas, calendario, finanzas,
   identidades, hackatones), en dos pasos: primero el **ruteo** (qué módulos leen cada mensaje) y
   después la **extracción agrupada** (varios módulos en una sola llamada).
7. **Asuntos** (`asuntos`): el asignador cuelga lo extraído del asunto (el hilo) al que pertenece.
8. **Grafo** (`graph`): sin IA, se tejen las conexiones entre lo que salió del mensaje
   (co-ocurrencias) y se ordena el grafo.

- Cada etapa es **independiente**: si una falla, las demás siguen y el error queda anotado.
- El texto que ve la IA es siempre el **mensaje original** (con el texto del OCR y la lista de
  adjuntos), nunca un resumen previo.
- Aparte de la bandeja, calendario e identidades también se sincronizan **directo** con Google y
  Outlook, sin pasar por estas etapas (secciones 4 y 7).

---

## 2. Página Pipeline (`/pipeline`)

Qué hace: te muestra de un vistazo si todo está fresco y sano. Es de observación: no dispara nada.

- **Frescura**: una cuadrícula con la antigüedad de la última actividad de cada fuente y de cada
  proceso de fondo. Verde si es de hace menos de 6 h, ámbar si es de menos de 24 h, rojo si pasó
  más tiempo.
- **Salud de las fuentes**: última corrida de ingesta, tasa de éxito, insertados y filtrados por
  fuente, con el error de la última falla si la hubo.
- **Estado de los procesos de fondo**: última corrida de cada job del scheduler y aviso de corridas
  **colgadas** (en marcha hace más de 30 minutos).
- **Corridas de ingesta y cuadre**: cada corrida debe cuadrar (recibidos = insertados + duplicados
  + errores + filtrados). Si alguna no cuadra lo marca como «descuadre».
- El rango de tiempo de arriba filtra toda la vista.

---

## 3. Página Procesamiento (`/procesamiento`)

Qué hace: el tablero de control del procesamiento. Aquí eliges qué procesar, prendes o apagas lo
automático, activas los módulos y eliges qué modelo de IA usa cada paso.

### 3.1 «Qué procesar»: corridas a mano

- Marcas las **etapas** que quieres correr (adjuntos, OCR, clasificar, relevancia, extraer, asuntos,
  grafo). Siempre corren en el orden de dependencia, las marques en el orden que sea.
- Acotas por **fuente**, **desde/hasta** (fecha del mensaje) y **cantidad**.
- **Caso especial**: «Solo adjuntos sin guardar» (declarados y nunca bajados) o «Solo con error»
  (falló el procesamiento o el OCR).
- **Forzar reproceso**: rehace lo que ya estaba hecho (vuelve a gastar).
- **Más nuevos primero**: con tope de cantidad, toma lo último que llegó. Apagado toma los más
  viejos pendientes.
- **Dry-run**: cuenta cuántos mensajes caen en el filtro y muestra una muestra, sin gastar nada.
- Dos modos:
  - **De una**: corre todo el filtro en una sola corrida en segundo plano.
  - **Por ventanas**: congela el filtro como un **lote** y lo avanzas por partes (ver 3.2).
- **Corridas recientes**: lista con estado, costo por etapa y aviso de «colgado». El detalle de una
  corrida mensaje por mensaje no tiene pantalla: `memex-inspect run <id>`; su estado puntual, por
  `GET /processing/runs/{id}`.
- Solo corre **una corrida a la vez**; si hay otra en marcha, te avisa.

### 3.2 Lote por ventanas

Qué hace: para trabajo grande (meses de correo, un chat entero), te deja avanzar de a pedazos y ver
cuánto cuesta cada uno antes de seguir.

- Al crear el lote se toma una **foto fija** de los mensajes del filtro, en orden cronológico.
- **Procesar ventana** corre los próximos N mensajes; **Procesar el resto** sigue ventana tras
  ventana hasta el final, guardando el avance después de cada una.
- Ves la barra de avance (mensajes hechos / total, porcentaje), lo **gastado** y el historial de
  cada ventana con su costo.
- Puedes cambiar el tamaño de la ventana en cualquier avance; el nuevo tamaño queda como el del lote.
- Si una ventana se corta (por ejemplo, se acabó el saldo), la siguiente vez retoma **la misma
  ventana** sin volver a pagar lo que ya estaba hecho.
- **Reconfigurar lote** lo reemplaza con otros filtros; **borrar** lo descarta.
- Si el juez de relevancia está encendido, entre ventana y ventana el sistema **aprende reglas**
  de lo que ya juzgó, así que cada ventana sale más barata (sección 2).
- **Tamaño de ventana por medio** (editable): correo 50, chat 200, redes 100, notas 10,
  documentos 1. Si el lote mezcla medios, usa el menor.

### 3.3 Timeline de procesamiento

- Muestra, por fuente y por día (fecha original del mensaje), qué parte de lo ingerido ya está
  digerida. Solo visualización.
- Criterio: «Todo (cualquier etapa)», «Resumen» o «Extracción». Tolerancia de huecos (estricto,
  2 días, 7 días) y rango (todo, último año, 90 días, personalizado).

### 3.4 Scheduler: lo que corre solo

Qué hace: el reloj de procesamiento. Viene **apagado**: nada procesa solo hasta que lo prendes.

- Un interruptor general «Procesamiento automático» arma o desarma el reloj.
- Una lista de **jobs**, cada uno con su interruptor, su intervalo, su última corrida, su costo y
  su estado (ok, error, colgado, sin correr). El reloj relee esta configuración en cada vuelta: no
  hace falta reiniciar nada.
- Jobs que existen (intervalo por defecto):

| Job | Qué hace | Cada |
|---|---|---|
| `procesar_nuevos` | Procesa lo nuevo de los medios elegidos, con tope diario (3.5) | 10 min |
| `classify` | Clasifica lo que llegó (reglas, sin IA) | 15 min |
| `extract` | Extrae datos de lo clasificado pendiente | 1 h |
| `ocr` | Lee imágenes y PDF pendientes | 1 h |
| `calendar` | Sincroniza el calendario con Google/Outlook y revisa duplicados | 30 min |
| `finance` | Deduplica y consolida movimientos entre fuentes | 1 h |
| `tareas` | Vence tareas pasadas de fecha, recuelga sueltas y crea tareas de recordatorios del calendario (sin IA) | 6 h |
| `identidades` | Sincroniza contactos y deduplica personas | 1 h |
| `identidades_curate` | Cuida la jerarquía de organizaciones | 1 día |
| `asuntos` | Asigna a un asunto lo que quedó sin decidir | 1 h |
| `asuntos_curate` | Curador de asuntos (fusiones, orden) | 1 día |
| `relevance` | Busca remitentes candidatos a filtrar (sin IA) | 1 día |
| `relevance_gate` | Corre el juez de relevancia sobre correos pendientes | 1 h |
| `relevance_rules` | Aprende reglas de relevancia de lo ya juzgado | 1 día |
| `graph` | Detecta y ordena cúmulos del grafo | 1 día |
| `graph_confirm` | Confirma con IA las conexiones propuestas mensaje a mensaje | 1 día |
| `log_purge` | Borra registros viejos | 1 día |
| `transport` | «¿Llego a tiempo?» al próximo evento (sección 4) | 10 min |
| `notifications` | Genera y entrega avisos (sección 8) | 1 min |

- Los jobs corren **uno detrás del otro**, nunca en paralelo.
- El panel muestra el intervalo pero no lo cambia. Para cambiarlo: variable
  `MEMEX_SCHEDULER_INTERVAL_<JOB>` en formato ISO (por ejemplo `PT30M`, `P1D`) y recrear el
  contenedor. Existe para `classify`, `extract`, `ocr`, `calendar`, `finance`, `relevance`,
  `graph`, `log_purge`, `transport`, `notifications` y `procesar_nuevos`; los demás usan siempre
  su intervalo por defecto.
- Nada corre con el computador dormido.

### 3.5 Procesamiento automático de lo nuevo (`procesar_nuevos`)

Qué hace: cada 10 minutos procesa lo que llegó hace poco, con **todas** las etapas, sin que tengas
que lanzar nada, y con un techo de gasto.

- **Medios**: por defecto chats y notas (el correo se sigue procesando a mano por lotes; los
  documentos se procesan al subirlos).
- **Tope por corrida**: 40 mensajes por defecto, repartidos entre los medios activos.
- **Tope diario de gasto**: 1 USD por defecto, contando todo el gasto de IA del día (desde la
  medianoche local). Si se alcanza, la corrida se salta y queda anotado el motivo.
- **Marca de agua por medio**: recuerda hasta dónde llegó en cada medio (por fecha de llegada). Un
  medio recién sumado empieza desde el día anterior, sin que lo arrastren los demás.
- Una etapa con error **no frena** la marca: el error queda en la corrida y se reintenta a mano. Si
  se acaba el saldo del proveedor, sí se frena y se reintenta en la próxima vuelta.
- Cada corrida deja rastro: cuándo corrió, qué mensajes tomó por medio, costo y dónde quedó cada
  marca.
- Para que funcione, el job `procesar_nuevos` debe estar prendido en el scheduler.
- Hoy se ajusta por la API; no tiene panel propio en la página: `GET /processing/auto` (ajustes y
  rastro de la última corrida) y `PATCH /processing/auto` (medios, tope por corrida, tope diario y
  marcas de agua por medio: poner una fecha vuelve a mirar desde ahí; vaciarla hace arrancar ese
  medio de nuevo).

### 3.6 Módulos de extracción

- Cada módulo (Finanzas, Calendario, Identidades, Hackatones, Tareas) se **habilita o
  deshabilita** por separado.
- **Cómo comparten la llamada a la IA**:
  - **agrupados** (recomendado): los módulos elegidos leen el mensaje en **una sola llamada**, y
    solo se parte si son demasiados;
  - **separados**: una llamada por módulo (más caro; sirve para aislar uno);
  - **todos juntos**: una sola llamada con todos, sin tope.
- **Módulos por llamada**: cuántos van juntos en modo agrupado (8 por defecto).
- **Barra de cobertura**: cuántos mensajes que le corresponden a cada módulo ya pasó por él.
- **Ruteo** (por comando): encendido, una llamada barata decide qué módulos leen cada ventana;
  apagado, todos los módulos candidatos leen todo. Siempre hay un prefiltro sin IA por tipo de
  fuente, y si solo un módulo es candidato no se gasta en rutear.
- **Tamaños de ventana por fase**: la relevancia juzga de a 40 mensajes, el resumen de a 20 y la
  extracción de a 10 (ventanas chicas para que la IA no se coma datos del final). Los documentos
  van siempre de a uno.
- Lo extraído se valida contra el formato de cada módulo, y se descarta si dice venir de un mensaje
  que no estaba en la ventana (una invención de la IA).

### 3.7 Modelos de IA por operación (proveedores LLM)

Qué hace: eliges qué proveedor y qué modelo usa cada paso que llama a la IA, sin tocar código.

- Proveedores: DeepSeek, Anthropic, OpenAI y Codex (por suscripción: costo 0 pero más lento y sin
  conteo de tokens). El panel ofrece DeepSeek, Anthropic y Codex; OpenAI se elige por comando o por
  la API.
- En el panel: una fila por operación (resumen, extracción, procesamiento combinado, calendario,
  finanzas, identidades por paso, asuntos, grafo). «Hereda default» usa la fila general; sin
  configuración usa DeepSeek.
- **Respaldos**: una cadena ordenada de proveedores que se prueban si el principal se queda sin
  saldo, falla, no responde o rechaza el mensaje por su filtro de contenido.
- **Tope de tiempo por llamada**: 180 s por defecto. Si se cumple, se corta y se pasa al respaldo.
  Si un proveedor se cuelga dos veces seguidas, queda **cortado 10 minutos** y sus llamadas van
  directo al respaldo; una respuesta buena lo reabre. Cada paso puede tener su propio tope.
- Te avisa si eliges un modelo sin precio conocido (su costo saldría como desconocido).
- Por comando hay más pasos configurables que en el panel: jueces de tareas y asuntos, verificación
  de fechas, extracción de tareas, cerebro del asistente, notificaciones, notas de asuntos y rubros
  de finanzas, entre otros. Por API: `GET /llm/consumers` (todos los pasos con su configuración
  vigente) y `PATCH /llm/consumers/{paso}`.
- El juez de relevancia y el OCR tienen su propia configuración (sección 2 y sección 4 de esta
  página).

**Por comando:**
- `memex-scheduler daemon start` (arranca el reloj) · `memex-scheduler run <job>` (una pasada de un
  job, ignora si está prendido; deja su corrida con costo)
- `memex-reprocess --stage all --since 2026-01-01 --limit 50 --dry-run` (lo mismo que «Qué procesar»)
- `memex-extract run` · `memex-process run` (resumen + extracción) con `--max-window-size`,
  `--batching-policy grouped|per_module|all`, `--group-size`, `--route-chunk-size`, `--provider`,
  `--model`, `--codex-model`
- `memex-extract enable|disable --module <slug>` · `memex-extract modules` ·
  `memex-extract settings --routing on|off`
- `memex-llm consumers` · `memex-llm settings show` ·
  `memex-llm settings set --consumer <paso> --provider codex --fallback deepseek --deadline 900` ·
  `memex-llm health` (¿Codex responde?)

---

## 4. Multimedia y OCR (`/ocr`)

Qué hace: lee el texto de fotos, capturas, PDF y ZIP adjuntos para que un recibo o un volante
cuente igual que un mensaje escrito.

- La página muestra cada adjunto guardado con su estado de OCR (pendiente, ok, error, omitido),
  el texto que sacó el modelo al lado de la imagen original y un enlace al mensaje.
- Filtro por estado y botón **Re-OCR** para volver a leer los adjuntos de un mensaje.
- **PDF**: si trae texto, se usa ese texto y además se leen las imágenes grandes que tenga; si es
  escaneado, se leen las primeras páginas como imagen (hasta 5 páginas o 5 imágenes, ajustable).
- **ZIP**: se abren sus archivos (con topes de cantidad y tamaño) y se leen.
- **OCR transitorio**: solo se guarda el archivo original. Las páginas, imágenes internas y
  archivos de un ZIP se sacan en memoria, se leen y se descartan; queda el texto.
- **Archivos con contraseña**: se prueban las contraseñas que tengas configuradas (como secreto,
  nunca en la base). Sin la correcta, el adjunto queda en error.
- **Sin pagar dos veces**: si la misma imagen llega en dos mensajes, se reutiliza el texto ya leído.
- **Reintentos**: un fallo (red, servidor, almacenamiento) se reintenta hasta **3 veces**; después
  queda en error definitivo. Mientras un adjunto esté pendiente, su mensaje **espera** para no
  extraer datos sin ese texto.
- Una lectura cortada (el modelo no terminó) se guarda igual, pero queda marcada.
- Los adjuntos que no se guardaron igual aparecen en el texto del mensaje como una lista
  («Adjuntos: nombre (tamaño)»), para que la IA sepa qué venía.
- **En Telegram**: cuando le mandas un documento al asistente, lo guarda, lo lee y lo procesa en el
  acto, y te dice si no pudo abrirlo (por ejemplo, por contraseña).

**Por comando:**
- `memex-ocr run --limit 50 --source <id> --model <modelo>` · `memex-ocr ensure-bucket`
- `memex-reprocess --stage ocr --force --inbox <id>` (releer un mensaje)
- `memex-reprocess --stage media,ocr --only unstored-attachments` (bajar los adjuntos que faltan)

---

## 5. Reproceso: rehacer un mensaje o un grupo

Qué hace: vuelve a pasar por el pipeline mensajes que ya estaban procesados, por ejemplo después de
mejorar una regla o un prompt. Es la forma correcta de corregir: nunca se edita la base a mano.

- **Desde el detalle de un mensaje** (`/datos/<id>`): botón **Reprocesar**, eliges las etapas y si
  forzar. Corre al momento y muestra el resultado de cada etapa.
- **Por grupos**: desde «Qué procesar» (sección 3.1) o por comando.
- Etapas: `media` (vuelve a bajar adjuntos del correo), `ocr`, `classify`, `relevance`, `extract`,
  `asuntos`, `graph`. El botón del detalle ofrece solo las que aplican a ese mensaje (adjuntos,
  OCR, clasificar, extraer, grafo); relevancia y asuntos se rehacen desde «Qué procesar», por
  comando o por la API (`POST /inbox/{id}/reprocess`).
- Sin **forzar**, solo hace lo que falte. **Forzando**, rehace y reemplaza. Al rehacer asuntos
  también se olvidan los estados que esos mensajes habían producido.
- **Un solo módulo**: al forzar `extract` se puede acotar a uno o varios módulos (`--module` por
  comando, `modules` en la API). Solo esos se olvidan y se releen; lo que sacaron los demás queda
  como está. Sirve cuando cambió la forma de leer de un módulo (finanzas, por ejemplo) y no
  hace falta rehacer tareas, calendario ni lo demás, ni esperar a que terminen.
- **Volver a traer** un correo desde el servidor (cuando mejora el lector de correos): reemplaza el
  contenido guardado, pero no reprocesa; después hay que reprocesarlo.

**Por comando:**
- `memex-reprocess --stage extract,asuntos --force --inbox <id>` (repetible `--inbox`)
- `memex-reprocess --stage extract --force --inbox <id> --module finance` (releer solo ese módulo;
  repetible `--module`)
- `memex-reprocess --stage all --source <id> --since 2026-01-01 --until 2026-02-01 --limit 100`
- `memex-reprocess --stage all --only errored` (reintentar lo que falló) · `--dry-run` para solo
  listar
- `memex-inspect refetch <id>` · `memex-inspect refetch --empty --source <id>` (correos con cuerpo
  vacío)

---

## 6. Procesar y extraer un mensaje desde su detalle

Qué hace: el panel «Procesamiento por fases» del detalle de un mensaje te deja correr cada fase a
mano y ver qué salió.

- **Input al LLM**: el texto exacto que ve la IA (con OCR y lista de adjuntos).
- **Clasificación** (sin IA): botón «Clasificar» y el tier con su motivo.
- **Resumen** (IA): «Resumir» o «Rehacer».
- **Extracción** (IA): «Extraer» o «Rehacer». Muestra qué módulos se consideraron, cuáles
  realmente extrajeron algo, en cuántas llamadas (normalmente una agrupada), lo extraído con su
  evidencia y lo descartado.
- **Alcance**: «Solo este» o «Su lote» (la ventana de mensajes de la misma conversación), cuando el
  mensaje es de tier lote.
- **Traza**: cada llamada a la IA con lo que se le mandó, lo que respondió, cuánto tardó y cuánto
  costó, y el árbol de pasos de la corrida.
- **Sello de versión**: una línea «código» dice con qué versión del programa se hizo cada etapa
  (ingesta, tier, juez, extracción). Sirve para saber si un resultado raro es del código actual o
  de uno anterior. «—» es una etapa no hecha; «unknown» es una instalación sin sello.
- **Fallas**: los errores de procesamiento de ese mensaje.

---

## 7. Prompts editables (`/prompts`)

Qué hace: te deja ver y cambiar las instrucciones que recibe cada modelo de IA (extractores,
jueces, enrutador, OCR) sin tocar código ni reiniciar.

- Lista por grupo (Pipeline, Tareas, Calendario, Asuntos, Identidades, Finanzas, Hackatones,
  Relevancia, Grafo, OCR). Los modificados llevan la marca «modificado».
- También se editan los «intereses» de cada módulo, que deciden qué mensajes le llegan.
- **Editar con confirmación**: escribes el cambio y pulsas «Guardar cambios…». Un diálogo te
  muestra **qué líneas entran y cuáles salen** y te pide una **nota** (qué cambiaste y por qué).
  Nada se aplica hasta «Confirmar y aplicar».
- Avisos (sin bloquear) si el texto perdió los principios generales o el formato de respuesta.
- El cambio llega a **todos los procesos en menos de un minuto**.
- **Versiones**: cada cambio queda en el historial; «Volver a esta versión…» restaura una anterior.
- **Restablecer al código**: vuelve al texto original (el historial se conserva). Guardar un texto
  idéntico al del código equivale a restablecer.
- «Descartar edición» borra el borrador sin guardar.
- Los **principios generales** se muestran como referencia y no se editan aparte (ver sección 8).
- Antes de diagnosticar un resultado raro, conviene mirar si ese prompt está modificado.

---

## 8. Principios generales de todos los extractores

Qué hace: tres reglas que van dentro de todos los prompts que registran cosas sobre ti, para que
casos parecidos se resuelvan igual en cualquier módulo:

1. **Propio o para todos**: solo es tarea, compromiso, hito o estado tuyo lo que hiciste, decidiste
   o confirmaste, o lo que te exigen a ti con nombre. Lo que va dirigido a todos (boletines, avisos
   masivos, invitaciones abiertas) y lo que es solo ánimo o duda es información, no una acción tuya.
2. **Una cosa del mundo, un registro**: se registra la unidad que uno seguiría (un programa, una
   charla, una persona, una compra), no cada fecha o copia que la menciona.
3. **La señal pertenece al hilo**: un mensaje se interpreta dentro de su conversación; nombrar otra
   cosa de paso no cambia de qué trata, y lo que otra persona cuenta de sí misma es de ella.

- Cambiar una regla no toca lo ya extraído: hay que reprocesar esos mensajes (sección 5).

---

## 9. Bloqueo semántico (parecido por significado)

Qué hace: detecta que dos registros podrían ser la misma cosa aunque no compartan palabras (por
ejemplo, «Reclamar el documento» y «Recoger y revisar el documento»), para no duplicar.

- Usa un modelo de **embeddings local** (en tu servidor, sin internet ni costo por uso).
- **Solo propone** candidatos; quien decide siempre es el **juez** de IA. Nunca fusiona solo.
- Hoy lo usan **tareas** (tareas parecidas en el mismo asunto y tareas ya completadas) y **asuntos**
  (antes de abrir un asunto nuevo, busca si ya existe con otro nombre).
- Regla de seguridad: dos títulos con números distintos y ninguno en común no se consideran
  parecidos.
- Se puede apagar por configuración, y cada decisión del juez queda anotada con su puntaje para
  calibrar.

**Por comando:** `memex-tareas embed` (calcula los vectores de lo que ya existe, una vez) ·
`memex-tareas recheck --ids <ids>`

---

## 10. Costos de IA y precios

Qué hace: cada llamada a la IA (y cada lectura de OCR) queda registrada con tokens, costo en USD,
duración, propósito y el mensaje al que corresponde.

- El costo se calcula con una **tabla de precios por modelo** (distingue tokens en caché, sin caché
  y de salida). La tabla se puede ajustar por configuración cuando cambian los precios.
- Ves el costo en cada corrida (por etapa), en cada ventana de un lote, en cada job del scheduler,
  en el detalle de cada mensaje y, en conjunto, en **Métricas** (sección 9).
- El tope diario del procesamiento automático usa este mismo registro.
- Codex figura con costo 0 (va por suscripción).

---

## 11. Contexto web de organizaciones y productos

Qué hace: dado el nombre de una organización o un producto, trae de internet un perfil corto y
estructurado con sus fuentes. **Nunca busca personas.**

- Proveedores: Codex (con búsqueda web) y, de respaldo, Firecrawl.
- Hoy es una herramienta de consulta por comando; todavía no anota fichas automáticamente.

**Por comando:** `memex-webcontext search --name "Tienda Ejemplo" --kind organizacion` (también
`--kind producto`, `--provider`, `--json`)

---

## 12. Fallas, dead-letter y su revisión

Qué hace: evita que un mensaje que falla siempre se reintente para siempre gastando dinero.

- Si la relevancia, el resumen o la extracción fallan **3 veces** sobre el mismo mensaje, este pasa a
  **pendiente de revisión** y deja de reintentarse solo. No se descarta en silencio.
- Los ves en la **Cola de revisión** (`/revision`, sección 2), donde puedes **reencolarlo** para que
  se vuelva a intentar.
- Las fallas de cada mensaje aparecen en su detalle; «Solo con error» en «Qué procesar» o
  `--only errored` los reintenta en grupo.
- Quedarse sin saldo no cuenta como falla del mensaje: corta la corrida.
- Una falla se borra sola cuando el mensaje termina bien esa etapa, por el camino que sea (la
  corrida siguiente, un reproceso del mensaje solo, una regla que lo decide).
- En la página de inicio y en las alertas aparecen los procesos colgados o con error y lo pendiente
  de revisión.

**Por comando:** `memex-extract review` (lista lo que está en revisión) ·
`memex-extract requeue --inbox <id>`

---

## 13. `memex-inspect`: leer decisiones desde la terminal

Qué hace: consulta, sin gastar, qué decidió el sistema con cada mensaje o corrida, y lanza la
operación típica «procesa N mensajes y muéstrame qué salió».

- `memex-inspect recent --n 10 [--source <id>]`: los mensajes más nuevos con tier, veredicto del
  juez, si se extrajo, si se resolvieron personas y cuántas fallas tienen.
- `memex-inspect message <id>`: el camino de decisión de un mensaje (lo mismo que su detalle):
  veredicto y motivo, ítems con evidencia, menciones y a quién se asignaron, fallas y costo por
  etapa.
- `memex-inspect run <id> [--detail]`: una corrida de `/procesamiento`, con una línea por mensaje.
- `memex-inspect process --newest 10 --review` o `--oldest 20 --source <id> --since … --until …
  --stages classify,relevance,extract [--force] [--dry-run] [--timeout 900]`: lanza una corrida
  (esta sí gasta) y al terminar muestra el resumen.
- `memex-inspect refetch …`: vuelve a traer correos (sección 5).
- `--json` en cualquiera deja el resultado en la última línea, para scripts o el agente.

# El panel, tus datos y la observabilidad

Esta sección cubre el panel web como herramienta: cómo se navega, la página de inicio, la bandeja
cruda de mensajes (Datos) con el detalle completo de cada uno, los registros del sistema (Logs), el
gasto en IA (Métricas y costo), y lo que protege tu información: el inicio de sesión, el token de
acceso por máquina, el cofre de credenciales y la guarda de datos personales del repositorio.

El panel se presenta como «consola · debug»: casi todo aquí sirve para **mirar por dentro** qué
hizo memex y por qué. Las vistas de uso diario (asuntos, tareas, finanzas, calendario) están en sus
propias secciones.

## Navegación y controles generales

### Barra lateral

- Menú agrupado siguiendo el camino de los datos: **entran → se procesan → viven en los dominios →
  se observan**.
  - Sin encabezado (arriba): **Resumen**, **Revisión** (con un contador ámbar de lo pendiente de
    revisar) y **Notificaciones**.
  - **Ingesta**: Carga / ingesta, Filtros, Multimedia / OCR, Datos.
  - **Proceso**: Pipeline, Procesamiento, Prompts.
  - **Dominios**: Calendario, Radar, Directorio, Jerarquía, Finanzas, Bienestar, Hackatones,
    Asuntos, Tareas, Grafo.
  - **Observabilidad**: Logs, Métricas y costo, Relevancia, Calidad y precisión.
  - Sin encabezado (abajo, separado): **Cuenta**.
- Cada grupo con encabezado se **pliega** con un clic; el panel recuerda qué grupos dejaste
  plegados (en tu navegador).
- La página activa se marca con una rayita de color y el ícono resaltado.
- Al pie se ve con qué usuario estás (tu nombre o tu correo) y la marca «single-user».
- En el celular la barra se esconde: se abre con el botón de menú (☰) de la barra superior.

### Barra superior

- **Título de la página** en la que estás.
- **Buscar (Ctrl+K o ⌘K)**: abre la *paleta de comandos*. Escribes y saltas a cualquier página, o
  ejecutas acciones: refrescar datos, cambiar el tema y simular estados de la vista.
- **Rango de tiempo global**: Últimas 24 h, 7 días (por defecto), 30 días, 90 días o Todo. Lo usan
  las páginas que dependen de un periodo (por ejemplo el costo del Resumen). Queda en la dirección
  de la página (`?range=`) y se recuerda para la próxima vez.
- **Auto-refresco**: Manual (por defecto), cada 30 s, 1 min o 5 min, más un botón de «Refrescar
  ahora» y un indicador de hace cuánto se refrescó. Con la pestaña oculta no refresca, para no
  gastar. Aunque esté en Manual, los tiempos relativos («hace 3 min») siguen avanzando solos.
- **Simular estado** (ícono de matraz): muestra las vistas como si estuvieran cargando, vacías o
  con error. Es una herramienta de diseño/depuración; no cambia datos. El ícono se colorea mientras
  hay una simulación activa.
- **Campana de alertas**: junta dos cosas en una sola lista, de la más nueva a la más vieja:
  - *Alertas calculadas* en el momento a partir del estado del sistema: una fuente cuya última
    carga falló, un proceso colgado o con error (incluido el caso de saldo agotado del proveedor de
    IA cuando el error lo delata) y lo que se acumula en Revisión.
  - *Avisos guardados* de la cola de notificaciones (ver
    [Asistente y avisos](08-asistente-y-avisos.md)).
  - Punto de color por gravedad: **rojo** crítica, **ámbar** alta, **azul** informativa.
  - Un número rojo cuenta las no leídas. Clic en una alerta: la marca leída y te lleva a donde está
    el problema. «Marcar todas» las marca leídas. Los avisos guardados además se pueden
    **descartar** con la ✕.
- **Tema**: Claro, Oscuro (por defecto) o Sistema (sigue al sistema operativo, y cambia solo si
  este cambia). Se recuerda en tu navegador.

### Zona horaria

- Las fechas se muestran en la hora de tu navegador.
- En **Métricas y costo** y en **Logs** hay además un selector de zona horaria que define qué es
  «hoy» y cómo se cortan los días de los gráficos. Se autodetecta; puedes elegir otra (hay
  atajos para Bogotá, Ciudad de México, Nueva York y UTC) y el panel lo recuerda. Si vuelves a
  elegir la autodetectada, se borra la preferencia.

### Otras piezas comunes

- Las listas largas muestran un estado de carga, uno de «vacío» con una pista de qué hacer, y uno
  de error con botón para reintentar.
- Las acciones que cambian algo avisan con un mensajito emergente (éxito o error con el motivo).
- Una dirección que no existe muestra «Vista no encontrada» (404) dentro del panel.

## Inicio de sesión

- Si el panel exige sesión, al entrar sin estar identificado te lleva a **/login**.
- Ahí puedes **entrar** con correo y contraseña, o **registrarte** (correo, nombre opcional y
  contraseña de al menos 8 caracteres). Al terminar vuelves al Resumen.
- En modo de desarrollo (sin autenticación obligatoria) no hay pantalla de login: el panel entra
  directo como el único usuario.
- No hay botón de «cerrar sesión» ni de «cambiar contraseña» en el panel: solo por la API
  (`POST /auth/logout`, `POST /auth/change-password`; ver
  [Empezar y conectar tus fuentes](01-empezar-y-fuentes.md#entrar-al-dashboard)).

## Resumen (página de inicio, `/`)

Para qué sirve: ver el estado del sistema de un vistazo: lo que pide tu atención, cuánto se está
gastando en IA y qué tan al día está cada flujo.

- **Aviso crítico**: si hay una alerta crítica sin leer, aparece arriba en una franja roja; clic
  para ir al problema.
- **Cuatro contadores** (cada uno es un enlace):
  - *Pendiente de revisión*: lo que espera en Revisión (fallas definitivas y conflictos de
    calendario). Lleva a /revision.
  - *Bandeja pendiente*: mensajes aún sin procesar. Lleva a /datos.
  - *Bandeja con error*: mensajes cuyo procesamiento falló. Lleva a /datos.
  - *Procesos colgados*: procesos que llevan más de 30 minutos «en curso». Lleva a /pipeline.
- **Costo de IA del rango**: las mismas tarjetas de costo de Métricas (ver abajo), atadas al rango
  global de la barra superior.
- **Lo último que requiere atención**: las 5 alertas más recientes, con el mismo código de colores
  de la campana. Si no hay, dice «Todo en orden».
- **¿Qué tan actual es lo que veo?**: antigüedad de la última actividad de cada fuente y de cada
  proceso. **Verde** menos de 6 h, **ámbar** menos de 24 h, **rojo** 24 h o más.

## Datos (`/datos`): la bandeja cruda

Para qué sirve: ver **todos** los mensajes que entraron, tal como llegaron, sin escribir consultas.
Es el punto de partida para entender qué pasó con cualquier correo, chat o publicación.

### La lista

- **Chips de fuente** arriba: «Todas» y una por cada fuente, con su ícono y cuántos mensajes tiene,
  ordenadas de la que más tiene a la que menos. Si tienes dos fuentes del mismo tipo (por ejemplo,
  dos buzones de correo), el chip muestra el nombre de la cuenta para distinguirlas.
- **Buscador**: filtra por remitente, asunto o texto. Ojo: busca **solo entre lo ya cargado**; el
  contador lo aclara («12 coinciden entre 500 cargados»).
- **Contador honesto**: cuánto hay cargado frente al total de esa fuente («500 de 3.200
  mensajes»).
- **Orden y agrupación**: de lo más nuevo a lo más viejo, con separadores por día («hoy», «ayer»,
  fechas) y cuántos mensajes hay en cada día.
- **Carga infinita**: al acercarte al final trae los siguientes más antiguos (o con el botón
  «Cargar más antiguos»). Tras unos 6.000 mensajes cargados se detiene y te sugiere filtrar por
  fuente o buscar.
- **Filas según el tipo**:
  - *Correo*: ícono de la fuente, remitente, asunto y un pedacito del texto.
  - *Chat o red social*: una sola línea compacta con las iniciales del remitente, el grupo o
    cuenta y el texto (o «[foto]», «[audio]», etc. si es solo multimedia).
  - En ambos: íconos de los tipos de adjunto (hasta 4 y «+N»), la etiqueta de **tier** (Lista
    negra / Lote / Individual) y hace cuánto llegó.
- **Los filtros viven en la dirección** (`?source=…&q=…`): si abres un mensaje y vuelves, la lista
  regresa **con el mismo filtro y en la misma posición** del scroll. La página de Carga usa esto
  para enlazar directo a los mensajes de una fuente.

### El LED de estado de cada mensaje

Cada fila lleva un puntito de color (en el correo, en la esquina del ícono). Al pasar el mouse dice
el estado exacto. Refleja lo que **realmente** pasó en el procesamiento, no solo el tier:

| Color | Estado | Qué significa |
|---|---|---|
| 🔴 Rojo (parpadea) | Error al procesar | El procesamiento falló; abre el mensaje para ver el error. |
| 🟢 Verde | Procesado | Se resumió o se le extrajeron datos. Si venía de la lista negra y el portero lo rescató, dice «Procesado · rescatado de lista negra». |
| 🟠 Ámbar | Relevante · sin procesar | El portero dijo que vale la pena, pero aún no se procesó (si era de lista negra: «Rescatado · sin procesar»). |
| 🟠 Ámbar | Relevancia sin decidir · sin procesar | El portero quedó en duda; espera tu decisión. |
| 🟠 Ámbar | Clasificado · sin procesar | Tiene tier pero todavía no pasó por el portero. |
| ⚪ Gris | Descartado (no relevante) | El portero decidió no procesarlo. Se guarda pero no se gasta en él. |
| ⚪ Gris | Ignorado (lista negra) / Lista negra · sin veredicto | Correo masivo que por defecto no se procesa. |
| 🔵 Gris azulado | Sin clasificar | Recién entró; aún no tiene tier. |

(Qué son el tier, la lista negra y el portero: ver [Filtros y relevancia](02-filtros-y-relevancia.md).)

**Por comando:**

- `memex-inspect recent` — los mensajes más nuevos con su estado (`--source <id>` para una fuente,
  `--json` para salida de máquina).

## Detalle de un mensaje (`/datos/:id`)

Para qué sirve: responder «¿qué hizo memex con este mensaje y por qué?». Muestra el mensaje, todo
lo que se le hizo, lo que costó, y te deja corregir o rehacer cada paso.

### Encabezado y navegación

- **Volver a Datos** con el mismo filtro y posición de donde saliste.
- **Anterior / Siguiente** (o las flechas ← →): recorren los mensajes en el mismo orden y filtro de
  la lista, sin volver a ella. Al pasar el mouse dice cuál es el vecino.
- Número del mensaje, fuente, identificador externo, cuándo ocurrió y cuándo se recibió.
- **Sello de versión del código**: qué versión de memex hizo cada etapa (ingesta, tier, portero,
  extracción). Responde «¿esto lo produjo el código actual o uno viejo?». Si todas coinciden, se
  muestra una sola vez; «—» es una etapa sin hacer o anterior al sello.
- **Línea del portero de relevancia**: la conclusión (Relevante / No relevante / Relevancia en
  duda), cómo se decidió (regla, juez de IA o a mano), el motivo, y si fue una regla, un enlace a
  ella en Filtros.

### Camino de procesamiento (riel)

Una línea de etapas que dice de un vistazo qué le falta al mensaje y en qué orden:
**Ingesta → Adjuntos → Clasificación → Relevancia → Ruteo → Extracción → Identidades → Grafo**.

- Nodo con ✓: hecho. LED que late: lo **siguiente** (clic para saltar a esa fase). Hueco:
  pendiente. Hueco punteado: no aplica o no se registra por mensaje. **Rojo**: falló. **Ámbar en
  pausa**: espera tu decisión (relevancia en duda).
- La línea entre etapas es llena y verde si el flujo siguió, punteada si se detuvo, roja si la
  siguiente falló.
- Cada etapa muestra su dato clave (por ejemplo «juez de IA · relevante»), cuándo corrió y, si gastó
  IA, su costo. Si algo falló, lo marca y no propone «siguiente» hasta arreglarlo.
- El Grafo aparece como «sin traza por mensaje»: hoy no se registra qué relación salió de qué
  mensaje.

### Contenido

- **Correo**: remitente, asunto y el cuerpo plegable (plegado muestra un avance con degradado).
- **Chat o red social**: el mensaje en línea con su grupo o cuenta, tipo de chat, «reenviado de…»,
  «en respuesta a otro mensaje», el pie de la foto y un enlace «ver post» si aplica.
- **JSON crudo**: un interruptor muestra el mensaje tal como se guardó (el *payload*).
- **Adjuntos** (columna derecha), por cada archivo:
  - Tipo, tamaño y estado de OCR (OK, error, pendiente, o «no pasó por OCR» si el tipo no se
    soporta).
  - **Previsualizar** (imágenes y PDF) y **descargar** el original.
  - El **texto que leyó el OCR** (plegado por defecto).
  - Marcas: transcripción *truncada*, imágenes *omitidas por el tope* de un PDF, *dedup* (la misma
    imagen ya se había leído, sin costo).
  - Para un ZIP, la lista de archivos internos y cuáles se saltaron.
  - Adjuntos que el correo **declara pero no se guardaron** (la fuente tenía apagada la descarga de
    adjuntos, o el correo entró antes de activarla): se muestran igual, con la explicación.
  - Detalle del OCR en [Procesamiento](03-procesamiento.md).

### Lote de procesamiento (ventana)

- Si el mensaje se procesa junto con otros (tier Lote), un panel muestra **los mensajes que se
  resumieron juntos** con el actual resaltado («este mensaje»). Explica por qué un resumen menciona
  cosas que no están en este mensaje: el resumen es de la ventana entera.
- Los chats se ven como conversación (burbujas agrupadas por remitente y día); los correos, como
  filas compactas.
- Si todavía no se resumió, muestra la ventana que armaría hoy «Resumir su lote».

### Procesamiento por fases

- **Alcance**: «Solo este» o «Su lote» (este último solo si el mensaje tiene lote). Cambia qué
  procesan los botones y qué muestra la traza.
- **Entrada a la IA**: plegable con el texto exacto que ve el modelo (cuerpo + lista de adjuntos +
  OCR), para auditar.
- **Clasificación** (sin IA): el tier y la regla que lo decidió, o botón **Clasificar**.
- **Resumen** (IA): el texto del resumen (avisa si es el resumen de todo el lote), cuándo corrió, y
  botones **Resumir** / **Rehacer**.
- **Extracción** (IA, por defecto una sola llamada para todos los módulos):
  - Qué módulos se *consideraron* y cuáles *extrajeron* de verdad, y en cuántas llamadas.
  - Cada dato extraído con su evidencia (la frase del mensaje de donde salió): movimientos de dinero
    (monto, contraparte, fecha, rubro), eventos de calendario, hackatones y personas mencionadas
    (con cómo se resolvieron).
  - «Procesado · sin datos relevantes» si no había nada que sacar.
  - Botones **Extraer** / **Rehacer**. Cada acción avisa cuántas llamadas hizo y cuánto costó.
- **Traza de ejecución** (columna derecha): un árbol plegable de todo lo que pasó al procesar el
  mensaje: módulos, pasos, decisiones, entidades creadas, avisos y errores, y **cada llamada a la
  IA** con su entrada, su respuesta (formateada si es JSON), tokens, costo y duración. Tiene
  «expandir/colapsar todo». Si el mensaje se procesó antes de que existiera la traza, lo dice y
  sugiere re-extraer.

### Acciones sobre el mensaje

- **Filtro** (menú): reasignar el tier (Individual / Lote / Lista negra), **bloquear al remitente**
  (crea una regla de filtro activa) o re-clasificar. Son inmediatas. Detalle en
  [Filtros y relevancia](02-filtros-y-relevancia.md).
- **Relevancia** (marca manual): «Es relevante» / «No es relevante» / «Quitar marca». Tu marca gana
  sobre la decisión automática **solo para este mensaje** y alimenta la métrica por remitente; no
  bloquea al remitente ni toca filtros. El botón se pinta verde (relevante) o ámbar (no relevante).
- **Reportar** (feedback): anotas qué salió mal con una categoría y una nota opcional:
  - No registró todos los datos importantes.
  - No destacó / notificó algo importante.
  - Resumen incorrecto o incompleto.
  - Extracción incorrecta.
  - OCR / adjunto mal leído.
  - Otro.

  Solo **registra** el problema; no corrige nada. Luego lo revisas en Calidad y precisión, donde lo
  marcas como revisado o descartado (ver [Filtros y relevancia](02-filtros-y-relevancia.md)).
- **Reprocesar**: eliges qué etapas rehacer, que corren en orden: traer adjuntos que faltan, re-OCR,
  re-clasificar, re-extraer (módulos) y re-tejer el grafo. Solo aparecen las que tienen sentido
  para ese mensaje. Con **Forzar** rehace también lo ya hecho; sin él, salta lo completado. Puede
  costar IA/OCR.
- **Ver en grafo**: abre el grafo con lo que produjo este mensaje (ver
  [Personas y grafo](07-personas-y-grafo.md)).

**Por comando:**

- `memex-inspect message <id>` — el camino de decisión de un mensaje en texto.
- `memex-inspect refetch <ids…>` — vuelve a traer mensajes desde su buzón y refresca su contenido
  (`--empty` para todos los correos que llegaron sin cuerpo, `--dry-run` para solo ver cuáles).
- `memex-reprocess --inbox <id> --stage <etapas|all>` — reprocesa uno o varios mensajes, o una
  selección (`--source`, `--since`, `--until`, `--only`, `--limit`, `--force`, `--dry-run`).

## Logs (`/logs`)

Para qué sirve: ver los eventos del sistema para depurar. Todo lo que memex registra queda guardado
en la base y se consulta aquí.

### Pestaña «Stream de eventos»

- **Rango y zona horaria** propios: Hoy, 7, 30, 90 días, Todo, o fechas «desde/hasta».
- **Resumen del stream** arriba: total de eventos, errores, tasa de error, latencia p95 (si hay),
  un histograma de total contra errores en el tiempo, y los cortes **por nivel**, **top eventos** y
  **top loggers**. Si se perdieron eventos por saturación, lo avisa con una etiqueta roja.
- **Filtros**: nivel (Debug, Info, Warning, Error, Critical), logger y evento, cada uno con
  opción de **ver solo** ese valor o **excluirlo**; más una búsqueda de texto.
- **Tail en vivo**: muestra lo más nuevo primero y se actualiza con el auto-refresco.
- **Cada línea**: nivel con color (gris debug, verde info, ámbar warn, rojo error/crit), evento,
  logger, hace cuánto, y etiquetas de correlación (petición, corrida de carga, fuente, mensaje). Clic
  en la línea muestra todos los campos y el error si lo hubo.
- **Seguir un hilo**: clic en la etiqueta de la petición filtra todos los eventos de esa misma
  petición (por ejemplo, todo lo que pasó al procesar un mensaje). Desde Carga, «Corridas de
  ingesta» enlaza a los logs de una corrida concreta. Ambos filtros se quitan con una ✕.
- Paginación con el total real (no se corta en silencio).

### Pestaña «Observabilidad»

- Línea de tiempo de lo que el pipeline dejó registrado: cargas de fuentes, corridas de procesos,
  fallas y eventos de calendario, de lo más reciente a lo más viejo. Se refresca con la barra
  superior.

## Métricas y costo (`/metricas`)

Para qué sirve: saber **cuánto gastas en IA, en qué y por qué**, y cazar llamadas caras, lentas o
con error. Los costos se calculan con una tabla de precios local por modelo.

- **Rango propio**: Hoy, 7, 30 (por defecto), 90 días, Todo, o fechas a medida, con su zona
  horaria. Filtra toda la página.
- **Tarjetas de costo**: gasto total (con variación contra el periodo anterior y el valor exacto),
  número de llamadas, tokens (entrada + salida), porcentaje servido desde caché, costo promedio
  por llamada, y errores (con su porcentaje).
- **Gasto en el tiempo**: área apilada por día y por módulo.
- **A dónde va el gasto**: por módulo (quién consume: resumen, extracción, relevancia, OCR…) y por
  modelo, con tokens, costo y costo por 1.000 tokens. Un modelo sin precio en la tabla se marca en
  ámbar (su costo saldría en 0).
- **Gasto por fuente**: cuánto costó cada fuente. Lo que no viene de una fuente (por ejemplo el
  calendario) aparece aparte para que no se pierda.
- **Matriz fuente × módulo**: qué etapa gasta en qué fuente, con intensidad de color.
- **Llamadas más caras** y **más lentas** del rango.
- **Errores recientes**: llamadas fallidas con su mensaje de error.
- **Auditoría de llamadas**: la tabla de todas las llamadas, con búsqueda (mensaje, petición,
  modelo, propósito), filtros por estado (OK / Error / Filtrado), módulo, modelo y fuente (ver solo
  o excluir), orden por hora, costo o latencia, y enlace al mensaje para ver su traza. Las llamadas
  que cubren un lote entero se marcan «batch». Lo que respondió la IA en una llamada se ve en la
  traza del mensaje; sin pantalla propia, también por la API `GET /metrics/llm/calls/{id}` (la fila
  de la llamada más el texto crudo de la respuesta).
- **Costos de ingesta (Apify)**: lo que cobró el servicio de lectura de redes sociales por cada
  corrida: gasto, corridas, publicaciones leídas y nuevas, corridas con error, cuentas seguidas,
  tendencia por plataforma, gasto por fuente y por cuenta, y las últimas corridas. Aquí el monto
  lo reporta el proveedor (incluye pruebas y corridas fallidas, que también cobran).

**Precios:** vienen de una tabla interna por modelo (con la tarifa reducida de horas valle cuando
el proveedor la tiene) y se pueden sobrescribir o ampliar con la variable `MEMEX_LLM_PRICING`.
Qué modelo usa cada consumidor se configura en [Procesamiento](03-procesamiento.md).

## Seguridad

### Quién puede entrar

- **Modo desarrollo** (autenticación no obligatoria): todo el panel y la API responden como el
  único usuario, sin login.
- **Modo protegido** (autenticación obligatoria): cada petición debe traer una de dos cosas:
  - **Sesión del panel**: la que obtienes en /login. Viaja en una cookie que el navegador no deja
    leer a los scripts y dura 14 días. En la base solo se guarda una huella de ella, así que una
    fuga de la base no permite suplantarte. Cerrar sesión la borra.
  - **Token de API** (`MEMEX_API_TOKEN`): para máquinas y comandos (el cliente local, scripts).
    Se envía como `Authorization: Bearer <token>`. Sin token responde 401; con uno inválido, 403.
- Las contraseñas se guardan con un hash lento (Argon2id). Si pides entrar con un correo que no
  existe, la respuesta tarda lo mismo, para que no se pueda averiguar qué correos están
  registrados.
- Cada petición deja en los logs a qué usuario pertenece.

### El cofre de credenciales

- Las contraseñas y llaves de tus cuentas conectadas (correo, etc.) se guardan **cifradas** en la
  base: cada usuario tiene su propia llave, y esa llave está a su vez cifrada con una **llave
  maestra del servidor** (`MEMEX_SECRET_KEY`), que vive fuera de la base.
- Tu contraseña del panel **no** cifra nada: por eso cambiarla o restablecerla no hace perder las
  credenciales, y la carga automática funciona sin que nadie tenga la sesión abierta.
- Los secretos nunca se escriben en los logs y solo se descifran dentro del servidor. Las llaves
  de API de servicios externos no se guardan en la base (van por variables de entorno).
- Cómo se agregan las cuentas: [Empezar y conectar tus fuentes](01-empezar-y-fuentes.md).

### Salud del servicio

- `/healthz` (¿está vivo?), `/readyz` (¿puede atender?) y `/version` (qué versión corre). No piden
  sesión; sirven para monitoreo.
- **Lista de todo el API:** `http://localhost:8787/docs` muestra cada ruta con sus parámetros y
  permite probarla desde el navegador (también `/redoc`). Las rutas que no tienen pantalla en el
  panel se mencionan en la sección de cada función, como «Por API».

## Privacidad del repositorio

Para qué sirve: que el código de memex se pueda compartir sin filtrar datos de tu vida. La regla es
que el repositorio describe **categorías, nunca casos reales**: ni nombres, correos, teléfonos, ids
de chats, organizaciones o programas reales, ni como ejemplo ni en pruebas.

- **Lista externa de términos prohibidos**: un archivo fuera del repositorio
  (`~/.memex/personal-denylist.txt`, o el que indique `MEMEX_PERSONAL_DENYLIST`). Un término por
  línea; `#` para comentarios; `re:` para una expresión regular; lo demás se compara por palabra
  completa sin importar mayúsculas. Está afuera a propósito: adentro sería justo lo que no se
  quiere publicar. Si no existe (otra máquina), la guarda deja pasar con un aviso.
- **Guarda antes de cada commit**: revisa los archivos que vas a guardar contra la lista; si
  encuentra algo, el commit falla y muestra `archivo:línea: término`. Junto a ella corre otra guarda
  que busca secretos (tokens, llaves).
- **Prompts**: una prueba verifica que ninguna instrucción a la IA nombre marcas ni nada de la lista.
- **Cómo escribir ejemplos**: nombres inventados, correos `@example.com`, teléfonos
  `+57 300 000 00xx`, organizaciones genéricas («el instituto»). Si un caso real inspiró una regla,
  se cuenta la **forma** del caso, no los nombres.
- Cualquier dato nuevo que no quieras ver publicado: agrégalo a la lista externa.

**Por comando:**

- `uv run python scripts/check_personal_data.py <archivos>` — revisa archivos concretos.
- `uv run python scripts/check_personal_data.py --all` — revisa todo el repositorio.

## Páginas de otras secciones

- Revisión, Filtros, Relevancia, Calidad y precisión → [Filtros y relevancia](02-filtros-y-relevancia.md).
- Cuenta, Carga / ingesta → [Empezar y conectar tus fuentes](01-empezar-y-fuentes.md).
- Pipeline, Procesamiento, Prompts, Multimedia / OCR → [Procesamiento](03-procesamiento.md).
- Calendario, Radar → [Calendario, radar y lugares](04-calendario-radar-lugares.md).
- Asuntos, Tareas → [Asuntos y tareas](05-asuntos-y-tareas.md).
- Finanzas, Bienestar, Hackatones → [Finanzas, bienestar y hackatones](06-finanzas-bienestar-hackatones.md).
- Directorio, Jerarquía, Grafo → [Personas y grafo](07-personas-y-grafo.md).
- Notificaciones → [Asistente y avisos](08-asistente-y-avisos.md).

# Empezar y conectar tus fuentes

Esta sección explica qué es memex, cómo se enciende y cómo se entra al dashboard, y después recorre
todo lo relacionado con **traer datos**: la página Cuenta (`/cuenta`), cada tipo de fuente (correo,
Outlook desde tu PC, Telegram, WhatsApp, Notion, redes sociales, documentos, ubicación) y la página
Carga (`/carga`), con sus herramientas de importación histórica y de reparación.

## Qué es memex

- memex junta en un solo lugar lo que ya pasa por tus canales: correo, chats, calendarios,
  extractos bancarios, documentos, fotos y notas.
- Todo lo que entra queda primero como un **mensaje** en la bandeja de entrada (el «inbox»). Después
  el procesamiento lo lee y lo convierte en cosas útiles: tareas, eventos de calendario, personas y
  organizaciones, movimientos de finanzas y «asuntos» (los temas o iniciativas que estás viviendo).
- Esta sección cubre solo la primera mitad: cómo entran los datos. Cómo se procesan y qué ves
  después está en las secciones siguientes.
- Cada **fuente** es una «receta de descarga» concreta (por ejemplo, «tu Gmail», «tus grupos de
  Telegram»). Una **cuenta** es la credencial con la que esa fuente entra al proveedor. Una cuenta
  puede tener su fuente creada automáticamente (Gmail, Telegram, WhatsApp) o por API (IMAP con
  contraseña, redes, Notion).
- Tipos de fuente que existen hoy: correo (IMAP/Gmail y Outlook de escritorio), chat (Telegram y
  WhatsApp), redes sociales (Instagram, Facebook, X), notas (Notion) y documentos (subida, bot,
  consola y carpeta vigilada).

## Encender memex

**Qué hace:** memex corre como un conjunto de contenedores Docker en tu PC (base de datos,
almacenamiento de archivos, API, dashboard y varios procesos de fondo).

- **Piezas:** base de datos Postgres, almacenamiento de archivos (MinIO, para adjuntos y fotos),
  el API (puerto 8787), el dashboard (puerto 5173) y cuatro procesos de fondo opcionales: el
  agendador de procesamiento, el agendador de ingesta, el asistente de Telegram y las
  notificaciones.
- **Qué procesos de fondo entran:** cada uno es un perfil de Docker (`scheduler`,
  `ingest-scheduler`, `assistant`, `notifications`); la variable `COMPOSE_PROFILES` del archivo
  `.env` dice cuáles se levantan. Sin ella, solo arrancan el API, el dashboard, la base y MinIO.
- Hay además una segunda base (`postgres-test`) que solo usan las pruebas automáticas del código;
  no guarda tus datos.
- **Arranque automático:** Docker Desktop arranca al iniciar sesión en Windows y levanta solos los
  contenedores. Un reinicio del PC no requiere ningún comando.
- **Levantar o recrear** (solo cuando cambia el código o un secreto): `.\scripts\memex_up.ps1`
  (o `-Build` para reconstruir las imágenes). El script inyecta los secretos desde Doppler, sella la
  versión del código y arma los procesos de fondo elegidos.
- **Cuidado:** no uses `docker compose up -d` a secas mientras los contenedores existan; recrearía
  los contenedores sin secretos (el bot y el asistente quedarían caídos). Usá siempre el script.
- **Procesos de fondo en reposo:** los agendadores arrancan, pero no hacen nada hasta que prendés su
  interruptor (ingesta en `/carga`, procesamiento en `/procesamiento`, notificaciones por su CLI).
- **Comprobar que está vivo:** `docker compose ps` (todos «Up»), la dirección
  `http://localhost:8787/version` (versión del código que corre) y `http://localhost:5173` (el
  dashboard). También existen `/healthz` y `/readyz` para chequeos rápidos.
- **Nada corre con el PC dormido:** memex vive en tu máquina; si el PC está apagado o suspendido,
  no se trae ni se procesa nada hasta que vuelva.
- El paso a paso completo y los problemas conocidos están en `docs/runbooks/arranque-memex.md`.

Por comando: `.\scripts\memex_up.ps1 [-Build]`, `docker compose ps`, `docker compose restart`.

## Entrar al dashboard

**Qué hace:** el dashboard es la cara visual de memex, en `http://localhost:5173`.

- **Iniciar sesión** con email y contraseña («Entrar»).
- **Crear cuenta** la primera vez («¿No tenés cuenta? Registrate»): email, nombre opcional y
  contraseña de al menos 8 caracteres. Al registrarte se prepara tu **vault** (la caja fuerte
  cifrada donde se guardan las credenciales de tus cuentas).
- La sesión queda abierta en el navegador; el API también ofrece cerrar sesión y cambiar la
  contraseña (por ahora sin botón en el dashboard): `POST /auth/logout` y
  `POST /auth/change-password` (contraseña actual y nueva). `GET /auth/me` dice con qué usuario
  estás.
- memex está pensado para un solo usuario, pero todos los datos van separados por usuario desde el
  primer día.

## Página Cuenta (`/cuenta`)

**Qué hace:** acá conectás las cuentas externas de las que memex trae datos y guardás sus
credenciales. Es el primer lugar al que ir para sumar una fuente nueva.

### Cuentas e ingestores

- **Agregar cuenta:** elegís un **alias** (cómo la vas a reconocer, p. ej. «correo-personal») y un
  **proveedor**: IMAP (correo), Telegram, WhatsApp, Instagram, Facebook, X / Twitter o Notion
  (notas).
- **Alias editable:** tocá el nombre de la tarjeta para renombrarla; el alias es el rótulo con el
  que la fuente aparece en el resto del dashboard.
- **Credenciales (vault cifrado):** cada proveedor pide las suyas, que se pegan en la tarjeta y se
  guardan **cifradas**. La pantalla solo muestra los últimos 4 caracteres.
  - IMAP: usuario (email) y contraseña de aplicación.
  - Telegram: `api_id`, `api_hash` y teléfono.
  - Instagram, Facebook, X: token de Apify.
  - Notion: token de integración.
  - WhatsApp: no pide credenciales (se vincula como dispositivo, ver más abajo).
- **Origen de cada credencial:** si una credencial no está en el vault pero el servidor la recibe
  como variable de entorno (por ejemplo desde Doppler), la tarjeta dice «vía env». Si está en ambos
  lados, gana el vault.
- **Quitar una credencial:** ícono de papelera junto a ella.
- **Eliminar la cuenta:** papelera de la tarjeta (pide confirmación). Las fuentes que la usaban
  quedan desvinculadas, no se borran.
- **Correo de la cuenta:** cuando la cuenta se conectó con Google, debajo del alias aparece el
  buzón real.

### Conectar con Google (Gmail)

- En una cuenta de correo, **«Conectar con Google»** abre el permiso de Google. Al volver, memex
  guarda el acceso cifrado y **deja creada la fuente de Gmail** (bandeja de entrada), lista para
  traer. Ves un aviso «Google conectado».
- **Reconectar:** botón discreto si todo está bien (por si cambiás de buzón o querés renovar el
  permiso); botón rojo **«Reconectar con Google»** cuando el acceso caducó o fue revocado.
- La fila «acceso OAuth de Google» dice «conectado» o «caducado»; su papelera quita el acceso y la
  cuenta vuelve a «Conectar con Google».

### Estado de salud y «Validar»

- Cada tarjeta muestra un estado: **OK**, **degradada**, **con error** o **sin validar**.
- Debajo, una línea dice de dónde sale ese estado: de la **última ingesta** («según la ingesta de
  hace 2 h») o de la **última validación**, con el detalle del problema si lo hubo.
- **Validar** prueba las credenciales contra el proveedor en ese momento (en redes sociales no
  gasta: solo verifica el token). Para WhatsApp mira si el dispositivo sigue vinculado y conectado.
- Si la evidencia es vieja, la tarjeta no se pinta verde: muestra «sin verificar» y se revalida
  sola al abrir la página.
- Para validar, la cuenta necesita una fuente vinculada; si no, lo avisa.

### Telegram: «Conectar / Chats»

Ver la sección [Telegram](#telegram). El asistente de conexión vive en la tarjeta.

### WhatsApp: «Vincular / Chats»

Ver la sección [WhatsApp](#whatsapp). El asistente de vinculación vive en la tarjeta.

### Cliente local (ingesta desde tu PC)

- Tarjeta con los tres pasos para conectar el programa que corre en tu PC (ver
  [Outlook y el cliente local](#outlook-y-el-cliente-local)): el comando para conectarlo (con botón
  de copiar), cómo instalar un plugin y cómo dejarlo corriendo.
- Indica si el servidor exige token para conectarse.
- Muestra el comando de **importación histórica** (backfill) y enlaza a la cobertura en `/carga`.
- **Clientes detectados:** lista las fuentes que ya recibieron datos de un cliente local.

### Paneles informativos

- La página también trae tarjetas de referencia: usuario, acceso al API, acceso del cliente local,
  cuentas de calendario conectadas y la hoja de ruta de acceso (API + CLI hoy; un agente y una app
  móvil como vías de ingesta futuras). Son ilustrativas: el estado real de las cuentas está en
  «Cuentas e ingestores».

Por comando: la gestión de cuentas se hace desde el dashboard (o por el API `/accounts`).

## Correo por IMAP y Gmail

**Qué hace:** trae los correos de uno o más buzones y guarda cada correo como un mensaje, con sus
adjuntos.

- **Gmail:** la vía recomendada es «Conectar con Google» en `/cuenta`, que crea la fuente sola.
- **Otro proveedor IMAP:** creá una cuenta IMAP, cargá usuario y contraseña de aplicación y creá la
  fuente (servidor, puerto y carpetas a seguir) por el API.
- **Qué trae:** solo lo nuevo desde la última vez (cada carpeta recuerda hasta dónde llegó), o
  descargas históricas por rango de fechas o «últimos N» desde `/carga`.
- **Duplicados:** un correo ya guardado no se vuelve a insertar.
- **Filtros:** durante la carga algunos correos se descartan por las reglas de filtrado; aparecen
  en el contador «filtrados». Las reglas se explican en la sección de filtros y relevancia.
- **Límite conocido:** el mismo correo recibido en dos cuentas distintas entra dos veces.

Por comando: `memex-imap run [--source-id N]` (una pasada), `memex-imap authorize --source-id N`
(permiso OAuth por consola, una sola vez).

## Outlook y el cliente local

**Qué hace:** el cliente local es un pequeño programa que corre en tu PC y **empuja** datos a memex
desde lugares a los que el servidor no puede llegar: el Outlook de escritorio ya abierto con tu
cuenta de trabajo o estudio, un IMAP institucional o una carpeta de documentos.

- **Conectar:** `memex-local-client connect <url>` (añadí `--token` si el servidor lo pide).
  Alternativa guiada: `memex-local-client setup`, que conecta e instala un plugin en un solo paso.
- **Plugins incluidos:**
  - `outlook-desktop`: lee la bandeja de entrada del Outlook de escritorio con la sesión ya iniciada;
    no pide contraseñas. Outlook tiene que estar abierto.
  - `imap-university`: un IMAP institucional leído desde tu PC (contraseña u OAuth).
  - `carpeta`: los documentos que dejes en una carpeta (ver [Documentos](#documentos)).
  - `selftest`: manda correos de prueba inventados para comprobar que la conexión funciona.
- **Plugins sin recompilar:** se instalan, habilitan, deshabilitan y desinstalan por comando; cada
  uno tiene su propio archivo de configuración (por ejemplo, cuántos correos por corrida o cuántos
  días traer la primera vez).
- **Dejarlo corriendo:** `daemon start` corre los plugins según su intervalo (por ejemplo, cada
  5 minutos).
- **Arranque automático en Windows:** `autostart enable` lo registra como tarea programada al
  iniciar sesión o, sin permisos de administrador, en la carpeta de Inicio. `autostart status` dice
  cuál quedó; `autostart disable` quita ambos.
- **Importación histórica:** `backfill <plugin> --months 6` (o `--days`, `--since`, `--until`)
  trae meses de historia sin tocar el avance normal y sin duplicar. Probá antes con `--dry-run`
  para ver el volumen. El avance se ve en `/carga` → cobertura.
- **Diagnóstico:** `doctor` revisa conexión y plugins; `status` y `runs` muestran las últimas
  corridas.
- **Plugin actualizado:** si cambia el código de un plugin, hay que reinstalarlo para que el
  cliente tome la versión nueva.
- Las fuentes que alimenta el cliente local no se pueden «traer ahora» desde el dashboard: llegan
  solas cuando el cliente corre.

Por comando: `memex-local-client connect|setup|doctor|status|runs`,
`memex-local-client daemon start`, `memex-local-client autostart enable|disable|status`,
`memex-local-client backfill <plugin> --months N [--dry-run]`,
`memex-local-client plugin list|install|enable|disable|uninstall|doctor|authorize`.

## Telegram

**Qué hace:** usa tu propia cuenta de Telegram para traer los mensajes de los **grupos, supergrupos
y canales que elijas**. Los chats privados nunca entran.

- **Conectar:** en `/cuenta`, cuenta Telegram con `api_id`, `api_hash` y teléfono → **«Conectar /
  Chats»** → escribís el código que te llega → si tenés verificación en dos pasos, tu contraseña.
- **Elegir chats:** la misma ventana lista tus grupos y canales. Marcás los que entran y, en
  supergrupos con temas, podés acotar a **temas** concretos («todos los temas» si no marcás
  ninguno). «Refrescar» vuelve a leer la lista; «Guardar selección» la aplica.
- **Naturaleza de cada chat** (cambia qué se extrae después, sin volver a descargar):
  - **anuncios** (por defecto): una comunidad; solo interesan los anuncios del organizador.
  - **programa**: algo en lo que participás un tiempo (un curso, una cohorte, un viaje).
  - **íntimo**: un grupo cercano (familia, amigos, equipo).
- **Primera vez:** trae unos 6 meses hacia atrás, no todo el historial.
- **Cada pasada vacía el chat:** trae lo pendiente de cada grupo en lotes hasta ponerse al día (con
  un tope por corrida).
- **Chats en vivo:** un chat se puede marcar para recibir sus mensajes al instante en vez de esperar
  a la próxima pasada (por comando: `memex-telegram set-chats … --streaming`). Los escucha el
  propio API mientras corre; arma la lista al arrancar, así que un chat recién marcado empieza a
  escucharse después de reiniciar el API.
- Traer Telegram a demanda solo admite modo incremental (lo nuevo).

Por comando: `memex-telegram auth --source-id N` (inicio de sesión por consola),
`memex-telegram discover --source-id N` (lista tus chats), `memex-telegram set-chats --source-id N
--chat-ids=… --mode programa` (misma selección que en el dashboard), `memex-telegram run`,
`memex-telegram listen` (ver mensajes en vivo, sin guardar; para pruebas).

## WhatsApp

**Qué hace:** memex se vincula a tu WhatsApp como un **dispositivo vinculado**, igual que WhatsApp
Web. Recibe mensajes en vivo y el tramo de historial que WhatsApp mande al vincular. **Nunca envía
nada.**

- **Riesgo asumido:** es un cliente no oficial; WhatsApp puede mostrar avisos o suspender la cuenta.
- **Vincular:** en `/cuenta`, cuenta WhatsApp (sin credenciales) → **«Vincular / Chats»** → tu número
  con indicativo del país, sin «+» → **Pedir código** → en el teléfono: Dispositivos vinculados →
  Vincular un dispositivo → Vincular con número de teléfono → escribís el código (dura pocos
  minutos).
- **Estado:** la ventana muestra si está vinculado, conectado, sin conexión o suspendido, y el
  último error.
- **Corre dentro del API:** la conexión la mantiene el propio API; al arrancar (o tras un reinicio
  del PC) reconecta solo las cuentas ya vinculadas, sin volver a pedir código.
- **Catálogo de chats:** cada chat y grupo que la sesión fue viendo, con cuántos mensajes y hasta
  qué fecha. Por chat: incluir o no, **naturaleza** (anuncios · programa · íntimo, igual que
  Telegram) y **desde** (solo mensajes a partir de esa fecha).
- **Bandeja de espera:** lo de los chats no incluidos se guarda 30 días; si incluís un chat en ese
  plazo, al **Guardar selección** entra lo acumulado.
- **Fotos, audios y documentos** de los chats incluidos se descargan y se leen (texto de las
  imágenes incluido) antes de extraer.
- **Descripción del grupo:** entra como un mensaje más del grupo (suele traer enlaces, horarios o
  reglas).
- **Desvincular** cierra la sesión en WhatsApp y borra los datos del dispositivo. Vincular de nuevo
  reemplaza la sesión anterior.
- **Límites:** estados y canales de difusión se ignoran; no se puede pedir historial viejo a
  demanda.

Por comando: no tiene CLI propio; si una revinculación dejó dos fuentes con el mismo historial, se
unen con `memex-sources merge` (ver [Fusionar fuentes](#fusionar-fuentes)).

## Notion

**Qué hace:** trae tus propios apuntes de Notion. Cada página es un mensaje en su versión vigente:
si la editás, memex reemplaza el contenido y la vuelve a procesar.

- **Conectar:** en Notion creás una integración interna de solo lectura y la **compartís solo con
  las páginas raíz** que quieras (las subpáginas heredan el acceso). En `/cuenta`, cuenta Notion con
  el **token de integración**.
- **Fuente:** se crea por el API indicando las páginas raíz (sin raíces = todo lo compartido con la
  integración), con topes opcionales de profundidad y de páginas por corrida.
- **Traer:** solo modo incremental, desde `/carga` o agendado.
- **Límites:** las columnas de una base de datos no se vuelcan (solo el contenido de la página); lo
  que está en la papelera no se trae.

Por comando: sin CLI propio; se opera desde el dashboard y el API.

## Redes sociales (Instagram, Facebook, X)

**Qué hace:** trae las publicaciones de **cuentas públicas que decidís seguir** (por ejemplo, la
página de tu gimnasio o de un evento), usando el servicio de pago Apify.

- **Token:** el token de Apify va en la cuenta (vault) o como variable del servidor. `/carga` dice
  de dónde lo está tomando cada fuente.
- **Cuentas seguidas:** dentro de cada red en `/carga` agregás («Seguir») o quitás cuentas; cada
  una muestra hasta dónde se trajo.
- **Traer una cuenta puntual:** trae lo nuevo solo de esa cuenta, sin tocar el avance de las demás.
- **Modos:** incremental, rango de fechas y últimos N. En Instagram el rango recorre desde hoy hacia
  atrás hasta la fecha «desde», y se paga ese recorrido; el tope de cantidad es el freno de costo.
- **Costos:**
  - Cada corrida cuesta; por eso las redes arrancan **destildadas** en «Traer a demanda» y se
    marcan con un aviso de «API de paga».
  - La prueba (dry-run) también gasta: el servicio corre igual.
  - Cada corrida informa su costo real al terminar, y el historial de costos está en `/metricas`
    («Costos de ingesta (Apify)»).
  - Si no hay novedades desde la última vez, una corrida incremental cuesta casi nada.
- **Validar** en `/cuenta` solo comprueba el token, sin gastar.

Por comando: `memex-social run [--source-id N] [--type instagram|facebook|x] [--mode incremental|range|last --since … --until … --limit N]`,
`memex-social health --source-id N` (token, sin gasto), `memex-social discover --source-id N`
(vista previa de pocas publicaciones, sin guardar), `memex-social accounts list|add|remove
--source-id N --handle …`.

## Documentos

**Qué hace:** para lo que descargás a mano y querés que memex lea: **extractos bancarios**,
facturas, contratos. Se lee el contenido y sale lo que tenga adentro (por ejemplo, los movimientos
de un extracto van a Finanzas).

- **Cuatro vías, mismo resultado:**
  - **Bot de Telegram** (la principal): le mandás el archivo al asistente y te responde qué sacó.
  - **Dashboard:** panel «Subir un documento» en `/carga`; podés elegir varios y cada uno muestra
    su resultado («leído · N datos extraídos», «ya lo tenías», o el error).
  - **Consola:** `memex-documentos add <archivo> --procesar`.
  - **Carpeta vigilada:** el plugin `carpeta` del cliente local recoge lo que dejes en una carpeta
    de tu PC, sin mover ni tocar tus archivos.
- **Formatos:** PDF, ZIP, PNG, JPG y WEBP, hasta 50 MB por archivo (ajustable con
  `MEMEX_DOCUMENTOS_MAX_MB`).
- **Sin duplicados:** el mismo archivo (aunque lo renombres o lo mandes por otra vía) no entra dos
  veces.
- **Lectura:** un PDF digital se lee entero y gratis; uno escaneado necesita el lector de imágenes
  (solo las primeras páginas). Los PDF con contraseña requieren tenerla configurada. Un CSV suelto
  no se lee; dentro de un ZIP sí.
- **Después de subirlo:** se procesa en el acto y los movimientos aparecen en `/finanzas`; la
  revisión de posibles duplicados con otros datos (por ejemplo, el mismo cobro visto por correo)
  corre después, en el agendador.
- **Extras por consola:** acompañarlo con una nota o colgarlo como evidencia de un asunto.

Por comando: `memex-documentos add <archivos…> [--procesar] [--nota "…"] [--asunto ID]`. Por el
asistente de Telegram: mandarle el archivo al bot. Por API: `POST /documentos` (un archivo, con
`nota`, `procesar` y `asunto_id` opcionales; es lo que usa el dashboard) y `GET /documentos/limites`
(qué extensiones y cuántos MB acepta).

## Google Calendar

- La sincronización con Google Calendar (traer tus eventos y, si lo activás, escribir de vuelta) es
  una fuente más, pero se configura y explica en la sección de Calendario.

Por comando: `memex-calendar-sync` (detallado en esa sección).

## Ubicación (pings de GPS)

**Qué hace:** guarda puntos de ubicación («estuve aquí a esta hora») que después usan otros módulos,
por ejemplo para saber dónde fue un pago o si llegás a tiempo a un evento.

- **Entrada:** una app o dispositivo manda los puntos al API (`POST /gateway/location/pings`);
  memex los guarda todos, sin descartar repetidos. También se puede consultar el último punto
  conocido (`GET /gateway/location/latest`). No hay pantalla para esto en el dashboard.
- **Quién los manda:** la app del celular (Android), con «Mandar mi ubicación» prendido en su
  pantalla «Celular» (`docs/movil.md`). También se pueden inyectar a mano por comando para probar.
- Los lugares con nombre («Casa», «Oficina») y el resto del sistema de ubicación se explican en su
  propia sección.

Por comando: `memex-geo ping --point=40.41,-3.70 [--captured-at …] [--source manual]` (registra un
punto de prueba).

## Página Carga (`/carga`)

**Qué hace:** es el tablero de la ingesta: traer datos a mano, subir documentos, programar cada
cuánto se trae cada fuente, ver qué corridas hubo y qué partes del historial ya están cubiertas.

### Traer a demanda («Traer ahora»)

- Las fuentes aparecen agrupadas por proveedor (Correo, Telegram, X, Instagram, Facebook, Notion),
  colapsadas al entrar.
- **Modo:**
  - **Incremental:** solo lo nuevo desde la última vez; guarda el avance. Sirve para todas las
    fuentes que se pueden traer.
  - **Rango de fechas** y **Últimos N:** descargas históricas; no mueven el avance del incremental.
    Solo correo y redes sociales (la pantalla deshabilita lo que cada fuente no admite).
- **Selección:** marcás varias fuentes y las traés en lote, una tras otra. Correo y Telegram vienen
  marcados; las redes no (cuestan).
- **Dry-run:** muestra qué entraría sin guardar nada.
- **Resultado:** escaneados, nuevos, ya existentes y filtrados, por fuente y en total; en redes,
  también el costo. Después aparece «Ver en datos» para ir a lo que entró.
- **Avance guardado:** bajo cada fuente, una línea dice hasta dónde se trajo.
- **Cuentas seguidas** de redes: seguir, dejar de seguir y traer una sola (ver
  [Redes sociales](#redes-sociales-instagram-facebook-x)).

### Subir un documento

- El panel de subida descrito en [Documentos](#documentos).

### Ingesta por fuente (el agendador)

- **Interruptor general «Ingesta automática»:** prende o apaga el proceso de fondo que trae las
  fuentes agendadas. Apagado por defecto.
- **Por fuente:** prender o apagar la fuente y elegir cada cuánto se trae: sin agendar, cada 15 min,
  30 min, hora, 6 horas o día.
- Avisos en la fila: «API de paga» en las redes y «agendada pero apagada» si tiene intervalo pero
  está apagada. Las fuentes que llegan solas (cliente local, WhatsApp) dicen «no agendable».
- Los cambios se toman en el siguiente ciclo, sin reiniciar nada.

Por comando: `memex-ingest-scheduler daemon start` (el proceso de fondo),
`memex-ingest-scheduler run <source_id>` (una sola traída incremental, para probar).

### Corridas de ingesta

- Historial de cada corrida con su **origen** (manual, daemon, backfill, agente, cli), estado,
  contadores y costo; se puede filtrar por origen.
- Marca como «colgado» lo que quedó corriendo demasiado tiempo.
- Cada fila enlaza a su registro completo en `/logs`. Se actualiza sola mientras algo corre.

### Timeline de ingesta (coberturas)

- Una línea por fuente con **qué tramos de tiempo ya están ingeridos**, según la fecha original de
  cada mensaje.
- **Banda tenue:** tiempo ya revisado en el que no había mensajes (cuenta como cubierto).
- **Marca vertical:** hasta dónde llegó el avance de la fuente.
- **Tolerancia de huecos:** estricto, huecos de hasta 2 días o de hasta 7 días.
- **Ventana:** todo el historial, último año, últimos 90 días o un desde–hasta a elección.

### Importación masiva (correo)

**Qué hace:** trae el historial de una fuente de correo por **ventanas de fechas**, de a poco y
con el progreso guardado, sin tocar el avance normal.

- **Crear:** fuente, desde, hasta, tamaño de ventana (días, semanas o meses) y tope de correos por
  ventana.
- **Avanzar:** «Procesar ventana» (una), «Procesar el resto» (todas las que faltan) o «Dry-run».
  Podés cambiar el tamaño de la próxima ventana sobre la marcha.
- **Progreso:** barra con el porcentaje del rango y la fecha hasta la que ya llegó; historial de
  ventanas con cuántos correos entraron en cada una. Si una ventana llegó al tope, lo avisa (achicá
  la ventana o subí el tope y volvé a correrla).
- **Reconfigurar** (reinicia el avance y borra el historial de ventanas) y **Reiniciar** al
  terminar.
- Solo para correo IMAP. Para Outlook se usa el backfill del cliente local; para redes, el modo
  rango de «Traer a demanda».

### Ingesta ad-hoc

- Para inyectar un registro armado a mano (en formato JSON) en una fuente. «Dry-run» valida primero
  si sería duplicado o filtrado; después se confirma.
- Por API: `POST /ingest` (un registro; con la cabecera `X-Dry-Run` solo valida) y
  `POST /ingest/batch` (varios registros de una vez, sin pantalla).

### «¿Cómo evita guardar el mismo correo dos veces?»

- Panel explicativo: lo ya guardado se ignora, cada fuente recuerda hasta dónde trajo y las etapas
  siguientes no repiten trabajo. Límite conocido: el mismo correo por dos cuentas entra dos veces.

## Herramientas de mantenimiento de fuentes

### Fusionar fuentes

- Para cuando el mismo historial de chat entró dos veces por dos fuentes (por ejemplo, borraste y
  volviste a crear una cuenta). Deja una sola fuente: conserva la copia más vieja de cada mensaje
  (la que ya estaba procesada), le suma los archivos que tuviera la otra y borra la fuente de origen.
- Solo para chats (en correo no se puede emparejar con seguridad). Por defecto solo muestra qué
  haría.

Por comando: `memex-sources merge --from <vieja> --into <nueva> [--apply]`.

### Reparar horas de mensajes

- Corrige un desfase fijo de horas en los mensajes ya guardados de una fuente (caso típico: correos
  de Outlook que quedaron con la hora corrida por la zona horaria). Marca cada mensaje reparado para
  no repetirlo. Por defecto solo muestra qué haría; pensado para fuentes Outlook.

Por comando: `memex-inbox-repair shift --source-id N --hours 5 --before <fecha ISO> [--apply]
[--force]`.

### Volver a traer un mensaje (refetch)

- Vuelve a descargar un correo ya guardado desde su buzón y lo relee con el código actual, útil
  cuando mejoró la lectura de correos (por ejemplo, correos que habían quedado con el cuerpo vacío).
  No reprocesa solo: si el contenido cambió, el siguiente paso es reprocesarlo. Solo correo IMAP.

Por comando: `memex-inspect refetch <ids…>` o `memex-inspect refetch --empty [--source N]`
(todos los correos con cuerpo vacío), con `--dry-run` para ver la selección. Por API:
`POST /inbox/{id}/refetch` (un mensaje; no tiene botón en el detalle del mensaje).

### Avance y fuentes por API

- El API permite además crear, renombrar y borrar fuentes, cambiar su configuración, vincularlas a
  una cuenta y fijar o **reiniciar el avance** de una fuente (la próxima traída incremental vuelve a
  empezar; lo ya guardado no se duplica). Estas operaciones no tienen botón propio en el dashboard.
  Prender o apagar una fuente sí está en `/carga` («Ingesta por fuente») y el avance se ve bajo cada
  fuente en «Traer a demanda».
- Rutas: `GET|POST /sources`, `GET|PATCH|DELETE /sources/{id}`,
  `GET|PUT|DELETE /sources/{id}/checkpoint` (ver, fijar, reiniciar el avance),
  `POST /sources/{id}/fetch` (traer ahora), `POST|DELETE /sources/{id}/social/accounts` (cuentas
  seguidas) y `POST /sources/ensure` (crea la fuente si no existe; la usa el cliente local).

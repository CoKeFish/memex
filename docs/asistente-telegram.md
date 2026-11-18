# Asistente de Telegram

Un canal (Telegram) + un cerebro que razona (codex, con cadena de pensamiento) + el CLI `memex`
como única herramienta. Habla en lenguaje natural, recibe texto, notas de voz y fotos; consulta y
responde; las escrituras las **propone** y solo las ejecuta si el usuario confirma — salvo las de
la lista `MEMEX_ASSISTANT_AUTO_EXECUTE` (default `finance register`): una factura o recibo se
registra **de una**, sin esperar al usuario (pedido del dueño, 2026-09-15); el chat muestra el
resultado (`✓ memex finance register …`) y cualquier otra escritura del mismo turno sí pide botón.
Deshacer un registro: `memex finance rm --id <consolidated_id>` (borra el pago y sus crudas).

Validado antes de construirlo con el banco `experiments/agent_cli_bench.py`: 20 pedidos en
lenguaje natural, 0 banderas inventadas, 0 escrituras sin confirmar. Por eso el CLI (y no MCP) es la
superficie de herramientas.

## Piezas (`src/memex/assistant/`)

| Módulo | Qué hace |
|---|---|
| `gateway.py` | La lógica sin transporte: allowlist, sesión por chat, transcripción, foto como imagen, turno, confirmación, espera ante cuota. |
| `brain.py` | Un turno de `codex exec --json` con el prompt del agente (`memex help` + reglas + historial) y salida con esquema: `reply` + `proposed_commands`. Fotos con `-i`. |
| `executor.py` | Ejecuta SOLO comandos `memex ...` confirmados, sin shell. |
| `stt.py` | Transcripción: `openai` (API, default) / `local` (faster-whisper) / `off`. |
| `telegram.py` | python-telegram-bot: polling o webhook, descarga de media, botones de confirmación. |
| `cli.py` | `memex-assistant run | turn | doctor`. |
| `session.py` / `sesiones.py` | La conversación de cada chat (en memoria y guardada), propuestas pendientes, bandeja de entrada. |
| `lotes.py` | Junta lo que llega seguido (álbum, ráfaga de fotos, texto partido) en una entrada. |
| `comandos.py` | Los comandos del chat (`/nuevo`, `/sesiones`, …). |

## Investigar: el asistente no tiene internet, `plan` sí

El cerebro por API no navega. Cuando el dueño pide «buscá toda la información», «qué tengo que
hacer para…» o pega un enlace y dice que va a participar, lo correcto es proponer
`memex asuntos plan --id <id> --context "<enlace y lo que dijo>"`: el planificador busca en la
web con codex (solo fuentes oficiales, tarda minutos) y deja los pasos como proyecto del asunto.
Si el asunto no existe, primero `memex asuntos add`. El prompt lo dice explícito (regla 6) desde
2026-09-16, cuando el bot contestó «no tengo acceso a internet» ante el programa de embajadores.

**Escrituras en prosa.** Si el modelo deja los comandos escritos en el texto («propongo esto:
memex …») sin llamar a `proponer`, la red de seguridad (`prose_writes`) los registra igual como
propuestas, validados con la misma regla; así el botón de confirmar siempre existe.

## Configuración (`MEMEX_ASSISTANT_*`, en `.env`)

| Variable | Default | Nota |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | — | Token de @BotFather (`/newbot`). Obligatorio para `run`. |
| `ALLOWED_USER_IDS` | — | Ids de Telegram autorizados, coma-separados. Vacío = onboarding: el bot solo le responde a cada quien con su id (para copiarlo acá); no razona ni escribe. |
| `TRANSPORT` | `polling` | `polling` no necesita puerto público (funciona detrás de NAT). `webhook` exige `WEBHOOK_URL` pública y el puerto `WEBHOOK_PORT` (8788) abierto. |
| `STT` | `openai` | `openai` usa `OPENAI_API_KEY` (la misma del OCR; ~USD 0,003/min). `local` usa faster-whisper (extra `stt-local`, que la imagen Docker ya instala; en el host `uv sync --extra stt-local`), modelo `turbo` en CPU: el bot lo carga al arrancar y la primera vez lo baja (~1,6 GB) a `HF_HOME` (volumen `memex_whisper_models`). `off` rechaza audios. El `.env` de casa usa `local`. |
| `CODEX_WAIT_S` / `CODEX_WAIT_MAX_S` | 300 / 21600 | Con codex en cuota u ocupado avisa en el chat y reintenta (regla: se espera, no se degrada). |
| `HISTORY_TURNS` | 8 | Turnos del chat que ve el modelo. |
| `MEMEX_COMMAND` | `<python del venv> -m memex.agent_cli` | Cómo el agente y el ejecutor invocan el CLI (igual en host y contenedor). |
| `WORKDIR` | cwd | Donde vive el `.env` de memex (en el contenedor, `/app`). |

Codex: la sesión de la suscripción (`codex login` en el host; en el contenedor `CODEX_HOME=/secrets/codex`).

## Correr

```bash
uv run memex-assistant doctor                 # token, allowlist, codex, transcripción, CLI
docker exec memex-assistant python -m memex.assistant.cli doctor   # lo mismo, dentro del contenedor
uv run memex-assistant turn "¿qué tengo mañana?"          # un turno sin Telegram
uv run memex-assistant turn --image recibo.jpg            # foto
uv run memex-assistant turn --audio nota.ogg              # nota de voz
uv run memex-assistant turn "registrá 25.000 de uber" --confirm   # propone y ejecuta
uv run memex-assistant run                    # el bot (bloquea)
docker compose --profile assistant up -d assistant        # como servicio (restart: unless-stopped)
```

> **Si un audio contesta «No pude transcribir el audio: …»**, el motivo viene en el mensaje y queda en el
> log (`assistant.gateway.stt_failed`); al arrancar, `assistant.stt.warmup_failed` lo anticipa. Así
> estuvo un mes (2026-09-15 → 10-16): `.env` con `STT=local` y la imagen sin el extra; cada nota de voz
> fallaba y el log no decía nada. El `doctor` ahora verifica el import de faster-whisper.

## Flujo de un mensaje

1. Allowlist. 2. Lock por chat (un turno a la vez). 3. Si hay escrituras pendientes y el mensaje
es «sí»/«no» (o el botón): ejecutar / cancelar. 4. Audio → transcripción (se muestra entre
comillas en la respuesta); foto → imagen del prompt. 5. Turno de codex: consultas las ejecuta él;
escrituras vuelven en `proposed_commands`. 6. Respuesta + comandos propuestos + botones
✅/❌. Si el modelo ejecutó una escritura sin proponerla, la respuesta lo dice (⚠️ auditoría).

## VPS

Diseñado para montarse en un VPS sin cambios de código: el servicio `assistant` del compose,
polling (sin puerto) o webhook (con URL), transcripción por API (sin GPU ni RAM extra), codex en
el contenedor. Lo que hay que llevar: el token, la allowlist, `OPENAI_API_KEY` y la sesión de codex
en `secrets/codex`. Las conversaciones se guardan en la base (ver «Conversación»).

## Cerebro: API directa con herramientas y streaming (2026-09-09)

Medido con codex como cerebro: p50 31 s por turno (10–63 s), porque cada mensaje era una corrida
completa de un agente de código. Ahora el cerebro por default (`MEMEX_ASSISTANT_BRAIN=api`) es una
llamada de chat con herramientas a un proveedor OpenAI-compatible, DeepSeek v4-flash por default
(`llm_consumer_settings` consumer `assistant_brain`, o `MEMEX_ASSISTANT_BRAIN_PROVIDER/MODEL`):

- `memex(command)`: ejecuta consultas del CLI (`--json`) y le devuelve la salida al modelo; las
  escrituras se RECHAZAN en código (`looks_like_write`), no en el prompt.
- `proponer(commands)`: deja escrituras exactas para que el usuario las confirme; el gateway las
  ejecuta con `CommandExecutor` tras el botón, igual que antes. Las que matchean
  `auto_execute` (`<dominio> <verbo>`, ver `executor.matches_prefix`) se corren en el acto y el
  prompt le pide al modelo redactar la respuesta como hecho («Registré…»).
- Streaming: la respuesta se pinta en Telegram mientras llega (`TelegramStreamer`: primer pedazo =
  mensaje nuevo, los siguientes lo editan cada ~1,2 s; al final queda el texto completo con los
  botones). En `memex-assistant turn` los pedazos salen por la terminal.
- Codex sigue para las fotos (DeepSeek no ve imágenes) y como fallback si la API falla; con
  `MEMEX_ASSISTANT_BRAIN=codex` vuelve a ser el cerebro completo.
- Cada llamada queda en `llm_calls` con purpose `assistant_brain` (costo visible en /metricas).

## Conversación (2026-11-13)

El modelo es el de un agente de chat con sesiones: la conversación de un chat **no se corta
sola** (ni por tiempo ni por cantidad de mensajes) y sobrevive a los reinicios; se abre otra solo
cuando el dueño lo pide. Nació de un caso real: ocho fotos de órdenes médicas y después «creá un
asunto con todas» daban ocho respuestas sueltas, y la primera foto quedaba al borde de caerse de
un historial de 8 turnos.

**Entrada.** En Telegram lo que llega seguido entra como UNA entrada (`lotes.py`): un álbum o una
ráfaga de fotos (silencio de 1,5 s), un texto largo partido o «pregunta + pantallazo» (0,8 s);
una foto que todavía baja se espera hasta 8 s. Los audios y los comandos van por su cuenta.

**Mensaje mientras trabaja.** Si llega otro mensaje mientras el cerebro resuelve un turno, ese
turno se corta y lo que se había mandado se suma a lo nuevo: una sola respuesta para «las fotos +
la instrucción». El chat lo dice con «⏩ Sumé tu mensaje nuevo…». Un «sí»/«no» o un botón no
cortan nada. Solo en canales `interruptible` (Telegram); la app es pedido-respuesta y hace fila.

**Fotos de a una.** El caso real no fue un álbum sino una foto cada ~15 s. La primera empieza a
leerse; desde la segunda (ya hay una racha) no se reinicia el cerebro con cada foto: se espera
`MEMEX_ASSISTANT_SERIES_WAIT_S` (30 s) de silencio o a que llegue el texto, y se avisa una sola
vez. Una foto sola (un recibo) no espera nada.

**Comandos** (en el menú «/» de Telegram; también escritos en la app):

| Comando | Qué hace |
|---|---|
| `/nuevo [título]` | Conversación en blanco. La anterior queda guardada. |
| `/sesiones` | Las conversaciones del chat, la actual marcada. |
| `/retomar <n\|texto>` | Vuelve a una anterior por número o por parte del título. |
| `/titulo [nombre]` | Ver o cambiar el título (si no, es lo primero que se dijo). |
| `/estado` | Qué recuerda, qué hay sin confirmar, si está trabajando. |
| `/deshacer` | Saca del contexto el último intercambio (lo ejecutado sigue hecho). |
| `/reintentar` | Repite el último mensaje (no si traía fotos: ya no se conservan). |
| `/parar` | Corta lo que esté haciendo. |
| `/compactar` | Resume lo viejo ahora. |
| `/cancelar` | Descarta la última propuesta sin confirmar. |

**Quién resuelve los dictados** (`MEMEX_ASSISTANT_VOICE`). `codex` (default): la nota de voz la
transcribe Whisper como siempre y el texto, con la pantalla que el usuario tenía abierta y las
pistas de nombres, lo resuelve codex. Medido el 2026-11-13 con un dictado largo real (crear un
asunto, mover seis, borrar siete, dos nombres mal oídos): codex acertó completo en 3 de 3
corridas, sin duplicar ni mover de más, en ~45 s; el cerebro por API, 0 de 5 completas en ~22 s.
Si codex no puede ahora (sin cuota, sesión caída, tiempo agotado) el dictado lo resuelve el
cerebro por API y durante 10 minutos ni se le vuelve a preguntar. `api`: el dictado se trata como
un mensaje escrito. Lo escrito sigue siempre por la API.

**Quién lee las fotos** (`MEMEX_ASSISTANT_PHOTOS`). `codex` (default): codex las ve directo; es el
más fiel con números y direcciones, pero vive de una cuota que comparte con la tubería. Si no
puede ahora (sin cuota, sesión caída), las fotos se transcriben con el OCR de memex (API de
OpenAI, ~USD 0,006 por foto) y el turno lo resuelve el cerebro por API sobre el texto; durante 10
minutos ni se le vuelve a preguntar a codex. `ocr` invierte el orden: más rápido (medido con 8
órdenes reales: 31 s contra 70 s) y sin gastar cuota, pero el lector equivocó una dirección y un
teléfono que codex leyó bien; por eso la transcripción le pide al modelo avisar que esos datos
conviene verificarlos.

**Una foto sin texto no se responde al instante.** Se espera `MEMEX_ASSISTANT_PHOTO_GRACE_S`
(20 s desde que llegó) por si viene otra o la instrucción; el cerebro trabaja mientras tanto, así
que con codex (~30 s por foto) no se nota. Sin esto, un lector rápido contestaba cada foto de una
racha por separado.

**Contexto.** El modelo ve el resumen de lo viejo (si lo hay) y lo reciente textual. Al pasar de
`MEMEX_ASSISTANT_HISTORY_COMPACT_TURNS` (24) intercambios o `…_HISTORY_MAX_CHARS` (30 000), lo
viejo se resume con el cerebro por API y quedan textuales los últimos `…_HISTORY_TURNS` (8); con
codex solo, lo viejo se descarta. Cada turno deja además **notas internas** (qué tareas, asuntos
o eventos identificó, con sus ids): el usuario no las ve y el turno siguiente sí, así «poné todas
esas en un asunto» no deja afuera las que el modelo ya no tendría a la vista.

**Guardado.** `assistant_sessions` (una fila por conversación; la actual de un chat es la de
actividad más reciente) y `assistant_turns.session_id / notas / undone_at` (migración 0132). Los
turnos se guardan a nombre del usuario de memex, no del id del canal.

**Probar el caso sin Telegram ni escrituras.** Un script dentro del contenedor que arma
`_build_gateway(settings, allowed={…}, persist=False)` con `auto_execute=""`, un `Batcher` y manda
las fotos y, a los N segundos, la instrucción; nada se ejecuta sin el botón de confirmar.

## El chat de la app (2026-11-13)

La pantalla «Asistente» de `/app` (`frontend/src/cliente/pages/chat.tsx`) habla con el mismo
gateway y tiene lo mismo que el bot:

- **Fotos**: el botón de adjuntar deja elegir hasta 10; se achican a 2000 px de lado (no a los
  1280 de Telegram: la letra chica de un documento se sigue leyendo) y van en UN turno con el
  texto por `POST /asistente/fotos`. La app es pedido-respuesta, así que no hay rachas ni esperas:
  las fotos y la instrucción ya llegan juntas.
- **Comandos de la conversación**: escribir «/» los lista (`cliente/comandos.ts`); el menú «⋯»
  ofrece conversación nueva, conversaciones anteriores, deshacer, repetir, resumir y estado; y
  mientras piensa hay un botón «Detener» (`/parar`). Todos van como texto por
  `POST /asistente/escrito` y los atiende el gateway.
- **Conversaciones anteriores**: `GET /asistente/conversaciones` (la actual marcada) y, al tocar
  una, `/retomar id:<n>` + `GET /asistente/conversaciones/{id}` para volver a pintarla (sin notas
  internas; las fotos viejas se muestran como «2 fotos», no se guardan).
- En pantalla, lo que no es un intercambio guardado (un comando, un botón, un mensaje detenido o
  que falló) va marcado `aparte`, para que «Deshacer» quite lo mismo que deshace el servidor.

La app Android trae el panel empaquetado: para verlo en el celular hay que construir e instalar un
APK nuevo (`scripts/build_android.ps1`).

## Pedidos largos y nombres mal dictados (2026-11-13)

Un dictado largo («creá un asunto, metele estos seis, borrá estos siete…») falló dos veces: el
cerebro gastó sus consultas sin proponer nada, y después dejó sin hacer la parte cuyo nombre
llegó mal transcrito.

- **Tope de consultas:** 10 vueltas (`MEMEX_ASSISTANT_BRAIN_MAX_TOOL_ROUNDS`). Al agotarlas hay
  una vuelta de cierre que solo admite `proponer`: el turno no se tira.
- **Pistas de nombres (`pistas.py`, sin LLM):** antes de llamar al cerebro, las palabras del
  mensaje se comparan por letras con los nombres de la pantalla y de los asuntos en curso. Las
  que quedan a una o dos letras de un nombre propio se le pasan como pista («sdf» se parece a
  «Postulación a SEF»). El mensaje no se modifica y la pista no queda en el historial.
- **Medido con el dictado real** (5 corridas por variante, solo lecturas): con pistas el nombre
  mal dictado se reconoció en 4 de 5 corridas (sin pistas, 1 de 5), con un tercio menos de
  consultas y 40 % menos de tokens. Agregar un repaso final («¿quedó todo lo pedido?») no mejoró
  nada medible y duplicó el costo. El modelo superior de DeepSeek tardó entre 2 y 4 minutos por
  mensaje y costó unas 6 veces más, sin acertar más: descartados ambos.

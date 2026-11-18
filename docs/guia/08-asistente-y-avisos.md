# Asistente y avisos

Esta sección cubre las dos formas en que memex te habla sin que abras el panel: el **asistente de
Telegram** (le escribes, le mandas una nota de voz o una foto, y consulta o registra por ti) y las
**notificaciones** (el resumen de la mañana, los recordatorios, los plazos y las alertas de memex).
También explica el comando `memex`, que es la única herramienta que usa el asistente.

---

## El asistente de Telegram

### Qué es

Un bot de Telegram con el que hablas en lenguaje natural. Por detrás, un modelo de IA lee tu
pedido, consulta memex con el comando `memex` y te contesta con los datos. Para **cambiar** algo
(registrar un gasto, crear una tarea, cerrar un asunto) no actúa solo: te **propone** el cambio y
lo hace cuando confirmas.

- Recibe texto, notas de voz, fotos y documentos (PDF o ZIP).
- Responde corto, en texto plano, con los datos primero.
- La respuesta aparece mientras se escribe (se va pintando en el chat, sin esperar al final).
- Solo atiende a las personas autorizadas. A cualquier otra le responde únicamente con su id de
  Telegram, para que puedas habilitarla si quieres; no razona ni escribe nada para ella.

### Qué puede consultar y hacer

Toca los mismos dominios que expone el comando `memex` (ver más abajo):

| Dominio | Consultas | Cambios (con confirmación) |
|---|---|---|
| Finanzas | gastos por filtro, totales por rubro o mes, pagos pendientes, suscripciones, detalle de un pago | registrar gasto o ingreso, borrar un pago, fijar el rubro de un comercio, asociar un lugar a un pago, cancelar o descartar una suscripción |
| Tareas | pendientes, vencidas, por asunto, detalle | crear, marcar hecha, reabrir, cancelar, corregir, fundir dos, «cuándo recordarla» |
| Asuntos | lista por estado o prioridad, historia de un asunto | abrir uno nuevo, contarle una novedad (nota), pedir el plan, prioridad, plazo, cerrar, reabrir, renombrar, fundir, relacionar, «cuándo recordarlo» |
| Calendario | eventos de una ventana, detalle, conflictos, estado de la sincronización con Google | agendar (también recurrente), corregir (toda la serie o una ocurrencia), borrar, cambiar el estado (confirmado, provisional, anuncio), fijar un evento o una regla de fijado |
| Personas | buscar, ficha, relaciones, jerarquía, pares dudosos | guardar un contacto, anotar, afiliar a una organización, unificar, relacionar, resolver un par dudoso |
| Bienestar | registros, resumen, adherencia y rachas de hábitos | registrar comida, ejercicio, higiene, salud |
| Lugares | tus lugares de referencia | declarar uno (casa, trabajo, universidad) |

Lo que no tiene un comando, el asistente lo dice y sugiere lo más cercano; no inventa datos ni
opciones. Las tareas de mantenimiento (deduplicar, sincronizar, reprocesar) no están a su alcance.

### Propuestas con botón de confirmación

- Cada cambio que propone aparece **en palabras**, no como comando: «Crear tarea: "Enviar el
  informe" (para 2026-10-03)», «Registrar gasto: 25.000 COP a Tienda X (comida)».
- Debajo van dos botones, **✅ Confirmar** y **❌ Cancelar**. Cada propuesta tiene **sus propios
  botones**: si mandas dos fotos seguidas, el «Confirmar» de la primera ejecuta la primera y no la
  segunda.
- Puedes responder «sí», «dale», «ok» o «no», «cancelar» por escrito: eso actúa sobre la propuesta
  **más reciente**. Una respuesta larga («sí, pero…») no cuenta como confirmación; se toma como
  pedido nuevo.
- Un pedido nuevo no borra lo pendiente: se recuerdan hasta 5 propuestas sin confirmar, cada una
  con sus botones.
- Al ejecutar, te muestra `✓` o `✗` por cada cambio y el resultado, sin códigos internos.
- `/cancelar` descarta lo pendiente; `/start`, `/help` o `/ayuda` muestran la presentación.

### Lo que se ejecuta sin confirmar

- **Consultas**: siempre, sin preguntar.
- **Registrar un gasto o ingreso** (`finance register`): por defecto se hace de una, porque
  corregir un registro cuesta menos que confirmar cada recibo. La respuesta lo cuenta como hecho
  («Registré…»). Para deshacerlo: pídeselo al asistente o usa `memex finance rm --id <n>`.
- La lista de cambios que van sin botón es configurable (variable `MEMEX_ASSISTANT_AUTO_EXECUTE`;
  vacía = todo pide confirmación).
- Salvaguardas: el modelo **no puede** ejecutar cambios por su cuenta (se rechazan en el código,
  no solo en las instrucciones). Si escribe un comando de cambio en el texto en lugar de
  proponerlo, se convierte igual en propuesta con botón. Si alguna vez algo se ejecutara sin
  confirmar, el chat lo avisa con ⚠️.

### Fotos, audios y documentos

- **Nota de voz o audio**: se transcribe a texto y se trata como si lo hubieras escrito. La
  transcripción aparece entre comillas al principio de la respuesta, para que veas qué entendió.
  Motor configurable: por API (por defecto), local en el PC, o apagado (el bot rechaza audios).
- **Foto** (recibo, pantallazo de un pago, invitación): el asistente la mira, saca montos,
  fechas, contrapartes y lugares, y propone lo que corresponda (por ejemplo, el registro del gasto
  o el evento). Si mandas la foto sin texto, la interpreta sola. El pie de foto sirve de
  instrucción.
- **Documento PDF o ZIP** (extracto, factura, contrato): entra a memex como cualquier documento,
  se lee y procesa en el momento, y el bot contesta qué sacó («Listo: de "extracto.pdf" saqué 12
  datos»), si ya lo tenía, o si no pudo leerlo (por ejemplo, porque tiene contraseña).

### Historial

- El asistente ve los últimos 8 intercambios del chat (configurable) y las propuestas aún sin
  confirmar, así entiende «y el de ayer también» o «cámbiale la fecha».
- Atiende un mensaje a la vez por chat.
- El historial vive en memoria: si el bot se reinicia, se pierde. La memoria de verdad es memex.

### Cerebro: por API o con codex

- **Por API (por defecto)**: un modelo de chat con herramientas, rápido (pocos segundos) y con
  respuesta en vivo. El proveedor y el modelo se eligen en la configuración de modelos
  (consumidor `assistant_brain`). Cada turno queda registrado con su costo en las métricas.
- **codex**: se usa para las **fotos** (el modelo por API no ve imágenes) y como **respaldo** si la
  API falla. También puede ser el cerebro completo (`MEMEX_ASSISTANT_BRAIN=codex`), más lento.
- Si codex está sin cuota u ocupado, el bot te avisa y **espera** reintentando (cada 5 minutos,
  hasta 6 horas), en lugar de contestar peor. Si el proveedor no tiene saldo o la sesión no sirve,
  te lo dice: hace falta intervenir.

### El plan que investiga

El asistente no navega por internet, pero el **plan de un asunto** sí. Cuando pides «busca toda
la información», «qué tengo que hacer para…» o pegas un enlace de algo en lo que vas a participar,
te propone armar el plan: busca en la web (solo fuentes oficiales, tarda varios minutos) y deja
los pasos, requisitos, lugares, fechas y costos como proyecto del asunto. Si el asunto no existe,
propone crearlo primero.

### Pedidos típicos

- Agenda: «¿qué tengo mañana?», «agéndame el dentista el jueves a las 3», «mis clases de
  inglés son inamovibles», «la reunión del martes al final no va».
- Tareas: «¿qué tengo vencido?», «anota que tengo que mandar el informe el viernes», «ya pagué la
  matrícula, márcala hecha».
- Asuntos: «¿cómo va el trámite del certificado?», «cuéntale al asunto del curso que ya entregué el
  proyecto», «ponle prioridad alta», «recuérdame lo de la beca cada mes».
- Finanzas: «¿cuánto gasté en comida este mes?», «¿qué suscripciones se renuevan esta semana?»,
  «ese comercio es transporte», foto de un recibo.
- Personas: «¿quién es Ana García?», «guarda a Juan Pérez, trabaja en Empresa Ejemplo».
- Bienestar: «hoy fui a correr 30 minutos», «¿cómo voy con el hábito de leer?».
- Investigar: «quiero participar en esta convocatoria: <enlace>, ¿qué necesito?».

**Por comando:**
- `memex-assistant doctor`: revisa token, lista de autorizados, cerebro, transcripción y el CLI.
- `memex-assistant turn "¿qué tengo mañana?"`: un turno desde la terminal, sin Telegram
  (`--image recibo.jpg`, `--audio nota.ogg`, `--confirm` para ejecutar lo propuesto, `--cancel` para descartarlo).
- `memex-assistant run`: arranca el bot. Como servicio: `docker compose --profile assistant up -d assistant`.
- Configuración en variables `MEMEX_ASSISTANT_*`: token del bot, ids autorizados, transporte
  (`polling`, sin puerto público, o `webhook`), motor de transcripción, cerebro, historial,
  escrituras automáticas.

---

## El comando `memex` (la interfaz del agente)

### Qué es

Un solo comando que reúne lo que un agente (el asistente de Telegram u otro) necesita para
**registrar y consultar** tu vida. No hace nada nuevo: reenvía a los comandos de cada módulo con
las mismas opciones, pero **solo deja pasar los verbos del agente**; lo de mantenimiento queda
fuera y, si se intenta, responde qué comando usar en su lugar. Con `--json`, la respuesta en JSON
es la última línea.

### Grupos y verbos permitidos

| Grupo | Verbos |
|---|---|
| `bienestar` | `register`, `list`, `summary`, `adherence`, `habit` |
| `finance` | `register`, `list`, `summary`, `pending`, `subs`, `subs-detect`, `subs-set`, `show`, `set-place`, `rm`, `rubro`; también pasan `remark` y `geo`, que son de mantenimiento (bloqueados: `dedup`, `consolidate`, `recategorize`) |
| `identidad` | `add`, `list`, `search`, `show`, `relations`, `tree`, `set-parent`, `confirm-parent`, `set-kind`, `add-id`, `affiliate`, `unify`, `annotate`, `relate`, `confirm-relation`, `unrelate`, `candidates`, `resolve` |
| `tareas` | `add`, `list`, `show`, `done`, `reopen`, `cancel`, `update`, `merge`, `recordar` (borrar no: el agente cancela) |
| `asuntos` | `add`, `plan`, `nota`, `list`, `show`, `close`, `reopen`, `prioridad`, `vence`, `recordar`, `rename`, `merge`, `relate`, `delete`, `evidence` |
| `calendario` | `add`, `list`, `show`, `update`, `rm`, `fijar`, `fijar-regla`, `estado`, `conflicts`, `sync-status` |
| `geo` | `places` (listar y `places add`) |

`memex help` muestra la guía completa que lee el agente, con cuándo usar tareas, calendario o
asuntos («tarea del curso para el jueves» es una tarea; «recuérdame el 1 de octubre» es un
evento).

### Evento de varios hechos: start, register, end

Una misma factura puede traer varios hechos: el comercio (una identidad) y el pago (un gasto).
Para que queden atados sin duplicar:

1. `memex start` abre un evento. Desde ahí, los registros **se guardan en espera** (staging) en
   vez de guardarse de una: `identidad add`, `finance register`, `bienestar register` y
   `tareas add`.
2. `memex end` los procesa **juntos y de una sola vez**: primero la identidad, después el gasto
   (atado a esa identidad), luego bienestar y tareas; deduplica y consolida. Si algo falla, no se
   guarda nada y el evento sigue abierto para reintentar. Repetir `end` es seguro.
3. `memex cancel` descarta el evento y lo que tenía en espera.

Hay un solo evento abierto a la vez. Sin `start`/`end`, los hechos del mismo mensaje pueden
compartir `--event <id>`.

**Por comando:**
- `memex help`, `memex <grupo> <verbo> -h`
- `memex tareas list --overdue --json`, `memex asuntos show --id 12`
- `memex start` → `memex identidad add …` → `memex finance register …` → `memex end`

---

## Notificaciones

### Qué es

Una sola cola de avisos que alimentan varios **productores** (cada uno mira una parte de tu vida
y decide qué avisar) y que se entrega por **canales** (hoy, Telegram). La misma cola se ve en el
panel, en `/notificaciones` y en la campana. Un proceso en segundo plano (el daemon) hace las dos
cosas: producir y entregar.

### El daemon

- Cada 30 segundos corre un ciclo: productores → cola → entregas.
- Está **apagado por defecto**; se prende y apaga desde el panel o por comando, sin reiniciar.
- Alternativa sin proceso aparte: el trabajo programado `notifications` corre el mismo ciclo cada
  minuto. Correr ambos es seguro, pero basta uno.
- Los ciclos que hicieron algo quedan registrados en el historial de trabajos.
- Nada corre con el PC apagado o dormido.

### Audiencias y severidades

- **Personal**: tu vida (resumen, recordatorios, tareas, plazos, pagos, renovaciones).
- **Sistema**: memex por dentro (cuenta con credenciales caídas, ingesta fallida, trabajo colgado
  o en error, saldo de IA agotado, cosas esperando revisión).
- Severidades de menor a mayor: `info`, `alta`, `critica`.

### Canales

- **Telegram**: el mismo bot del asistente, solo para enviar. El destino es el id del chat (en un
  chat uno a uno, tu id de usuario).
- **log**: escribe el aviso en el registro, útil para probar.
- **El panel** no es un canal aparte: siempre muestra toda la cola.
- Por canal eliges:
  - la **severidad mínima** de cada audiencia (o «no» para no recibirla). Por defecto: todo lo
    personal y solo lo crítico del sistema;
  - **horas de silencio** (por ejemplo 22:00-07:00): en esa franja solo pasa lo crítico; el resto
    espera y llega al terminar;
  - activarlo, desactivarlo, probarlo con un mensaje o quitarlo.
- Un canal solo recibe avisos creados después de darlo de alta, y no recibe los que ya marcaste
  como leídos o descartados en el panel. Si un envío falla, se reintenta (3 veces, cada 5
  minutos). Con la dirección pública del panel configurada, el mensaje trae el enlace al detalle.

### Productores

| Productor | Audiencia | Qué avisa | Cuándo | Qué se configura |
|---|---|---|---|---|
| `resumen_diario` | personal | El panorama del día: eventos de hoy, tareas vencidas, de hoy y próximas, asuntos con motivo, pagos sin regularizar | Una vez al día a la hora fijada | `hora` (07:00), `dias_tareas` (7), `dias_asuntos` (7), `dia_panorama` (0 = lunes … 6 = domingo); redacción IA o plantilla |
| `recordatorio_evento` | personal | «En N minutos: <evento>» | N minutos antes de cada evento con hora (no los de todo el día ni los anuncios) | `anticipacion_min` (60), `compromisos` (confirmado, provisional) |
| `tareas_del_dia` | personal | Un aviso por tarea que vence hoy (severidad alta si la tarea es prioritaria) | A la hora fijada | `hora` (08:00) |
| `asuntos_plazo` | personal | Un aviso por asunto abierto cuyo plazo vence pronto («vence hoy», «mañana», «en 3 días»); severidad alta | A la hora fijada; uno por plazo (si cambia la fecha, avisa de nuevo) | `hora` (08:00), `dias` (3) |
| `renovaciones` | personal | Una suscripción activa está por cobrarse (monto aproximado si varía), a tiempo para cancelarla o tener saldo | Días antes de cada renovación; una vez por renovación | `dias_anticipacion` (3) |
| `pagos_pendientes` | personal | Un aviso por pago fallido o pendiente sin un pago exitoso posterior; severidad alta | A la hora fijada; desaparece cuando se registra el pago | `hora` (08:00), `edad_minima_dias` (0), `dias_vigencia` (14) |
| `verificar_cuentas` | sistema | No avisa directo: prueba las credenciales de cada cuenta contra su proveedor; si fallan, lo avisa `sistema` | Cada N horas por cuenta | `cada_horas` (6) |
| `sistema` | sistema | Cuenta con error (crítica, una vez al día mientras siga caída), ingesta fallida, trabajo colgado o fallido, saldo de IA agotado (crítica), ítems en revisión | Cuando aparece la condición; una falla nueva genera aviso nuevo | `horas_vigencia` (48) |

Cada productor se puede activar o desactivar por separado.

### El resumen de la mañana, con cadencia

Para que el resumen no repita lo mismo todos los días:

- **Asuntos con motivo**: un asunto sale solo si su plazo cae dentro de los próximos días o si
  tuvo una **novedad** (cambió su estado en las últimas 24 horas). La línea dice el motivo
  («vence 12/10», «novedad: …»). Tener prioridad alta, por sí solo, no lo repite a diario.
- **Lo viejo con cadencia**: una tarea vencida o un pago fallido salen los días 0, 1, 2, 3, 7, 14,
  21 y 30 desde que vencieron, y luego cada 30 días.
- **Panorama semanal**: un día por semana (lunes por defecto) el resumen trae todos los asuntos
  abiertos de prioridad alta y todo lo vencido, para que nada se olvide del todo.
- Si no hay nada, lo dice: «Nada pendiente».

### Cuándo recordarlo (por asunto, tarea o pago)

Para lo que sigue vivo pero con lo que no puedes hacer nada por ahora. Es más suave que silenciar
un asunto (silenciar lo cierra):

- **Cada N días**: «recuérdamelo cada 30 días» (se cuenta desde el día en que lo fijas).
- **No antes de**: «no me lo recuerdes antes del 1 de noviembre».
- Las dos a la vez, y una **nota** opcional que sale en la línea del resumen.
- Manda sobre lo repetitivo: novedades, tareas vencidas, panorama semanal, pagos fallidos. Un
  **plazo concreto** (un asunto que vence en la ventana, una tarea que vence hoy o en los próximos
  días) se avisa igual.
- Una tarea sin política propia hereda la de su asunto.
- «Normal» quita la política y vuelve a la cadencia general.
- Dónde: en la página del asunto, menú «⋯ → Cuándo recordarlo…» (el asunto muestra «te lo recuerda
  cada 30 días»); hablándole al asistente; por comando; para tareas y pagos también por la API.

### Redacción: IA o plantilla

- Todos los avisos traen un texto de **plantilla** armado con los datos.
- El **resumen diario** se redacta con **IA** por defecto: el modelo recibe solo los hechos y una
  consigna corta, escribe en español, breve, sin inventar datos. Si falla, queda la plantilla.
  Puedes pasarlo a plantilla. Los demás productores son siempre plantilla.
- El costo de la redacción aparece en las métricas.

### Sin repetidos

- Cada aviso tiene una clave única (por ejemplo, el resumen de una fecha, un evento en un día, una
  tarea en su fecha límite). Si ya está en la cola, no se vuelve a crear ni a redactar: la IA se
  paga una vez por aviso.
- Lo que ya marcaste como leído o descartado **no revive** aunque el productor lo vuelva a emitir.
- Cada aviso se entrega una sola vez por canal. Los avisos vencidos desaparecen de la vista y se
  pueden purgar.

### Marcar leído, descartar y la página /notificaciones

- **/notificaciones** muestra la cola activa con su severidad (un punto de color), título, texto,
  audiencia, tipo y antigüedad. Filtros por audiencia (todas, personal, sistema) y por tipo.
- Clic en un aviso: lo marca leído y te lleva a su detalle (el asunto, la tarea, la cuenta…).
- Botones por aviso: **marcar leído** y **descartar**; arriba, **marcar todas**.
- Entregar por Telegram no marca el aviso como leído.
- Debajo, el **panel de configuración**: interruptor del daemon (junto a él se ve la zona horaria
  de los avisos, que se cambia por comando o por la API `PATCH /notifications/settings`);
  productores con interruptor,
  redacción y tiempos editables; canales con severidad por audiencia, silencio, probar y quitar;
  alta de canal; últimas entregas; **Simular ciclo** (no escribe ni llama a la IA) y **Correr ciclo
  ahora** (muestra cuántos avisos se crearon, entregaron, fallaron o esperan por silencio).

### La campana del panel

En la barra superior, con el número de avisos sin leer. Junta dos cosas: los avisos de la cola y
las alertas calculadas en vivo sobre el estado de memex (cuentas, ingestas, trabajos, revisión).
Clic en uno: lo marca leído y abre su detalle. Los avisos de la cola se pueden descartar desde ahí
(al pasar el mouse); «Marcar todas» los deja leídos.

**Por comando:**
- `memex-notifications status` · `enable` · `disable` · `daemon start`
- `memex-notifications run [--dry-run] [--producer resumen_diario]`
- `memex-notifications producers show`
- `memex-notifications producers set resumen_diario --set hora=06:30 --render plantilla`
- `memex-notifications producers set tareas_del_dia --disable`
- `memex-notifications channels add telegram --target <chat_id> --personal info --sistema critica --quiet 22:00-07:00`
- `memex-notifications channels list | enable <id> | disable <id> | rm <id> | test <id>`
- `memex-notifications deliveries --limit 30` · `settings --timezone America/Bogota` · `purge`
- Cuándo recordarlo: `memex-asuntos recordar <id> --cada 30 --nota "espera respuesta"`,
  `memex-asuntos recordar <id> --desde 2026-11-01`, `memex-asuntos recordar <id> --normal`,
  `memex-tareas recordar --id <n> --cada 7`
- Como servicio: `docker compose --profile notifications up -d notifications`

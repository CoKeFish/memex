# Asuntos y tareas

Los **asuntos** son los hilos de tu vida que memex reconoce en tus mensajes (un curso, un trámite,
un proyecto, un evento) y las **tareas** son lo que tienes que hacer por ellos. Esta sección cubre
las dos vistas (`/asuntos`, `/asuntos/:id`, `/tareas`), cómo nacen y se mantienen solos, y qué
puedes corregir tú a mano, por comando o por el asistente de Telegram.

---

## Asuntos

### Qué es un asunto

- Algo que está en marcha y junta mensajes, hitos, tareas, datos clave, archivos y personas.
- Casi todos se **infieren** de tus correos, chats y documentos; también puedes **declarar** uno tú.
- **Tipos**: evento, programa (curso), hackatón, trámite, proyecto, comunidad, servicio (pagos
  recurrentes), otro.
- **Estados**:
  - **Candidato**: el sistema sospecha que hay un hilo, pero aún tiene poca evidencia.
  - **Abierto**: hilo vivo. Un candidato pasa a abierto solo al juntar suficiente evidencia (o si
    nació de una señal fuerte).
  - **Cerrado**: terminó (lo cerraste tú, el curador o una regla del sistema).
  - **Inactivo**: lleva mucho tiempo sin señal (60 días por defecto); si vuelve a llegar algo,
    se reabre solo.
- **Prioridad**: alta (plazo, dinero o un derecho en juego, requisito de algo mayor), normal (vivo
  sin urgencia), baja (seguimiento pasivo). Un asunto con un hito a 14 días o menos sube solo a
  alta; lo que fijas tú nadie lo pisa después.
- **Fecha límite** («vence»): el plazo del próximo paso. Si pasa sin novedad, el asunto se cierra solo.

**Por comando:** `memex asuntos list`, `memex asuntos show --id N`.

### `/asuntos`: la lista

- Tabla con: asunto (tipo, «prioridad alta», fecha límite), estado, **qué sigue** (cuántas tareas
  pendientes y la fecha más próxima, en rojo si ya pasó), **en qué está** (el estado vigente) y
  última señal. Ordenada por última señal.
- **Filtros**: chips por estado (abiertos por defecto; con contador), chips por prioridad, tipo y
  búsqueda por texto.
- **Inspección** (interruptor): suma columnas de evidencia (cuántos mensajes), alias e id.
- **Herramientas** arriba a la derecha:
  - **Asignar pendientes**: corre el asignador sobre los mensajes relevantes que aún no tienen asunto.
  - **Curar**: corre el curador sobre todo el catálogo.
  - **Ajustes** (engranaje): ver «Ajustes del módulo».
- Cada fila abre la portada del asunto.

**Por comando:** `memex asuntos list --status abierto,candidato --kind tramite --priority alta --q texto`.
Por Telegram: «¿qué asuntos tengo abiertos?».

### `/asuntos/:id`: la portada del asunto

De arriba hacia abajo:

- **Cabecera**: tipo, estado, «prioridad alta» si aplica, nombre y descripción.
- **Estado vigente**: la frase que responde «¿en qué está?». El lápiz lo edita en el lugar
  («Guardar estado»). Debajo: desde cuándo se actualizó (o cuándo se cerró), si está silenciado y
  si tiene una regla de «cuándo recordarlo».
- **Contar algo** (ver abajo), solo en asuntos no cerrados.
- **Línea de contexto**: desde cuándo existe, última señal y cuántos mensajes lo sostienen.
- **Qué sigue**: lo pendiente con fecha, de lo más próximo a lo más lejano. Las tareas sueltas
  por su vencimiento; los proyectos por su **entrega** (la fecha mayor entre sus pasos) con su
  avance («3 de 9 pasos»). Lo atrasado va en rojo. Muestra cinco y avisa cuántas más hay y cuántas
  sin fecha, con enlace a la lista de tareas.
- **A la mano** (datos del asunto, ver abajo).
- **Tareas**: la misma lista que `/tareas`, filtrada al asunto. Pendientes a la vista; vencidas
  y cerradas (hechas, canceladas, descartadas) plegadas.
- **Qué pasó**: la cronología de hitos, del más reciente al más viejo, agrupada por mes y plegada
  a 10 («Mostrar N más»). `≈` marca fecha aproximada. Cada hito dice de qué mensaje salió, o «lo
  contaste vos» si vino de una nota tuya.
- **Archivos**: documentos del asunto (PDF, diapositivas, fotos, ZIP). Bajar, «ver lo que memex
  leyó de este archivo» y **Adjuntar** para subir nuevos; se leen y de ahí salen tareas y datos.
- **Relacionado con**: otros asuntos (ver «Relaciones»).
- **Quiénes**: el elenco (personas y organizaciones que aparecen, por cantidad de mensajes).
- Un asunto sin nada todavía muestra «Asunto sin contenido todavía».

**Por comando:** `memex asuntos show --id N`.

### Menú «⋯» de la portada

- **Actualizar el estado** (si no está cerrado).
- **Renombrar o cambiar el tipo**: el nombre anterior queda como alias, así se sigue reconociendo.
- **Fusionar en otro asunto…**: eliges el sobreviviente por nombre; mensajes, hitos, tareas,
  relaciones, alias y datos pasan allá y el enlace redirige.
- **Armar el plan…** (ver abajo).
- **Cerrar el asunto** / **Reabrir** (ver abajo).
- **Silenciar…** / **Dejar de silenciar**.
- **Cuándo recordarlo…** (si no está cerrado).
- **Borrar candidato** (solo en candidatos).

### Declarar un asunto

- Para lo que tú quieres empezar y no nació de un mensaje: «sacar el certificado es un asunto mío».
- Tipo por defecto: trámite. Es el paso previo a pedir el plan.
- Hoy se hace por comando, por Telegram o por la API (`POST /asuntos`); la web no tiene botón de
  «nuevo asunto».

**Por comando:** `memex asuntos add --name "Renovar el certificado" --kind tramite [--description …] [--priority alta]`.
Por Telegram: «quiero renovar el certificado, ármame un asunto».

### Armar el plan

- Busca en la web **solo en fuentes oficiales** (la entidad, el proveedor) y arma los pasos: qué
  hacer, dónde, qué llevar, cuánto cuesta y la URL de la fuente.
- **No inventa fechas**: un paso lleva fecha solo si la fuente publica un plazo real.
- Cuando hay varias opciones (sedes, bancos, presencial o en línea) **elige una** y dice por qué;
  para elegir por cercanía usa tus lugares de referencia (casa, trabajo).
- Lo que no pudo confirmar sale aparte: «Esto no lo pude confirmar en una fuente oficial».
- Los pasos quedan como un **proyecto con pasos** en las tareas del asunto (aparecen en «Qué
  sigue», en la agenda del día y en el resumen de Telegram). Repetirlo no duplica: dice cuántos
  pasos nuevos y cuántos ya estaban.
- Campo opcional de contexto («ya tengo el documento nuevo»). Tarda varios minutos.

**Por comando:** `memex asuntos plan --id N [--context "…"] [--city "…"] [--dry-run]`;
lugares: `memex geo places add --name Casa --address "…"`. Por Telegram: «ármame el plan del certificado».

### Contar algo (notas)

- Cuadro debajo del estado para lo que no vino en ningún mensaje: «ya pagué», «me corrieron la
  cita al 30», «el viernes en la tarde voy a la sede». Ctrl+Enter o «Anotar».
- Siempre queda como **hito** en «Qué pasó» con la fecha del día, aunque el intérprete no esté.
- Un intérprete lee la nota con los pasos pendientes y aplica, con riendas cortas:
  - **fecha a un paso** («el viernes voy»), solo fechas cercanas;
  - **paso hecho** («ya pagué»);
  - **plazo del asunto**, solo si la nota da un plazo real («tengo hasta el 30»);
  - **nuevo estado**, solo si cambia en qué punto está.
- La pantalla muestra «Entendí: …» y la lista de cambios aplicados; si no hubo nada aplicable, queda
  solo como hito.

**Por comando:** `memex asuntos nota --id N --text "ya pagué" [--solo-anotar]`.
Por Telegram: basta con contarlo; el asistente propone el comando y lo corre cuando confirmas.

### A la mano: datos del asunto

- Datos pequeños que hacen falta para participar: código de clase, enlace de acceso, salón,
  número de expediente o de reserva, usuario.
- Un enlace se abre; un código se muestra con botón **Copiar**; el resto como texto.
- **Anotar** (qué es + el dato) y **quitar** un dato.
- Nacen también solos: el extractor los saca de los mensajes y documentos.
- **Nunca guarda contraseñas**, PIN ni códigos temporales: se rechazan en todos los caminos.

**Por comando:** `memex-asuntos dato --id N --label "Código de clase" --value "abc123"`,
`memex-asuntos dato --id N --remove "abc123"`.

### Relaciones entre asuntos

- Tres tipos: **es parte de / contiene**, **es requisito de / requiere**, **continúa en / continúa a**.
- En «Relacionado con»: relacionar eligiendo el otro asunto por nombre y la frase; quitar una
  relación con la X.
- También las proponen el asignador y el curador. Las relaciones definen la «familia» del asunto,
  que usa el control de duplicados de tareas.

**Por comando:** `memex asuntos relate --src N --dst M --type parte_de|requisito_de|continua`.

### Prioridad y fecha límite

- Prioridad: tu palabra sobre el seguimiento, con motivo opcional; nadie la pisa después.
- Fecha límite: el plazo del próximo paso; `none` la quita. El resumen avisa los asuntos que vencen
  en los próximos días.
- En la web solo se ven (chip «prioridad alta», «fecha límite …»); se fijan por comando, por
  Telegram, con «Contar algo» (un plazo real) o por la API (`POST /asuntos/{id}/priority`,
  `POST /asuntos/{id}/due`).

**Por comando:** `memex asuntos prioridad --id N --level alta|normal|baja [--reason "…"]`,
`memex asuntos vence --id N --date 2026-11-30|none`.

### Cerrar y reabrir

- **Cerrar**: con una nota opcional de «cómo terminó». Si quedan tareas pendientes pregunta qué hacer:
  - **Dejarlas como están** (por defecto): siguen pendientes y se ven atrasadas.
  - **Darlas por hechas**: el asunto terminó bien.
  - **Cancelarlas**: ya no aplican (el evento pasó, el plazo venció).
- Solo el cierre **manual** pregunta; los cierres automáticos nunca tocan tus tareas.
- **Reabrir**: vuelve a la lista de abiertos y el asignador le sigue colgando mensajes; el diálogo
  acepta una nota opcional de «en qué está ahora». Reabrir a mano un asunto silenciado levanta el
  silencio.
- Tu cierre o reapertura manual frena las reglas automáticas hasta que llegue señal nueva.

**Por comando:** `memex asuntos close --id N --state "terminó bien" --tareas dejar|completar|cancelar`,
`memex asuntos reopen --id N`.

### Renombrar y fusionar

- **Renombrar**: el nombre viejo queda como alias. Si un programa cambia de nombre en los mensajes,
  el asignador lo renombra solo.
- **Fusionar**: mueve evidencia, estados, notas, relaciones, alias y datos (mismo dato = uno solo).

**Por comando:** `memex asuntos rename --id N --name "…"`, `memex asuntos merge --into N --absorb M`.

### Silenciar

- Para el hilo que no puedes atender (un aviso repetido que no depende de ti).
- Queda **cerrado y nadie lo reabre** salvo tú; sigue en el catálogo para que lo nuevo se pegue a
  él y no nazca un duplicado; la evidencia sigue entrando.
- Sus **tareas pendientes se cancelan**.
- «Dejar de silenciar» lo deja cerrado pero permite que reviva solo.
- No toca la relevancia: los mensajes se siguen guardando y procesando.

**Por comando:** `memex-asuntos silence N`, `memex-asuntos unsilence N` (no disponible por Telegram).

### Cuándo recordarlo

- Más suave que silenciar: el asunto sigue abierto y sus tareas vivas; solo cambia cada cuánto lo
  trae el resumen matutino.
- Frecuencia: la normal, cada semana, cada dos semanas, cada mes, cada tres meses; y/o «no antes
  de» una fecha; nota opcional («depende de que la entidad responda»).
- Sus tareas vencidas heredan la regla; un plazo concreto se avisa igual.
- «Vuelve a la cadencia normal» la quita.

**Por comando:** `memex asuntos recordar N --cada 30 [--desde 2026-11-01] [--nota "…"]`,
`memex asuntos recordar N --normal`. Por Telegram: «recuérdame lo del trámite cada mes».

### Borrar

- **Borrar candidato**: desde el menú «⋯», solo para candidatos (ruido). Los mensajes quedan como
  «vistos sin asunto» para no volver a preguntar.
- **Purga en lote** (mantenimiento): borra todos los asuntos de uno o varios estados con sus
  tareas; sin `--apply` solo lista lo que borraría.

**Por comando:** `memex asuntos delete --id N`, `memex-asuntos purge --status inactivo,cerrado [--apply]`.

### Modo Inspección

- Interruptor arriba a la derecha (compartido con la lista; se recuerda en el navegador).
- Suma ids, alias, rótulos de los mensajes de origen y el panel **«Cómo se armó este asunto»**:
  - **Evidencia**: cada mensaje por medio, con método (asignador, hilo, evento, asunto, manual,
    agente, curador) y confianza; **Quitar** lo rechaza y no vuelve a colgarse.
  - **Historial de estado**: todas las lecturas del estado en el tiempo.
  - **Entidades**: nombres con los que el sistema reconoce el asunto en mensajes nuevos.
  - **Técnico**: datos internos.
- En «Quiénes» agrega el resto de lo atado al asunto (eventos, canales, registros).

**Por comando:** `memex asuntos evidence --reject ID` (quitar), `memex asuntos evidence --add N --inbox M
[--hito "…" --hito-date …]` (colgar un mensaje a mano; la web no tiene botón para esto, también
por la API `POST /asuntos/{id}/evidence`).

### Cómo nacen y se mantienen solos

- **Adhesión determinista** (sin IA): un mensaje se pega a un asunto vivo si responde al mismo hilo
  de correo, nombra el mismo evento del calendario o repite el mismo asunto desde el mismo
  remitente. Nunca abre asuntos, solo adhiere.
- **Asignador** (IA, por ventana de procesamiento): ve el catálogo y los mensajes nuevos y decide
  por mensaje: asunto existente, nuevo o ninguno; además hitos con fecha, estado, cierre y relaciones.
  - **El hilo manda**: un mensaje de chat va al asunto de la conversación a la que responde.
  - **Ánimo no es estado**: lo que sientes o dudas no cambia el estado; solo hechos y resultados.
  - Un cambio de nombre del programa se registra como renombre, no como asunto nuevo.
- **Gemelos al crear**: antes de abrir un asunto nuevo lo compara con el catálogo (nombre o alias
  igual, entidades o palabras en común, parecido por significado). Si hay sospecha, un juez decide
  si es la misma cosa vista desde otro canal (la confirmación del organizador, la beca de un
  evento); si lo es, se adhiere al existente y el nombre nuevo queda como alias.
- **Reglas del sistema** (sin IA, al final de cada corrida del asignador): promover candidatos,
  pasar a inactivo tras 60 días sin señal y reactivar con señal nueva, cerrar eventos y hackatones
  ya pasados (7 días después del último hito o del plazo; los que no tienen fecha, tras 30 días sin
  señal), subir prioridad ante un plazo cercano, limpiar plazos viejos, cerrar un asunto de pago
  cuando finanzas registra el pago a esa contraparte, deduplicar hitos.
- **Curador** (IA con búsqueda web, diario y apagado por defecto): mira el catálogo entero y funde
  duplicados, corrige nombres nacidos del primer mensaje, cierra lo terminado, borra candidatos
  ruidosos, propone relaciones y corrige tipos.

**Por comando** (mantenimiento, no por Telegram): `memex-asuntos assign --pending|--inbox-ids 1,2|--since … [--force] [--dry-run]`,
`memex-asuntos curate --scope duplicates|candidates|open|relations|names|evidence|all [--dry-run] [--no-web]`,
`memex-asuntos rules`, `memex-asuntos maintain`, `memex-asuntos forget --inbox-ids 1,2` (olvida la
decisión para volver a decidir). Las reglas del sistema también se corren por la API
(`POST /asuntos/maintain`, sin botón); «Asignar pendientes» y «Curar» de `/asuntos` usan
`POST /asuntos/assign` y `POST /asuntos/curate`.

### Ajustes del módulo

- Módulo activo; adhesión determinista activa («hilo/evento sin IA»); mensajes por ventana; días
  sin señal para pasar a inactivo; evidencia mínima para abrir.
- Solo por comando: recorte del texto que ve el asignador, días que un cerrado sigue en el
  catálogo, confianza mínima para aceptar una asignación.

**Por comando:** `memex-asuntos settings [--enabled true] [--batch-size 40] [--inactive-days 60] …`.

---

## Tareas

### Qué es una tarea

- Una acción pendiente: título, fecha límite opcional, prioridad (alta, normal, baja), categoría,
  estado y, si aplica, el asunto al que pertenece.
- **Estados**: pendiente, completada, cancelada (decidiste no hacerla), vencida (pasó su fecha y el
  sistema la cerró sola; no dice que se hizo).
- No es un evento del calendario (eso ocurre a una hora) ni un asunto (el hilo del que cuelga).

### `/tareas`: la lista

- Filtro por estado (pendientes por defecto, vencidas, completadas, canceladas, todas) y por texto
  (título, descripción o asunto). El encabezado cuenta cuántas tienen fecha vencida.
- **Agrupar**:
  - **Por cuándo**: atrasadas, hoy, esta semana, más adelante, sin fecha.
  - **Por asunto**: un bloque por asunto (el nombre va en el separador).
  - **Por categoría**: seguridad, entregas, trámites, pagos, inscripciones, dinámicas, otras.
  - **Sin agrupar**.
- **Ordenar**: fecha primero o prioridad primero. Sin fecha va al final.
- Cada fila: título, «prioridad alta», chip de categoría (seguridad en rojo), fecha límite (o
  «para la siguiente clase del curso» si la puso el sistema), enlaces útiles como chips, el asunto
  y, en inspección, los mensajes de origen.
- Acciones al pasar el mouse: **completar**, **reabrir**, **cancelar**, **no es una tarea**.

**Por comando:** `memex tareas list [--status pendiente|completada|cancelada|vencida|all] [--overdue]
[--due-before 2026-10-15] [--asunto N|texto] [--q texto] [--categoria pago]`, `memex tareas show --id N`.
Por Telegram: «¿qué tengo pendiente esta semana?».

### Crear y corregir a mano

- Crear con título, fecha, prioridad, categoría, asunto (id o parte del nombre) o como paso de un
  proyecto. Si ya existe una igual pendiente, devuelve la existente (`--force` la crea igual).
- Corregir título, descripción, fecha (o quitarla), prioridad, categoría, asunto (o desligarla).
- Crear y corregir se hace por comando o por Telegram: la web (y la API) no tienen formulario para
  esto; en la lista solo se completa, reabre, cancela o descarta.

**Por comando:** `memex tareas add --title "Enviar el formulario" --due 2026-10-10 --asunto "Beca"
--priority alta --categoria tramite`, `memex tareas update --id N --due … | --clear-due | --asunto … | --clear-asunto`.
Por Telegram: «anota: enviar el formulario para el viernes».

### Completar, reabrir, cancelar, descartar

- **Completar** (con fecha de cuándo se hizo, opcional), **reabrir** (vuelve a pendiente, también
  una vencida), **cancelar** (no se va a hacer; no se borra).
- **No es una tarea**: la extracción se equivocó. Se cancela, **no vuelve a crearse** desde ese
  mensaje y queda como comentario para mejorar el prompt.
- Borrar la fila es solo mantenimiento.

**Por comando:** `memex tareas done --id N [--when …]`, `reopen`, `cancel`, `memex-tareas discard --id N
[--note "…"]`, `memex-tareas rm --id N`. Por Telegram: «ya mandé el formulario» (completar), «cancela esa».

### Categorías

- **Seguridad** (aviso de acceso, dispositivo nuevo, cambio de contraseña): se captura «por si
  acaso», con plazo de 2 días y prioridad alta, y va **siempre primero** en la lista.
- **Entrega**, **trámite**, **pago**, **inscripción**, **dinámica** (reto de un programa con
  puntos) y **otro** (sin chip).

**Por comando:** `--categoria` en `add`, `list` y `update`.

### Proyectos con pasos

- Un proyecto es una tarea padre con pasos debajo (un nivel). Muestra «n de m pasos» y, si hay
  pasos con fecha pasada, lo avisa; con más de tres pasos empieza plegado («Ver los pasos»).
- Su única fecha visible es la **entrega**: la mayor entre sus pasos.
- Nacen de la extracción (cuando al menos dos pasos comparten el nombre del proyecto) o del plan
  de un asunto. Proyectos repetidos del mismo asunto se funden solos al colgarse.
- **Mover a un proyecto** o sacarlo: por comando o por la API (`POST /tareas/{id}/parent`); la web
  no tiene botón.

**Por comando:** `memex tareas add --parent N`, `memex tareas update --id N --parent M | --clear-parent`,
`memex-tareas dedup-parents [--asunto N] [--flatten-singles] [--apply]`.

### Fundir dos tareas

- Cuando dos son la misma: la absorbida enriquece a la que queda (redacción como alias, detalle,
  fecha si faltaba, prioridad si sube, enlaces, origen) y queda cancelada; no se vuelve a crear.

**Por comando:** `memex tareas merge --into N --absorb M`. Por Telegram: «la 12 y la 15 son la misma».
Por API: `POST /tareas/{id}/merge` (la web no tiene botón para fundir).

### Enlaces

- Cada tarea guarda las URLs útiles de sus mensajes (la plantilla, el video, la carpeta) y la web
  las muestra como chips con el dominio. Un mensaje que es solo un enlace de un proyecto ya
  conocido se suma a ese proyecto, sin crear tarea. Un proyecto muestra sus enlaces y los de sus pasos.

**Por comando:** `memex-tareas link --id N --url https://… [--url …]`.

### Extracción desde los mensajes

- La IA lee cada ventana de mensajes y lo que **tú** tienes que hacer entra como tarea, con su
  cita y de qué mensajes salió.
- **Qué sí**: una exigencia a ti (entrega o plazo) o un compromiso tuyo; avisos de seguridad de tus
  cuentas; dinámicas con puntos de un programa (con plazo deducido: «hoy», «antes del viernes» o el
  plazo típico del asunto).
- **Qué no**: eventos con hora (van al calendario), anuncios generales, llamados de un envío
  masivo, instrucciones condicionales, lo que dices que no quieres hacer, lo ya hecho.
- **Un participante más**: en chats de grupo no es tuyo lo opcional («si pueden…»), lo pedido a
  un subgrupo, la pregunta de otro ni lo pedido al equipo organizador. Solo se extrae de chats
  personales o de programas donde participas.
- **Respuestas a terceros**: una tarea que solo sale de respuestas dirigidas a otra persona se
  descarta por regla, salvo que hable al grupo («todos», «cada uno»).
- **Hechas desde tus mensajes**: tu entrega («ya lo mandé», la foto del trabajo) o la confirmación
  del organizador («recibimos tu solicitud», «pago recibido») completa la tarea que corresponde.
- **Datos y enlaces**: también salen de aquí los datos «A la mano» del asunto y los enlaces.
- **Documentos de un curso**: si el archivo trae el número de sesión y el curso tiene horario, las
  tareas de la lámina se fechan a la sesión siguiente.
- **Re-extraer no pisa tus decisiones**: una completada o descartada no reaparece.

### Asunto y fecha: enganche tardío

- La tarea nace colgada del asunto de su mensaje, del asunto dominante del chat o del que nombra
  la IA; si nada aplica, nace suelta.
- Cuando el asignador cuelga ese mensaje de un asunto, la tarea suelta **se engancha** tarde: toma
  la fecha de la próxima sesión del curso y se revisa si ya existía para fundirla.
- «Para la próxima clase» sin fecha: se fecha con la siguiente sesión del calendario del curso.

**Por comando:** `memex-tareas relink [--apply]`, `memex-tareas recheck [--since 2026-09-01 | --ids 1,2] [--dry-run]`.

### Duplicados: juez y bloqueo semántico

- Antes de crear: título igual o casi igual con fecha compatible = la misma (se enriquece, no se
  duplica).
- Casos dudosos (palabras en común, mismo mensaje, misma fecha, o parecido **por significado**
  calculado localmente) van a un **juez** de IA que decide si es la misma obligación leída en otra
  fuente. El parecido nunca funde solo.
- Los pasos de un plan siempre se contrastan con el juez, aunque no compartan palabras.
- Se compara dentro de la **familia** del asunto (el asunto y los relacionados).
- Lo ya completado **cubre** lo pedido antes de completarlo.
- La misma consigna repetida después de vencida es nueva, salvo prórroga.

**Por comando:** `memex-tareas embed` (calcula los vectores de significado; una vez tras activar).

### Vencimiento automático

- Las tareas de un curso, hackatón o evento, y las «para la próxima sesión», se cierran como
  **vencidas** cuando pasa su fecha (en hackatones y eventos, también las sin fecha tras 30 días).
- Las de otros asuntos (un trámite) siguen pendientes y se ven atrasadas, como en Todoist.
- Un **paso de proyecto** no vence por su cuenta; el proyecto vence cuando su último paso pasó hace
  más que su gracia, y sus pasos con él. Un paso nuevo vigente lo revive.
- Corre al extraer y cada 6 horas; se puede reabrir.

**Por comando:** `memex-tareas expire [--apply]`.

### Ritmo por asunto

- Deducido de los datos, sin IA: el **plazo típico** de una consigna en ese asunto (se usa cuando
  una dinámica no dice plazo) y, por proyecto, días con pasos, cadencia y **gracia** antes de vencer.

**Por comando:** `memex-tareas ritmo --asunto N`.

### Recordatorios del calendario → tareas

- Un evento de **día completo** cuyo título empieza con una acción («Pagar el arriendo», «Renovar
  la póliza») es una tarea: cada ocurrencia de los próximos 7 días nace como tarea con esa fecha y
  la categoría del verbo (pagar → pago, renovar → trámite…).
- Completarla no la resucita; la del mes siguiente nace a su tiempo. No vence sola (queda atrasada).
- Corre cada 6 horas.

**Por comando:** `memex-tareas recordatorios [--dias 7] [--apply]`.

### Cuándo recordarla

- Para una tarea vencida: cada cuánto la vuelve a mencionar el resumen matutino («cada N días» y/o
  «no antes de»). Sin regla propia hereda la de su asunto. Lo que vence hoy o pronto se avisa igual.

**Por comando:** `memex tareas recordar --id N --cada 7 [--desde …] [--nota "…"]`, `--normal` la quita.
Por API: `PUT /tareas/{id}/recordatorio` y `DELETE` para quitarla (la web no tiene botón).
Por Telegram: «esa recuérdamela cada semana».

### Dónde más aparecen

- En «Qué sigue» de cada asunto, en el resumen matutino y el aviso de tareas del día por Telegram
  (ver la sección de notificaciones).

**Por comando:** `memex tareas help` (resumen de comandos).

# Calendario, radar, transporte y lugares

Esta sección cubre todo lo que tiene fecha y lugar: el **calendario** (eventos que memex saca de
tus mensajes y los que trae de Google Calendar, unidos en uno solo y escritos de vuelta), el
**radar** (lo que quizás te interese pero no es compromiso), el aviso **«¿llego a tiempo?»** y el
**catálogo de lugares**.

---

## Calendario (`/calendario`)

**Qué hace.** Junta en un único calendario limpio los eventos que llegan por tres lados: los que la
IA encuentra en tus correos y chats (una cita, un vuelo, una clase, un vencimiento), los de tu
Google Calendar y los que creás vos a mano. Cuando el mismo evento llega por varios lados, lo
reconoce y lo deja como **uno solo**. Y es bidireccional: puede escribir esa vista limpia de vuelta
en Google Calendar.

### La página

- **Vista mensual**: cuadrícula de lunes a domingo, con botones de mes anterior, «Hoy» y mes
  siguiente. Un evento de varios días aparece en todos sus días. Si un día tiene más de tres
  eventos, «+N» lo expande.
- **Agenda «Próximos eventos»**: los próximos 12 en orden cronológico, incluidos los que siguen en
  curso (un curso del 7 al 11 sigue apareciendo el 9). Muestra hora o «todo el día», lugar, el
  estado y cuántas fuentes se juntaron («·2 fuentes»).
- No hay vista semanal ni de día; tampoco se crean o editan eventos desde la página (eso va por
  comando o por el asistente de Telegram, ver abajo).
- **Filtros** (chips arriba, con contador): **Mis eventos** (confirmados + provisionales, el que
  abre por defecto), **Confirmados**, **Provisionales**, **Anuncios** y **Todo**. El navegador
  recuerda tu última elección.
- Los **anuncios** se ven distintos: en cursiva, con borde punteado y color apagado. Un candado
  marca los eventos **fijados**.

### Estados de un evento: confirmado, provisional, anuncio

Es el vocabulario de Google Calendar y Outlook (confirmado / tentativo), más una tercera categoría:

- **Confirmado**: estás inscrito, pagaste, reservaste o confirmaste (el mensaje habla de *tu* cupo,
  *tu* cita).
- **Provisional**: te hablan como participante concreto, pero no consta que aceptaste ni pagaste.
- **Anuncio**: convocatoria, charla abierta, feria, plazo general. No es un compromiso tuyo; se
  guarda para tener la oportunidad en el mapa.

Cómo se decide:

- Lo decide la IA **leyendo el texto** del mensaje al extraer el evento. Cuenta solo tu situación:
  lo que otro miembro de un grupo dice de sí mismo («ya me inscribí») no te compromete a vos.
- Lo que ponés a mano o viene de tu propio Google Calendar se toma como tuyo.
- Una regla automática solo **sube**: un provisional pasa a confirmado si le pagaste a la
  organización que te escribió en los últimos 60 días. Nunca sube un anuncio ni baja nada.
- Un juez de IA puede ponerle estado a eventos viejos que no lo tenían (mantenimiento).
- **Tu palabra manda**: si lo cambiás vos (comando `estado` o «Me interesa» en el radar), ninguna
  regla lo vuelve a tocar.
- Cuando se juntan varias copias del mismo evento, queda el estado más alto entre ellas: un anuncio
  se vuelve plan cuando aparece tu mensaje diciendo que vas o tu pago.
- El inspector muestra el estado y el **«Por qué»**: la frase del mensaje que lo justifica.

### Propuestas de chat que no son eventos

«¿Qué tal si hacemos una comida el 26? ¿Quién se apunta?» no es un evento: si nadie confirma, no
hay nada. memex no los registra, ni siquiera como anuncio:

- La IA tiene instrucción de no crear eventos a partir de ideas, propuestas o encuestas de fechas.
- Además, un filtro fijo descarta todo evento que venga **solo de chats**, como anuncio o
  provisional, cuyo texto suene a propuesta («les propongo», «qué tal si», «quién se apunta»,
  «para confirmar fechas», «podríamos», «les parece»). Si el hilo lo deja fijado («confirmado»,
  «queda para el 26») o vos decís que vas, sí entra. Los correos no pasan por este filtro.

### Revisión de fechas raras

Una regla barata marca las fechas sospechosas y solo esas van a un juez de IA, que deja el evento,
le corrige la fecha o lo descarta (solo cambia algo cuando está seguro):

- **Lejos**: el evento cae a varios meses de la fecha en que llegó el mensaje (típico de plantillas
  recicladas con el año viejo).
- **El mismo día del mensaje**: el evento quedó fechado el día en que llegó el mensaje, sin hora, y
  el texto no dice «hoy» (ni «en 20 minutos», «ya empezamos», «estamos en vivo») ni nombra ese
  día. Suele pasar con una confirmación de registro o una entrada que no repite la fecha: el
  extractor pone la del mensaje. Si la frase en que se apoya el evento **no trae ninguna expresión
  de tiempo** (ni fecha, ni día, ni hora, ni «la próxima semana»), se descarta sin juez: la fecha
  salió del encabezado del correo, no del texto. Si trae alguna, decide el juez. Un «now» o
  «ahora» suelto («ya disponible», «regístrate ahora») no cuenta como «hoy».
- **Fechado por un plazo**: la fecha salió de una frase de cierre («la venta cierra el…», «último
  día») pero el evento se llama como otra cosa (la conferencia fechada con el cierre de sus
  entradas).

### Fijar (proteger) un evento

- Un evento **fijado** gana siempre al juntar copias (nada lo sobrescribe) y cuenta para los
  conflictos de horario. En un evento recurrente, se fija toda la serie.
- **Reglas de fijado**: «todo lo que diga *Clase de yoga* es inamovible». Cualquier evento cuyo
  título, lugar o descripción contenga ese texto queda fijado solo, venga de donde venga.
- Los eventos que creás vos a mano (en memex o directo en Google) tienen prioridad alta
  automáticamente.

### Crear, editar y borrar eventos

Sin IA, al instante. Todo opera sobre el evento ya unificado (el id que muestran `list`/`show`).

- **Crear**: título, fecha, hora de inicio y fin (sin hora = todo el día), fecha final para eventos
  de varios días, lugar, descripción, y opcionalmente ya fijado.
- **Editar**: cambiar cualquier campo. Si el evento venía de un correo o de Google, se agrega tu
  corrección como una copia manual que gana; las otras copias siguen enlazadas.
- **Borrar**: definitivo en memex. En Google solo se borran las copias que memex escribió ahí; lo
  que creaste directo en Google no se toca.
- **Detalle** (`show`): fuentes que lo componen, regla de repetición, próximas ocurrencias,
  conflictos y el lugar resuelto.

### Eventos recurrentes (como Google Calendar)

- Un evento que se repite es **una sola regla** (diaria, semanal, mensual o anual; días de la
  semana; cada N; hasta una fecha, N veces o sin fin), no mil copias. Las ocurrencias se calculan
  al mostrarlas.
- **Solo esta ocurrencia**: cambiarla crea una excepción; cancelarla la quita y la serie sigue.
- **Esta y las siguientes**: al editar, parte la serie en dos; al borrar, termina la serie ahí.
- **Toda la serie**: editar o borrar la serie completa.
- La IA también detecta repeticiones en los mensajes («clases de lunes a viernes del 2 al 25»). Si
  la regla sale mal armada, queda como evento único en lugar de perderse.
- El inspector muestra «Se repite…» en palabras y, si es una excepción, de qué fecha.

### Duplicados: dos fases y unificación

El mismo evento suele llegar varias veces (la invitación por correo + el evento en Google + un
recordatorio). memex lo resuelve así:

1. **Fase 1, al llegar (sin IA)**: si dos eventos se solapan en el tiempo y el título o el lugar se
   parecen, los marca como «posible duplicado». Es conservador: no decide. **Y si los dos son
   tuyos (confirmados o provisionales) y se pisan en el horario, son posible duplicado sin mirar
   cómo se llaman**: no puedes estar en dos lugares a la vez, así que o es el mismo evento contado
   dos veces o es un choque real, y alguien tiene que decirlo.
2. **Fase 2, después**: las copias idénticas (mismo título, día, hora y lugar) se confirman solas,
   sin IA. El resto lo mira la IA, par por par, y dice «son el mismo» o «son distintos», con su
   razón y confianza. Antes de eso, en cada ciclo, se vuelve a comparar todo lo vigente por si
   algún par no se formó al llegar.
3. **Unificación**: los que son el mismo se juntan en un solo evento. Manda la copia con más
   prioridad (fijada, luego manual, luego la más reciente). **La fecha y la hora salen siempre de
   esa copia principal**, nunca de la IA.
4. **Pulido con IA**: en eventos con varias copias, la IA mejora el título, el lugar y el resumen
   combinando lo que dice cada una. Solo toca texto.

**Lo nuevo de algo que ya existe se suma, no crea otro evento.** El caso típico es algo que se
repite (un curso, una reunión semanal) y el aviso de una de sus sesiones («Sesión 3: …», con el
tema de ese día y otro enlace): si cae en un día y una hora de la serie y habla de lo mismo, la IA
lo cuenta como el mismo evento y el aviso se une a la serie, con sus mensajes y enlaces. Antes la IA
dejaba la sesión aparte y el día salía con dos eventos.

**La serie conserva su nombre; lo de cada sesión queda en su día.** En un evento que se repite, el
nombre, el lugar y el detalle salen de las copias que hablan de la serie entera (los avisos que
dicen «todos los martes», la copia de Google, lo que corrijas a mano), no del aviso de un día,
aunque sea el más reciente. Lo que dice el aviso de una sesión (su nombre, su lugar, su detalle,
su enlace) se muestra en la agenda **solo en el día de esa sesión**; los demás días muestran lo de
la serie. Cuenta como aviso de una sesión el que tiene fecha en un día en que la serie ocurre y se
mandó a más tardar ese día (uno fechado después es un resumen); si hay varios, vale el último.
Esto es de memex: en Google Calendar la serie se ve con su nombre general todos los días.
`GET /calendar/events` lo entrega en `sesiones`. Para rehacer un evento ya armado con una regla de
armado nueva: `memex-calendar-sync consolidate --reescribir <id>`.

En la página, el panel **«Descartados y fusiones»** lista los pares con su resultado (fusionados,
separados, pendiente), quién decidió (IA con su porcentaje, regla, o manual) y la razón; filtro
Recientes / Todos. Cada par enlaza al mensaje de origen.

Mientras un evento nuevo tenga un posible duplicado sin decidir, **no se envía a tu calendario
externo**: si resulta ser una copia, nunca llega duplicado. Y si un posible duplicado vigente
lleva más de dos horas sin resolverse (o hay dos eventos tuyos a la misma hora que nadie revisó),
sale una alerta. `memex-calendar-sync sync-status` muestra la cuenta en la línea «Duplicados».

### Conflictos de horario

- Dos eventos **distintos e importantes** (fijados, creados a mano, o confirmados/provisionales)
  que se pisan en horario quedan como **conflicto pendiente de revisión**. memex nunca los junta ni
  descarta uno: decidís vos.
- Solo cuentan eventos con hora que se solapan de verdad; un evento de todo el día (cumpleaños,
  feriado) no choca con una reunión. Los anuncios no cuentan.
- Entre dos series recurrentes, el choque se muestra una sola vez con «×N» y el rango de fechas.
- Panel **«Conflictos»** (filtro Próximos / Todos): al hacer clic, el calendario salta a esa fecha,
  resalta los dos eventos y abre el detalle.
- Se resuelve cambiando los eventos (moverlo, borrarlo, cambiar su estado). Si el choque deja de
  existir, el conflicto desaparece solo en la siguiente unificación.

### Inspector de evento

Clic en cualquier evento abre un panel lateral con: fecha y horario, lugar (con nombre y dirección
del catálogo si se resolvió), repetición, estado y su porqué, si está fijado, si cuenta para
conflictos, el origen, el resumen y **todas las copias que lo forman** (cuál es la principal, cuáles
eran duplicadas, y enlace a cada mensaje de origen).

### Participantes

De los eventos de Google, memex guarda organizador e invitados. Si el correo de un participante
coincide con una persona de tu libreta, en el grafo queda «X organiza este evento» o «X asiste».
Perilla: **«Contar como asistente a quien rechazó»** (apagada por defecto; está en el panel
«Sincronización con el proveedor»). A vos mismo y a las salas
nunca se los enlaza.

### Sincronización con Google Calendar

- **Traer (pull)**: baja los eventos de tu Google Calendar directo, sin IA. Las veces siguientes
  solo trae los cambios. La primera vez (o con «completa») trae unos 6 meses hacia atrás y 12 hacia
  adelante. Lo que creaste a mano en Google entra con prioridad alta.
- **Escribir de vuelta (push)**: manda tu calendario unificado a Google. Es lo único que *sale* de
  memex. No duplica lo que ya tenés en Google y no entra en bucle con sus propios ecos.
- **Política por cuenta**: qué estados salen (por defecto solo **confirmados**) y desde cuándo se
  **crean** (por defecto, lo que todavía no terminó; una serie sin fin siempre sale). Si algo ya
  escrito cambia a un estado que no sale, se borra de Google. Pasar de fecha no lo borra: lo que
  memex escribió a tiempo queda en Google como historia, igual que tus citas pasadas.
- **Retirar lo escrito en retrospectiva**: si la política estuvo un rato en «todo el histórico»,
  memex habrá creado en Google eventos que ya habían pasado (viajes, citas viejas, anuncios).
  `memex-calendar-sync retract --account N` los retira y deja lo que se escribió a tiempo.
- La escritura de vuelta se activa o desactiva por cuenta.
- La cuenta se conecta con el mismo Google que conectaste en `/cuenta` (no hace falta autorizar
  aparte).
- Hoy el único proveedor es Google Calendar.

**Ciclo automático**: cada 30 minutos (si está activado; arranca apagado): traer → IA de
duplicados → unificar → pulir → escribir de vuelta.

**Panel «Sincronización con el proveedor»**:

- **Salud** en una frase: funcionando (con cuándo fue la última bajada), desactualizado (más de 24
  h), error, nunca sincronizado o sin cuentas. Avisa si la sincronización automática está apagada.
- Por cuenta: última bajada, estado del cursor («al día», «hará una sync completa», «sin primera
  sync») y si escribe en el proveedor.
- Botón **«Sincronizar ahora»**: trae de Google y unifica al momento (sin IA ni escritura de
  vuelta), y te dice cuántos nuevos, cambiados y borrados hubo.
- **Corridas recientes**: cada bajada y subida con sus contadores.
- Perilla **«Gastar LLM en eventos pasados»** (apagada por defecto): así la IA de duplicados y el
  pulido no gastan en eventos ya vencidos. Lo saltado se retoma si la prendés.

### Recordatorios del calendario que se vuelven tareas

Un evento **de todo el día, confirmado, cuyo título empieza con un verbo de acción** («Pagar
arriendo», «Renovar certificado», «Enviar informe») es algo que *hacer*, no algo que *pasa*. Cada
ocurrencia de los próximos 7 días se convierte en una tarea con esa fecha límite (categoría según el
verbo). Se crea una sola vez: si la completás o cancelás, no revive. Detalle en la guía de tareas.

**Por comando:**

- `memex calendario list [--since D] [--until D]` · `show <id>`
- `memex calendario add --title T --date D [--time HH:MM] [--end-time] [--end-date] [--location] [--description] [--fijado] [--every daily|weekly|monthly|yearly [--interval N] --byday MO,WE --until D | --count N]`
- `memex calendario update <id> ... [--series | --instance D [--following]]`
- `memex calendario rm <id> [--series | --instance D [--following]]`
- `memex calendario estado <id> confirmado|provisional|anuncio`
- `memex calendario fijar <id> [--off]` · `memex calendario fijar-regla add|rm|list --match T`
- `memex calendario conflicts` · `memex calendario sync-status` · `memex calendario help`
  (resumen de estos comandos)
- Mantenimiento (`memex-calendar-sync`): `pull --account N [--full]`, `push --account N`,
  `retract --account N`, `accounts`, `add-account --provider google --label L --account-id N [--write-back]`,
  `set-push-policy --account N --commitments confirmado,provisional --past-days 0|N|todo`,
  `set-write-back --account N [--off]`, `dedup`, `recheck [--series]`, `consolidate`, `merge`,
  `classify`,
  `set-llm-past on|off`, `set-asiste-declined on|off`, `authorize` (cuentas antiguas).
- `memex-tareas recordatorios` (recordatorios → tareas a mano).
- **Por Telegram**: «¿qué tengo esta semana?», «¿hay choques?», «¿funciona la sincronización?» se
  responden al momento. «Agendá dentista el martes a las 3», «movelo al jueves», «borrá la clase del
  lunes», «fijá mis clases de inglés», «ese evento es confirmado» llegan como propuesta con botón
  para confirmar.

---

## Radar (`/radar`)

**Qué hace.** Un lugar para mirar cuando quieras lo que **quizás te interese pero no está
confirmado**. Nada de lo que hay ahí es un compromiso ni aparece en tu agenda.

- **Eventos anunciados**: los anuncios del calendario (convocatorias, charlas, ferias con fecha)
  de los próximos 14, 30, 45 (por defecto) o 90 días, agrupados por día, con hora, lugar y quién lo
  anunció.
- **Ofertas y descuentos**: correos de los últimos 30 días que el filtro de relevancia etiquetó
  como oferta, **y** que vienen de alguien que ya te escribe cosas relevantes o que el filtro marcó
  relevantes (p. ej. un descuento de algo en tu lista de deseos). La publicidad de desconocidos
  sigue fuera. Una etiqueta «relevante» marca estas últimas.
- **Me interesa** (en un anuncio): pasa a **provisional**, entra a «Mis eventos» y al resumen
  diario, y sale del radar. Es tu palabra: ninguna regla lo vuelve a bajar.
- **Descartar** (anuncio u oferta): solo lo esconde del radar. No borra: el evento sigue en el
  calendario como anuncio y el correo sigue en tus datos. Se puede deshacer (hoy solo por la API:
  `DELETE /radar/anuncio/{id}/descartar` o `DELETE /radar/oferta/{id}/descartar`).
- Cada elemento enlaza al correo original.

**Por comando:** no tiene comando propio. El equivalente de «Me interesa» es
`memex calendario estado <id> provisional`. **Por Telegram**: «me interesa la charla del jueves»
llega como propuesta de cambiar el estado, con botón para confirmar.

---

## Transporte: «¿llego a tiempo?»

**Qué hace.** Mira tu próximo evento con hora y lugar conocido, tu ubicación actual y el tiempo de
viaje, y te dice si ya tenés que salir. Es pura aritmética, sin IA.

- Hora para salir = inicio del evento − tiempo de viaje − un colchón (10 min por defecto).
- Resultados: **a tiempo** (todavía no hace falta salir), **salí ya** (faltan 30 min o menos para la
  hora de salida), **vas tarde** o **sin datos** (falta tu ubicación, la ruta o la hora).
- Solo considera eventos de las próximas 24 h, con hora (no de todo el día), con lugar ubicado en el
  mapa, y que no sean anuncios.
- Modo de viaje por defecto: en auto (el servicio también sabe calcular a pie, en bicicleta y en
  transporte público).
- **Aviso automático**: un chequeo cada 10 minutos (arranca apagado) manda un aviso a tus
  notificaciones cuando toca salir o vas tarde. Para no gastar consultas de mapas, no calcula nada
  si el evento está a más de 2 horas.
- Depende de tener tu ubicación: la manda la app del celular (ver «Ubicación» abajo).

**Por comando:** `memex-transport next-arrival` (solo consulta, no manda aviso). No está en el
asistente de Telegram ni tiene pantalla en el panel. Por API: `GET /transport/next-arrival` (la
misma consulta).

---

## Lugares y ubicación (geo)

**Qué hace.** Mantiene tu **catálogo de lugares** y convierte direcciones en puntos del mapa, para
que calendario, finanzas y el aviso de transporte hablen del mismo lugar.

### Catálogo de lugares

- Cada lugar es una fila única, aunque aparezca escrito de formas distintas («Calle 1 # 2-3» y
  «calle 1 2-3» son el mismo sitio si el mapa lo reconoce igual).
- **Lugares de referencia**: declarás los tuyos (Casa, Trabajo, Universidad) con su dirección; se
  ubican una vez. Si repetís el nombre, se reemplaza (mudarse es normal). El plan de un asunto los
  usa para recomendar cosas cercanas.
- El listado muestra cada lugar y cuántos eventos y pagos lo usan.

### Lugares de los eventos

- Al unificar el calendario, el lugar escrito de cada evento se busca en el mapa y se enlaza al
  catálogo. Los enlaces virtuales (videollamadas, URLs) se saltan.
- Cada texto se busca **una sola vez**: el mismo texto no vuelve a gastar consultas.
- El inspector del evento y `show` muestran el nombre y la dirección del lugar. Esto es lo que
  permite el aviso «¿llego a tiempo?».
- Los pagos también pueden tener lugar (por tu ubicación en el momento del cobro, o a mano); ver la
  guía de finanzas.

### Ubicación (pings) y viajes

- memex puede recibir tu ubicación del teléfono (puntos con hora) y guardarla completa como
  historial. De ahí salen «dónde estás ahora» y «dónde estabas a tal hora».
- Convierte coordenadas en dirección o nombre de negocio cercano, y si vas rápido te marca «en
  tránsito» sin gastar consultas.
- **La app del celular** (Android) la manda sola: en su pantalla «Celular» se prende «Mandar mi
  ubicación» y llega aunque la pantalla esté apagada (Android muestra una notificación fija mientras
  tanto). El ritmo depende de si te movés: quieto, un «sigo acá» cada 10 min; moviéndote, un punto
  cada 20 s cuando avanzaste 30 m (los tres valores se ajustan ahí mismo). Cómo instalarla y
  conectarla al PC: `docs/movil.md`.
  Todavía no existe «lugares donde estuve» (agrupar la historia por permanencia).
- Herramientas de mapa por comando: ubicar una dirección, estimar tiempo y distancia de un viaje
  (con hora de salida para tener en cuenta el tráfico), y resolver una coordenada a lugar. Proveedor:
  Google Maps u OpenRouteService.

**Por comando:**

- `memex geo places` · `memex geo places add --name Casa --address "Calle 1 # 2-3, Ciudad"`
- Mantenimiento (`memex-geo`): `geocode --address A`, `trip --from A --to B [--mode] [--depart]`,
  `place --point lat,lng`, `ping --point lat,lng` (simula una ubicación del teléfono).
- **Por Telegram**: «¿qué lugares tengo guardados?» se responde al momento; «guardá mi trabajo en
  Calle 1 # 2-3» llega como propuesta con botón para confirmar.

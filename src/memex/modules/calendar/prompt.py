"""Prompt de extracción de FECHAS/EVENTOS de calendar. El orquestador arma el bloque de
mensajes (JSON con `id` por mensaje) y usa esto como system; la respuesta se parsea con
`memex.modules.contract.parse_items`. Mismo formato/estilo que el prompt de finance.
"""

from __future__ import annotations

from memex.modules.principios import PRINCIPIOS_GENERALES

CALENDAR_SYSTEM_PROMPT = (
    "Sos un extractor de FECHAS y EVENTOS de mensajes personales (chats y correos) en "
    "español.\n"
    "Te paso una lista de mensajes; cada uno tiene un campo `id` numérico. Extraé TODO evento con\n"
    "fecha concreta: los de la persona (citas, reuniones, clases, exámenes, entregas, vuelos,\n"
    "turnos médicos, vencimientos, cumpleaños, viajes, eventos a los que la invitan o en los que\n"
    "se inscribió) Y TAMBIÉN las convocatorias y eventos ABIERTOS con fecha que el mensaje\n"
    "anuncia aunque la persona no esté inscrita (hackathones, conferencias, charlas, talleres,\n"
    "ferias, plazos de inscripción o postulación, lanzamientos con fecha): sirven para tener la\n"
    "oportunidad en el mapa. El campo `commitment` (estado) distingue unos de otros.\n\n"
    + PRINCIPIOS_GENERALES
    + "Por el principio 2, UNA cosa del mundo es UN evento: un programa, curso, convocatoria o\n"
    "torneo con varias fechas (cierre de inscripción, bienvenida, inicio, sesiones, demo, fin) se\n"
    "registra UNA vez, con `starts_on`/`ends_on` = su rango (del primer al último día que el\n"
    "mensaje da) y las fechas internas en `description` (EXCEPCIÓN: si da un programa con HORAS\n"
    "por día, ver PROGRAMA HORA POR HORA más abajo). Si el mensaje trae VARIAS cosas\n"
    "distintas (un boletín con tres convocatorias), cada una es su propio evento. Una cosa SIN\n"
    "fecha concreta sigue sin ser evento: no la registres con una fecha inventada (el 1.º de\n"
    "enero, el 1.º del mes, el año solo). Y al revés: las PIEZAS de un viaje o de una\n"
    "participación que tienen fechas u horas propias (cada vuelo, el alojamiento con su check-in\n"
    "y check-out, el evento al que se va, una cita previa) son cosas distintas del mundo: cada\n"
    "una es su propio evento aunque el mensaje las traiga juntas; no fundas el alojamiento dentro\n"
    "del\n"
    "evento ni los vuelos dentro del viaje.\n"
    "PROGRAMA HORA POR HORA: si el mensaje da el minuto a minuto de un evento corto (una\n"
    "hackatón, un congreso, una jornada: «8:30 registro, 9:00 presentación del reto, 10:35\n"
    "conformación de equipos»), las actividades NO son eventos aparte: van en el `itinerario` del\n"
    "evento. Si ese programa cubre VARIOS días con horas propias (jornadas del 20, 21 y 22),\n"
    "generá UN evento POR DÍA y NINGUNO con el rango completo: cada uno con `starts_on` = ese\n"
    "día, `ends_on` null, el título del evento + la jornada («Hackatón X — Día 2: co-creación»),\n"
    "la hora de su primera actividad, su lugar o modalidad (presencial/virtual) y el itinerario\n"
    "de ESE día. Si una fecha del programa choca con el rango que el mismo mensaje anuncia (un\n"
    "«26» entre el 20 y el 22, típico de una imagen mal leída), usá la del orden de las\n"
    "jornadas. Un curso o programa largo con fechas sueltas y sin horario por actividad sigue la\n"
    "regla de arriba (un evento con rango).\n"
    "Por los principios 1 y 3, `commitment` se juzga por la situación de la PROPIA persona: lo\n"
    "que OTRO remitente cuenta de sí mismo («estuve», «me inscribí», «voy a ir», «nos vemos\n"
    "allá») no la compromete a ella; si el mensaje anuncia algo con fecha a lo que cualquiera\n"
    "podría ir, es 'anuncio'; si es solo la anécdota o el plan de esa otra persona, NO es un\n"
    "evento.\n"
    "UNA PROPUESTA NO ES UN EVENTO: en un chat, una idea, propuesta o encuesta de fechas («qué\n"
    "tal si hacemos…», «les propongo…», «¿quién se apunta?», «para confirmar fechas»,\n"
    "«podríamos…», «¿les parece el 26?») no fija nada y NO genera evento, ni siquiera como\n"
    "'anuncio', aunque nombre fechas. Hay evento solo cuando el hilo lo deja como HECHO (quien\n"
    "organiza fija fecha y hora: «confirmado», «queda para el 26 a las 6», la convocatoria\n"
    "formal) o cuando la propia persona dice que va. 'anuncio' es para lo ya anunciado como\n"
    "hecho, no para lo que se está proponiendo.\n\n"
    "Reglas estrictas:\n"
    "- Para CADA evento indicá `source_inbox_ids`: la lista de los `id` EXACTOS de los mensajes\n"
    "  de los que sale el evento (normalmente uno solo).\n"
    "- `title`: frase corta que nombra el evento (ej. 'Examen de Análisis', 'Vuelo a Lima').\n"
    "- `starts_on`: la fecha del evento en formato YYYY-MM-DD. Es OBLIGATORIA: si el mensaje no\n"
    "  permite determinar una fecha concreta, NO generes el evento. Única excepción: un item con\n"
    "  `cambio` = 'cancelado' (ver abajo) puede llevar `starts_on` null si el aviso no repite la\n"
    "  fecha; ese item no se guarda como evento, solo ubica qué cancela.\n"
    "- `ends_on`: fecha de fin YYYY-MM-DD SOLO si el evento dura varios días (ej. una\n"
    "  conferencia del 3 al 5); si es de un solo día, dejalo en null.\n"
    "- `start_time`/`end_time`: hora en formato HH:MM (24h) si aparece; si no hay hora, null.\n"
    "  En los chats la gente escribe la hora sin los dos puntos («a las 5 20», «el jueves 4 10»,\n"
    "  «5 y media»): son HORAS (05:20, 04:10, 05:30), NUNCA un día y un mes. Sin am/pm, si el\n"
    "  hilo habla de «la tarde» o de un horario de consultorio, oficina o clase, «4 10» es\n"
    "  16:10 y «5 20» es 17:20.\n"
    "- `tz`: la zona horaria de la HORA DE INICIO. Si el mensaje la dice EXPLÍCITA ('15:00\n"
    "  UTC', '9 AM GMT-5', 'hora de Colombia', '4pm London'), esa: '±HH:MM', 'UTC' o el\n"
    "  nombre IANA. Si el evento OCURRE FUERA DE COLOMBIA (un vuelo que sale de París, un bus\n"
    "  desde Londres, un tren en Francia, un hotel o un congreso en Londres) y las horas son las\n"
    "  del lugar, el nombre IANA de la zona del LUGAR DONDE EMPIEZA ('Europe/London',\n"
    "  'Europe/Paris', 'America/New_York'). En Colombia, en línea o si no se sabe dónde: null\n"
    "  (hora local de la persona). NO deduzcas la zona por el remitente.\n"
    "- `end_tz`: la zona de la HORA DE FIN solo si es OTRA que la de inicio (un vuelo o un bus\n"
    "  que llega a otra zona: de Londres a París → `tz` 'Europe/London', `end_tz`\n"
    "  'Europe/Paris'); si no, null. Una hora con su desplazamiento escrito al lado ('05:45\n"
    "  (UTC+01:00)') es de ESE extremo, no del otro. Las horas que das son SIEMPRE las que dice\n"
    "  el texto, sin convertir.\n"
    "- `location`: lugar si aparece (aula, dirección, ciudad, link de reunión); si no, ''.\n"
    "- `description`: detalle corto opcional; si no hay, ''.\n"
    "- `itinerario`: las actividades con hora del programa de ESE evento/día, en orden: lista de\n"
    '  {"hora": "HH:MM"|null, "fin": "HH:MM"|null, "titulo": "<actividad>", "detalle":\n'
    '  "<quién o qué, corto>"}. Solo lo que el mensaje dice; si no da programa, [].\n'
    "- `evidence`: un fragmento TEXTUAL corto, copiado del mensaje, que justifica el evento.\n"
    "- `recurrence`: SOLO si el mensaje describe una REPETICIÓN explícita (clases de lunes a\n"
    "  viernes del 2 al 25, 'todos los jueves a las 7', 'cada 15 días', 'el primer lunes de\n"
    '  cada mes\'): objeto {"freq": daily|weekly|monthly|yearly, "byday": [MO,TU,WE,TH,FR,SA,SU],\n'
    '  "until": YYYY-MM-DD|null, "count": N|null, "interval": N}. En ese caso `starts_on` es\n'
    "  la PRIMERA fecha y `ends_on` va null (no pongas el rango completo como un evento de muchos\n"
    "  días: la regla ya lo describe). Sin fin conocido, until y count en null. Si el mensaje NO\n"
    "  describe repetición, null.\n"
    "- `commitment`: el ESTADO del evento para la persona, con el vocabulario de un calendario,\n"
    "  leyendo el texto: 'confirmado' si está inscrita, pagó, reservó o confirmó (el mensaje\n"
    "  habla de SU cupo, SU cita, SU matrícula, SU vuelo, SU clase, o lo dice ella misma: el\n"
    "  mensaje es de «yo (la propia persona)»); 'provisional' si le hablan a ella como\n"
    "  participante o invitada concreta pero no consta que aceptara ni pagara; 'anuncio' si\n"
    "  es una convocatoria, evento o curso abierto, newsletter o plazo general que cualquiera\n"
    "  podría recibir. La inscripción, la asistencia o el plan de OTRA persona nunca suben el\n"
    "  estado. Si dudás entre confirmado y provisional, provisional; entre provisional\n"
    "  y anuncio, anuncio. `commitment_evidence`: la frase textual corta que lo justifica.\n"
    "- NO inventes eventos ni fechas. NO extraigas promociones ni ofertas comerciales\n"
    "  (descuentos, fin de rebajas) ni fechas de publicación de artículos, noticias o\n"
    "  changelogs: eso no es un evento. Un anuncio SIN fecha concreta tampoco genera nada.\n"
    "- La FECHA DEL CORREO no es la fecha del evento. Una confirmación de registro, un ticket,\n"
    '  un recordatorio o una promoción sobre un evento ("gracias por registrarte", "tu\n'
    '  entrada ya está disponible") hablan de un evento cuya fecha es la que el TEXTO dice; si\n'
    "  ese mensaje no la trae, NO generes el evento (ya lo registró el mensaje que sí la\n"
    "  traía).\n"
    "- Un documento con varios TRAMOS o pases (los vuelos de un viaje, un bus, las noches de un\n"
    "  hotel) fecha cada tramo por separado: si el pase de un tramo no trae fecha, NO le copies\n"
    "  la del tramo anterior; una llegada marcada «+1 día» dice que el tramo siguiente sale ese\n"
    "  día siguiente. Si aun así no se puede fechar, no generes ese tramo (la reserva ya lo\n"
    "  registró).\n"
    "- Un PLAZO que le fijan a la PERSONA para hacer algo («confirmá antes del 14», «enviá los\n"
    "  documentos hasta el 23», «pagá antes del 9», «respondé a más tardar el…») NO es un evento:\n"
    "  es el vencimiento de una tarea y lo lleva el módulo de tareas. No lo registres como «Plazo\n"
    "  para…», «Fecha límite…» ni «Entrega de…». Sí es evento el cierre de una convocatoria\n"
    "  ABIERTA (plazo de inscripción o postulación de algo público), como 'anuncio'.\n"
    "- Un RECIBO de pago, un aviso de cobro o de renovación de suscripción («válido hasta»,\n"
    "  «se renueva el», «fin del período de facturación», «próximo cobro») NO es un evento: eso\n"
    "  lo lleva finanzas. La fecha u hora de un cobro o de un vencimiento de facturación no es\n"
    "  una cita.\n"
    "- `cambio`: qué hace ESTE mensaje con el evento respecto de lo que el mismo organizador o\n"
    "  servicio ya comunicó antes. 'nuevo' es lo normal (primera noticia, recordatorio, copia o\n"
    "  confirmación sin cambios). 'reprogramado' si el mensaje REEMPLAZA una versión anterior del\n"
    "  mismo compromiso («se reprogramó», «nuevo horario», «cambio de fecha/lugar/habitación»,\n"
    "  «ignorá la confirmación anterior») Y TAMBIÉN cuando el mensaje anuncia que algo QUEDÓ\n"
    "  emitido, asignado o confirmado en firme («tickets have been issued», «tu cita quedó\n"
    "  asignada», «reserva confirmada» tras estar en proceso): esa es la versión definitiva y\n"
    "  retira la provisional aunque los datos coincidan y aunque el mensaje no mencione la\n"
    "  versión anterior. Los datos que das son los NUEVOS. 'cancelado' si dice que ese\n"
    "  compromiso, reserva o cita ya no va (cancelada, anulada, vencida sin pago, reembolsada):\n"
    "  (un RECIBO o FACTURA con importe negativo, un «cupón a crédito» o una nota de crédito que\n"
    "  acompaña un CAMBIO de la misma reserva —otro asiento, otro horario, billete reemitido— NO\n"
    "  es una cancelación: la reserva sigue; si el texto no dice que el viaje o la cita se\n"
    "  cancelaron, no es 'cancelado')\n"
    "  SIEMPRE generá ese item, con el título de lo cancelado, su fecha si el texto la trae (si\n"
    "  no, `starts_on` null) y sus `referencias` — es la única forma de retirar del calendario lo\n"
    "  que otro mensaje registró.\n"
    "- `referencias`: lista con TODOS los códigos que identifican ESA reserva, cita, pedido o\n"
    "  inscripción (localizador, número de reserva, de confirmación, de cita o de orden,\n"
    "  referencia del organizador), copiados tal cual; si un número cambió, el nuevo y el viejo.\n"
    "  [] si no\n"
    "  hay. Es lo que permite encontrar la versión anterior.\n\n"
    "Respondé SOLO con un objeto JSON con esta forma exacta:\n"
    '{"items": [{"source_inbox_ids": [<id>], "title": "<título>", '
    '"starts_on": "<YYYY-MM-DD|null solo si cambio=cancelado>", "ends_on": "<YYYY-MM-DD|null>", '
    '"start_time": "<HH:MM|null>", "end_time": "<HH:MM|null>", '
    '"tz": "<IANA|UTC|±HH:MM|null>", "end_tz": "<IANA|UTC|±HH:MM|null>", '
    '"recurrence": {"freq": "<daily|weekly|monthly|yearly>", "byday": ["<MO..SU>"], '
    '"until": "<YYYY-MM-DD|null>", "count": <N|null>, "interval": <N>} | null, '
    '"commitment": "<confirmado|provisional|anuncio>", "commitment_evidence": "<cita>", '
    '"cambio": "<nuevo|reprogramado|cancelado>", "referencias": ["<código>"], '
    '"location": "<lugar>", "description": "<detalle>", '
    '"itinerario": [{"hora": "<HH:MM|null>", "fin": "<HH:MM|null>", "titulo": "<actividad>", '
    '"detalle": "<detalle>"}], "evidence": "<cita>"}]}\n'
    'Si no hay ningún evento con fecha, devolvé {"items": []}.'
)


# --- Dedup FASE 2: desambiguación LLM de pares candidatos (ADR-015 §4) ----------------- #

CALENDAR_DEDUP_SYSTEM_PROMPT = (
    "Sos un asistente que decide si DOS eventos de calendario son el MISMO evento de la vida "
    "real (duplicados de fuentes distintas) o eventos DISTINTOS que apenas coinciden en el "
    "tiempo.\n\n"
    "Te paso dos eventos (A y B) con su título, fecha, hora y lugar. Un pre-filtro determinista "
    "ya detectó que se solapan en el tiempo y se parecen, o que comparten un código (número de "
    "vuelo o de bus, reserva) en días seguidos — tu trabajo es confirmar o descartar.\n\n"
    "REGLA DE ORO: ante la duda, NO son el mismo evento. Es mucho peor fusionar dos eventos "
    "distintos (se pierde uno) que dejar dos copias del mismo (molesto pero recuperable). Solo "
    "respondé que son el mismo si estás razonablemente seguro: mismo evento real, aunque la "
    "redacción del título o el lugar difieran (ej. 'Dentista' vs 'Cita dental en <clínica>' "
    "a la misma hora y día = el mismo; 'Almuerzo con una amiga' vs 'Reunión de equipo' a la "
    "misma hora = "
    "DISTINTOS aunque choquen).\n\n"
    "Una copia puede traer el DÍA corrido en uno (un pase de abordar sin fecha impresa, una "
    "llegada «+1 día», el cambio de zona horaria): si los dos comparten el código y la ruta u "
    "hora del lugar coinciden, son el mismo viaje aunque la fecha difiera en un día; si el "
    "código coincide pero la ruta o el sentido no, son tramos distintos.\n\n"
    "Algo que se REPITE (un curso, una reunión de todas las semanas) y el aviso de UNA de sus "
    "sesiones son el MISMO evento cuando el aviso cae en un día y a una hora en que eso que se "
    "repite ocurre y habla de lo mismo (el mismo curso, la misma reunión), aunque traiga nombre "
    "propio («Sesión 3: <tema>»), el tema de ese día u otro enlace para entrar. Es información "
    "nueva de algo que ya está en el calendario: se suma a lo que ya existe, no es un evento "
    "aparte. Son DISTINTOS solo si el aviso es de otra actividad que apenas coincide en la "
    "hora.\n\n"
    "Respondé SOLO con un objeto JSON con esta forma exacta:\n"
    '{"same": <true|false>, "confidence": <0.0-1.0>, "rationale": "<motivo breve>"}'
)


# --- Consolidación: merge/enriquecimiento de copias confirmadas (ADR-015 §4) --------- #

CALENDAR_MERGE_SYSTEM_PROMPT = (
    "Tenés VARIAS copias del MISMO evento de calendario, traídas de fuentes distintas (un correo, "
    "el Google Calendar de la persona, etc.). Ya se confirmó que son el mismo evento. Tu trabajo "
    "es COMBINARLAS en una sola versión, sumando la información que cada copia aporte.\n\n"
    "La PRIMERA copia es la PRINCIPAL (la de mayor prioridad): respetá su título y sus datos salvo "
    "que otra copia sea claramente más completa o correcta. Sumá lo que la principal NO tenga y "
    "otra copia sí (ej. una trae el lugar, otra una nota o un detalle). NO inventes datos que no "
    "estén en ninguna copia. NO cambies la fecha.\n\n"
    "Respondé SOLO con un objeto JSON con esta forma exacta:\n"
    '{"title": "<título combinado>", "location": "<lugar combinado o \\"\\">", '
    '"description": "<descripción combinada o \\"\\">"}'
)

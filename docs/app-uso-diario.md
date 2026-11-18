# La app de uso diario (`/app`)

> **Estado: primera versión (2026-10-19).** El dashboard que ya existía es una consola de
> depuración: sirve para entender qué hizo el sistema con cada mensaje.
> Esta es la otra cara: lo que el dueño usa todos los días, sin ids, métodos ni confianza. Vive en
> el mismo frontend (`frontend/src/cliente/`), con su propio marco, en la ruta `/app`. La app del
> celular abre acá; la consola queda a un toque (el ícono de la llave, arriba).

## Qué entra y qué no

El criterio fue «¿lo voy a mirar o tocar en un día normal?». Entra lo que responde una pregunta
cotidiana y tiene una acción corta. Lo que es revisar, corregir o entender al sistema se queda en la
consola.

| Pestaña | Responde | Acción a mano |
|---|---|---|
| **Hoy** | ¿Qué sigue y a qué hora salgo? ¿Qué tengo que hacer hoy? ¿Quedó algo de plata colgando? ¿Qué hay mañana? | completar una tarea, «Ya lo pagué» / «No aplica» |
| **Agenda** | Los próximos 14 días, día por día, con «salir a las» cuando hay plan de viaje. Por default solo lo tuyo (confirmado o por confirmar); las convocatorias se suman con un toque. | — |
| **Pendientes** | Tareas por cuándo tocan (atrasadas, hoy, esta semana, más adelante, sin fecha) y los asuntos en curso con lo que sigue. | completar (con deshacer) |
| **Plata** | Cuánto salió y entró en el mes, en qué se fue, qué falta resolver, los últimos movimientos. Mismo cálculo que la consola. | resolver cobros pendientes |
| **Avisos** | Lo que memex avisó (resumen del día, plazos, pagos), nuevos primero. Los avisos técnicos del sistema no se mezclan. | abrir (lo marca leído), quitar, marcar todo leído |

**Anotar** (el botón «+», siempre visible): una tarea (qué, para cuándo, si es importante) o un
evento (qué, día, hora opcional, se repite, dónde). Pasa por los mismos caminos que la CLI: el
dedup de tareas («Ya estaba anotada») y el dedup + consolidación del calendario.

**Guardados** (el marcador de la barra de arriba, `/app/guardados`; 2026-11-13): material para
revisar después que no es tarea ni asunto (una herramienta, un post). Entra de dos formas: desde
otra app del celular con Compartir → «Guardar en memex» (se guarda sin preguntar nada y avisa
«Guardado»), o pegando un enlace o una nota en la misma pantalla. El servidor abre el enlace y
anota lo que la página declara de sí misma (título, sitio, descripción; sin LLM, sin costo); si no
se puede leer (pide iniciar sesión), queda el enlace con el texto compartido. El mismo enlace
mandado dos veces es uno solo. Dos estados: por revisar y visto; búsqueda por palabra; borrar. Sin
conexión con el PC, lo que se guarda espera en el celular: se ve arriba de la lista como
«Esperando conexión con tu PC» (se puede abrir o borrar) y entra solo al abrir la app, al volver a
ella, al actualizar o cuando el PC vuelve a contestar. Guardar espera al PC 10 s como mucho antes
de dejarlo en espera; si ya se sabe que no contesta, ni espera. Marcar como visto y borrar lo ya
guardado todavía necesitan conexión. **A propósito no tiene
temas, carpetas ni vínculo con asuntos:** el dueño pidió usarlo primero y decidir después cómo
organizar. Solo recibe texto y enlaces (las fotos compartidas todavía no).

**Colecciones** (el ícono de cajas de la barra de arriba, `/app/inventario`; 2026-11-15):
colecciones de cosas para lo que se quiera llevar: lo que hay en la cocina y toca comprar, los
libros leídos, las películas vistas. Una colección nace en blanco y define lo suyo en «Estados y
campos»: sus estados (opcionales) y sus campos (autor, talla; de texto o de fecha, como cuándo
se leyó). Si alguno de sus estados manda a la
lista de compras, la colección lleva compras: aparece «Por comprar» (y su bloque en «Hoy») con lo
que está en esos estados, lo que bajó a su punto de aviso y lo que por su duración ya debe estar
acabándose. Tocar el nombre de una cosa abre su ficha. Detalle en [`inventario.md`](inventario.md).

**No entra (a propósito):** grafo, identidades, revisión, filtros, relevancia, procesamiento,
prompts, métricas, logs, ingesta, cuentas. Tampoco la edición fina (renombrar, unir, descartar «no
es tarea»): está en la consola y en el asistente de Telegram.

## Decisiones de UX

- **Celular primero.** Pestañas abajo (al alcance del pulgar), botón «+» flotante, columna angosta.
  En pantallas anchas las pestañas suben a la barra de arriba y «Anotar» es un botón.
- **Una idea por fila, filas tocables** (≥ 44 px), la hora a la izquierda, lugar y «salir a las»
  debajo del título.
- **Fechas en palabras**: «Hoy», «Mañana», «Jueves 22 de octubre», «venció hace 3 días». El «hoy» es
  el de Bogotá aunque el navegador esté en otra zona.
- **Acciones optimistas con deshacer**: completar o resolver quita la fila al instante y el aviso
  trae «Deshacer» durante unos segundos.
- **Cada bloque carga por su cuenta**: si una fuente falla, el resto de la pantalla se ve igual y el
  bloque roto ofrece «Reintentar».
- **Español neutro**, sin voseo ni tuteo marcado.

## El resumen de un evento o una tarea

Tocar la fila de un evento o de una tarea abre una hoja con lo que hace falta para actuar, sin
tener que abrir el mensaje y buscar. Responde toda la fila (la hora, el lugar, los márgenes), salvo
sus botones y los paneles desplegados (programa, cómo llegar, preparativos), que llevan
`data-quieto`; lo decide `esToqueEnFila` en `mantener.ts`. La hoja trae:

- **Acceso rápido, arriba.** Solo los enlaces importantes, los que sirven para actuar sobre la cosa
  misma, cada uno con su nombre: «Entrar a la reunión», «Ver la transmisión», «Mi entrada», «Página
  del evento», «Inscripción», «Grupo». El más útil es un botón grande; cada uno se abre o se copia.
  Si hay códigos de reserva o tiquete, van ahí para copiarlos.
- **«Otros enlaces», aparte y más abajo**: una grabación, crear una cuenta, la web. Si
  no hay ninguno importante, son lo único que hay y suben arriba como «Enlaces».
- **Lo que hay que alistar** (los preparativos, con su casilla), ya abierto.
- **Dónde** (con mapa, Uber y cómo llegar si el lugar es exacto), el **detalle** (lo que memex
  anotó al leer el mensaje, con sus enlaces tocables; a veces son solo los horarios) y el
  **programa**, ya abierto.
- **Los mensajes de donde salió**, que se leen ahí mismo, con los enlaces del texto tocables.
- **«Cambiar o quitar»** lleva al menú de correcciones (el mismo del toque largo o del «⋯»).

**La fila no tiene botones.** Bajo el nombre van iconos que dicen qué trae el
resumen: el enlace para entrar, la ruta (cómo llegar y Uber), el programa, lo que hay que alistar y
los mensajes de origen. El de lo que hay que alistar toma color según lo que falta (coral si el aviso
ya pasó, amarillo si es hoy, verde si todo está listo). Lo único que se toca aparte es el «⋯» del
menú. La franja «salir a las» conserva su «Pedir Uber»: es la acción del momento de salir y no tiene
resumen propio.

Los enlaces se leen del texto, sin modelo (`src/memex/documentos/enlaces.py`): se clasifican por el
sitio al que llevan y se descarta lo que no sirve para actuar (imágenes, darse de baja, redes del
pie, «ver en el navegador», «añadir al calendario»). Un correo escribe el enlace a la vista y,
pegada entre «< >», su redirección de rastreo: es el mismo destino y solo se ofrece el visible. La
misma sala escrita dos veces (el Zoom con y sin contraseña) sale una, con la dirección completa. Los
del propio evento llegan en
`/calendar/events` (`enlaces`); los de sus mensajes, en `/documentos/relacionados?ids=…&titulo=…`.
Un boletín anuncia varias cosas: cuando un mensaje trae más de seis enlaces útiles, solo se ofrecen
los que quedan junto a la mención del evento, y si no se encuentra la mención, ninguno (es mejor no
ofrecer un enlace que ofrecer el de otro evento); el mensaje se puede leer entero debajo.

### «Abrir en Gmail»

Abre el correo exacto, no una búsqueda. La dirección se arma con el hilo de Gmail del correo
(`X-GM-THRID`, que Google documenta en sus extensiones de IMAP como el mismo identificador de la
web): `https://mail.google.com/mail/?authuser=<cuenta>#all/<hilo>`. Se entra por el selector de
cuentas de Google (`accounts.google.com/AccountChooser?Email=…&continue=…`): si la cuenta tiene
sesión en el navegador sigue de largo; si no, pide iniciarla y después continúa al correo. Sin el
selector, Gmail mandaba a su página de publicidad cuando la cuenta no tenía sesión. Probado en una
cuenta real el 2026-11-17.

- Los correos nuevos traen el hilo desde la ingesta (`payload.gmail_thrid`). A los ya guardados se
  lo pone `POST /inbox/gmail-hilos` (o `memex-inspect gmail-hilos`): le pregunta a Gmail por IMAP,
  sin modelo ni costo.
- Un correo sin hilo (ya no está en la cuenta, o la carpeta cambió) sigue abriendo como antes: una
  búsqueda por su Message-ID, que deja una lista con un renglón.
- En el celular la app de Gmail se queda con cualquier dirección de `mail.google.com` y abre la
  bandeja de entrada; Google no documenta una forma de abrir un correo concreto en su app. Ahí
  sirve «Leer aquí».

## Piezas

| Ruta | Qué es |
|---|---|
| `frontend/src/cliente/shell.tsx` | El marco: barra de arriba, pestañas de abajo, «+», insignia de avisos sin leer. |
| `frontend/src/cliente/pages/` | `hoy`, `agenda`, `pendientes`, `plata`, `avisos`. |
| `frontend/src/cliente/anotar.tsx` · `datos.ts` | La hoja «Anotar» y sus dos escrituras. |
| `frontend/src/cliente/dias.ts` · `salida.ts` | Lógica pura (fechas en palabras, eventos del día, grupos de tareas, «salir a las»), con tests. |
| `frontend/src/cliente/ui.tsx` | Filas de evento, tarea y pago; secciones, vacíos, carga y error. |
| `frontend/src/cliente/ficha.tsx` · `enlaces.ts` · `useDocumentos.ts` | El resumen de un evento o una tarea; juntar y nombrar sus enlaces (con tests); los mensajes de donde salió. |
| `frontend/src/cliente/pages/inventario.tsx` · `inventario-ficha.tsx` · `inventario-coleccion.tsx` · `inventario.ts` | La pantalla «Inventario», la ficha de una cosa, la hoja de una colección y sus datos (con tests). API `/inventario`. |
| `frontend/src/cliente/pages/guardados.tsx` · `guardados.ts` · `recibir-compartido.tsx` | La pantalla «Guardados», guardar con cola sin conexión (con tests) y el recibo de lo compartido. |
| `frontend/android/…/compartir/CompartidoPlugin.java` · `src/mobile/compartido.ts` | memex en el menú Compartir de Android: recibe el texto y lo entrega una vez a la app. |
| `/guardados` (`src/memex/guardados/`, tabla `guardados`) | Guardar, listar, marcar visto, borrar; lectura de la cabecera de la página en segundo plano, negándose a direcciones de la red propia. |
| `POST /tareas` | Alta rápida de una tarea (mismo dedup que `memex tareas add`; devuelve `deduped`). |
| `POST /calendar/events` | Alta rápida de un evento manual (mismo camino que `memex calendario add`). |

Lo demás reusa la API que ya existía (`/calendar/events`, `/transport/plan`, `/tareas`,
`/finance/*`, `/notifications`, `/asuntos`).

## Pendiente

- Detalle de un asunto dentro de la app (hoy abre la vista de la consola, que ya es de uso diario).
- Editar una tarea o un evento desde la app.
- Notificaciones push en el celular (hoy siguen por Telegram).
- Búsqueda («¿cuándo era lo del certificado?»), probablemente vía el asistente.

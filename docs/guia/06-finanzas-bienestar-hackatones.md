# Finanzas, bienestar y hackatones

Esta sección cubre tres áreas: **Finanzas** (la plata que entra y sale, sacada de tus correos,
chats y extractos del banco), **Bienestar** (tus hábitos y cuánto los cumplís) y **Hackatones**
(las competencias de programación que aparecen en tus mensajes). Para cada una: qué hace, para qué
sirve y cómo se usa desde el dashboard, la consola y el asistente de Telegram.

---

## Finanzas (`/finanzas`)

### Qué hace

- Lee tus correos, chats y documentos (recibos, alertas del banco, avisos de la tarjeta, extractos)
  y saca de ahí cada **movimiento de plata**: monto, moneda, rubro, contraparte (a quién le pagaste
  o quién te pagó), fecha, lugar y una descripción corta.
- Deja un **libro contable limpio**: el mismo cobro suele llegar por dos o tres vías (el recibo del
  comercio, la alerta del banco, el extracto), y memex los reconoce como **un solo** movimiento.
- Las redes sociales no se leen para finanzas: los movimientos viven en correos, chats y documentos.
- Las publicidades y los montos en cero no generan nada.

### Movimientos: entró, salió, se movió o no

- **Sentido**: cada movimiento es un **ingreso** (entró) o un **egreso** (salió).
- **Estado**, para saber si la plata de verdad se movió:
  - **completada**: se movió. Es lo único que suma en los totales.
  - **fallida**: el cobro fue rechazado; no se movió plata.
  - **pendiente**: una cuenta por pagar o un cobro que todavía no pasó.
  - Lo fallido y lo pendiente se guardan igual (para tener la traza), se ven en la lista tachados y
    apagados, pero **no suman**.
- **Reembolsos**: una devolución, nota crédito o reversión entra como «plata que vuelve». No cuenta
  como ingreso: **descuenta del gasto** de su rubro. En la lista aparece en azul con la marca
  «devolución».
- **Monedas**: cada monto se guarda en su moneda original. Las monedas **nunca se suman entre sí**
  (no hay tipo de cambio en los totales); si tenés movimientos en más de una, arriba aparece un
  selector de moneda.

### La vista por periodo

- **El periodo manda**: arriba elegís un **mes** (con flechas para ir al anterior o al siguiente) o
  una ventana de **3, 6 o 12 meses**, o **Todo**. El resumen, las categorías y la lista se recortan
  a ese periodo.
- Cambiar de mes es instantáneo, y el periodo y los filtros quedan en la dirección de la página: si
  recargás o guardás el enlace, volvés a la misma vista.
- **Cabecera**: una cifra grande con lo que **gastaste** en el periodo; debajo, cuántos movimientos
  fueron, el promedio por mes (si el periodo tiene varios meses), cuánto **te devolvieron** (ya
  descontado), cuánto **entró** y en cuánto quedás (balance).
- **Ritmo del mes en curso**: si mirás el mes actual, te dice cuántos días van y cuánto habías
  gastado a esta misma altura en los meses anteriores, y si vas por encima o por debajo (en plata y
  en porcentaje). Así un mes a medias no parece barato.
- **Tira de meses**: doce columnas con dos barras finas (lo que salió y lo que entró). Es también el
  navegador: al tocar un mes, el periodo salta a ese mes. Resalta los meses que entran en la cifra
  grande.
- **Cobros sin mover**: si en el periodo hay cobros fallidos o pendientes, una nota al pie lo dice y
  aclara que aparecen en la lista pero no suman.

### Extractos del banco y meses incompletos

- Un mes con el **extracto del banco** trae todos los movimientos; uno sin extracto solo tiene los
  cobros que llegaron por correo, y la cifra queda corta.
- La vista **avisa qué meses del periodo no tienen extracto** («falta el extracto de …: de ese mes
  solo están los cobros que llegaron por correo»). Solo avisa si otros meses sí lo tienen.
- En el **mes en curso** explica que el extracto sale cuando el banco cierre el mes y que la cifra va
  a subir; en ese caso no hace la comparación de ritmo, para no darte un «vas por debajo» falso.
- **Subir extracto**: botón arriba a la derecha. Acepta PDF, ZIP e imágenes (varios a la vez). El
  selector deja elegir un CSV, pero un CSV suelto se rechaza con el motivo; dentro de un ZIP sí se lee.
  Se leen los movimientos y se **deduplican** contra los que ya estaban: un cobro que llegó por
  correo y también aparece en el extracto queda como uno solo. Te avisa cuántos movimientos leyó, o
  si ese extracto ya estaba.
- El extracto también se puede entregar mandándoselo al bot de Telegram, por consola
  (`memex-documentos add <archivo>`) o dejándolo en la carpeta vigilada del cliente local (ver la
  sección de documentos).

### En qué se fue (categorías)

- Lista de rubros con gasto en el periodo, de mayor a menor, cada uno con su barra, su monto, cuántos
  movimientos y qué porcentaje del gasto representa.
- **Tocar un rubro filtra** la lista de movimientos a ese rubro; tocarlo de nuevo quita el filtro.

### Rubros y la regla por contraparte

- Los rubros son una **lista cerrada**: comida, transporte, software, servicios, entretenimiento,
  educación, salud, compras (productos físicos), transferencia (plata a o de una persona), traspaso
  (entre cuentas propias, por ejemplo recargar tu billetera desde tu banco), ingreso (pago recibido
  por trabajo), rendimientos (intereses) y otros.
- **«Otros» es solo para lo que no se sabe qué es.**
- **Regla por contraparte** («este comercio es comida»): cuando el extracto trae solo un nombre raro,
  vos sabés qué es. Guardás la regla una vez y se aplica a **todo lo de esa contraparte, pasado y
  futuro** (al extraer, al registrar a mano y hacia atrás).
  - En la vista: el **cuadrito de color** de cada fila es un selector de rubro. Elegir uno ahí guarda
    la regla y te dice cuántos pagos se actualizaron. Si la fila no tiene contraparte, no hay regla
    posible y el cuadrito no se puede tocar.
  - Tu regla siempre pisa la que haya decidido el modelo, nunca al revés.
  - Quitar una regla no cambia lo ya clasificado; solo deja de mandar hacia adelante. La vista no
    tiene botón para quitar ni para listar reglas: por comando (`memex finance rubro --list`,
    `--remove`), por el asistente o por la API (`GET /finance/rubros`, `POST /finance/rubros/remove`).
- **Reclasificación** (mantenimiento): relee lo que quedó en «otros», resuelve lo obvio sin IA
  (por ejemplo, una recarga desde tu propio banco es traspaso; intereses son rendimientos) y le
  pregunta al modelo el resto. Lo que el modelo decide con suficiente confianza queda como regla; lo
  que no reconoce sigue en «otros».

### Lista de movimientos

- Agrupada **por día**, como el extracto de un banco; o en lista plana ordenada **por monto** (para
  ver el gasto más grande). Un botón alterna entre las dos.
- **Filtros**: buscar por contraparte o detalle; «Todo / Salió / Entró»; un rubro; y la casilla
  **«Incluir lo que no se movió»** (fallidos y pendientes). «Limpiar filtros» los quita.
- **Tocar el nombre de una contraparte** filtra la lista a todo lo suyo.
- Colores: el gasto en tinta normal, lo que entró en verde, lo devuelto en azul, lo que no se movió
  tachado y apagado.
- Cada fila muestra el **lugar** del pago cuando se conoce (nombre y dirección).
- Se pagina de a 25.

### Suscripciones y compromiso mensual («Se repite»)

- Una suscripción aparece por **tres caminos**:
  - **Lo dice el recibo.** Si el comprobante declara que el cobro se repite («plan mensual, se
    renueva el 1 de noviembre»), la suscripción nace **con el primer recibo**, con su periodo y su
    próxima renovación.
  - **Por el ritmo de los cobros.** Si nadie lo declara, memex mira tus cobros: agrupa por proveedor
    y moneda y busca una cadencia. El indicio fuerte es que caiga **el mismo día del mes**, no que el
    monto sea idéntico (hay servicios que cobran distinto cada mes). Necesita al menos dos cobros, y
    que sea un rubro donde cobrar cada mes es lo normal (software, servicios, entretenimiento,
    educación, salud): el restaurante al que vas siempre no es una suscripción.
  - **La cargás vos**, con el botón **«Agregar»**: para lo que pagás por un medio que memex no ve, o
    que todavía no tuvo cobros.
- Cada una se muestra por **el nombre que reconocés** (la app, el plan) y, debajo, **quién cobra**:
  una tienda de aplicaciones factura a nombre de la razón social del desarrollador, y con ese nombre
  no la reconocerías.
- El panel «Se repite» muestra el **compromiso mensual** (cuánto tenés comprometido por mes, por
  moneda), y por cada suscripción: cadencia en palabras, monto típico (con «aprox.» si varía) y
  **cuándo es el próximo cobro**.
- Las que llevan más de dos periodos sin que se les vea un cobro pasan a un grupo aparte y plegado,
  **«N sin cobros recientes»**, con la fecha del último cobro. No cuentan en el compromiso mensual.
  No siempre están canceladas: muchas veces solo falta **subir el extracto** del banco de esos
  meses. Si la cancelaste, decilo con «La cancelé» y deja de aparecer.
- **Administrarlas** (menú de los tres puntos en cada fila):
  - **Corregir…**: nombre, monto, cada cuánto se cobra y próximo cobro.
  - **La cancelé**: deja de listarse y de contar en el compromiso mensual.
  - **No es una suscripción**: deja de proponerse.
  - Cualquiera de las dos últimas se puede **deshacer** desde el aviso que aparece.
  - Lo que tocás queda fijado: memex no lo vuelve a pisar, solo le suma los cobros que vea.
- La lista se actualiza **sola** con cada ciclo de finanzas (y al instante cuando agregás, corregís
  o resolvés un cobro).
- **Aviso de renovación**: el sistema de notificaciones te avisa unos días antes de que se cobre una
  suscripción activa (para cancelar a tiempo o tener saldo).

### Pagos por regularizar

- Arriba de todo, si hay, aparece **«por regularizar»**: cobros **fallidos o pendientes** que no
  tuvieron un pago exitoso posterior a la misma contraparte en 30 días. Es lo único de la pantalla
  que te pide una acción.
- Cuando se registra el pago, desaparece solo. Si no llega ningún recibo, lo cerrás vos desde la
  fila:
  - **«Ya lo pagué»**: sale de la lista y **pasa a contar como gasto** en su fecha. Si memex ya
    tenía registrado ese pago (mismo proveedor y monto, con pocos días de diferencia), solo lo
    cierra: la plata no se suma dos veces.
  - **«No aplica»**: sale de la lista y no cuenta. Para lo que no era una deuda (el aviso de un
    contrato, algo que quedó registrado de otra forma).
  - El aviso que aparece trae **«Deshacer»**.
- **Un mismo cobro es una sola fila**: la factura que emitió el proveedor y el intento de cobro que
  falló ya no salen como dos deudas, y resolver una cierra la otra.
- Si después de decir «ya lo pagué» llega el recibo, memex lo empareja solo y no lo cuenta doble.
- También te llegan como **aviso** (uno por pago pendiente) y aparecen en el **resumen diario**; lo
  viejo vuelve con cadencia, no todos los días.
- **Cuándo recordar un pago**: podés fijar, por pago, «recordámelo cada N días» y/o «no antes de
  tal fecha» (con una nota opcional). El pago sigue en la vista; solo cambia con qué frecuencia te lo
  mencionan. Hoy se fija por la API (`PUT /finance/pending/{id}/recordatorio`, y `DELETE` para
  quitarlo); no hay botón en la vista ni comando de consola para esto.
- **Asuntos de pago**: un asunto que trata de pagar algo (una factura, una mora) se cierra solo
  cuando finanzas registra el pago completado a esa contraparte.

### Duplicados: dedup en dos fases y consolidación

- **Cada aviso se guarda tal cual llega** («crudo»). Después memex decide cuáles son el mismo cobro.
- **Fase 1 (sin IA, al guardar)**: compara con los movimientos cercanos por monto y tiempo. Lo
  clarísimo lo marca como «el mismo»; lo dudoso lo deja como candidato; lo distinto queda solo.
- **Fase 2 (con IA, después)**: un juez decide los candidatos dudosos (confirmar o rechazar).
- **Consolidación**: cada grupo de duplicados se funde en **un solo movimiento** (el que ves en la
  vista), tomando lo más completo de cada aviso. La unión de los mensajes de origen se conserva.
- Reglas que evitan errores:
  - Dos movimientos del **mismo mensaje o documento** nunca se fusionan (un extracto no lista dos
    veces el mismo cobro).
  - **Fuentes independientes pesan más**: si lo reportan observadores distintos (el extracto del banco
    y el correo del comercio), mismo monto y mismo día ya bastan para ir al juez aunque los nombres no
    coincidan. Dos alertas del mismo banco no son independientes: dos cafés iguales son dos cafés.
  - Dos contrapartes que se sabe que son distintas **impiden** la fusión.
  - Un cobro y su devolución, o un intento fallido y el cobro que luego sí pasó, **nunca** se
    fusionan.
  - Montos en **monedas distintas** se comparan con tasas aproximadas pero **nunca** se fusionan solos:
    siempre van al juez.
- **Automático**: un trabajo programado corre la fase 2 y la consolidación periódicamente (se prende
  desde `/procesamiento`).
- **Mantenimiento**: si cambian las reglas, se pueden re-marcar los pares de todo lo cargado; si el
  juez se equivocó, se corrige su instrucción y se re-juzga el par (no se toca la decisión a mano).

### Lugar del pago

- Si el comprobante trae un lugar, se guarda con el movimiento.
- Podés **asociar un pago a un lugar** de tu catálogo de lugares («este pago fue en X»), por id del
  catálogo o por texto (que se busca en el mapa si hace falta), o quitarlo.
- Hay un enriquecimiento por **ubicación GPS**: para pagos con hora exacta busca dónde estabas en ese
  momento y resuelve el negocio o la dirección. Si lo resuelve, gana sobre el texto del comprobante
  (que se conserva). Solo funciona si hay pings de ubicación registrados.
- La contraparte **nunca** se busca en el mapa sola.

### Registrar a mano y borrar

- **Registrar**: podés anotar un gasto o ingreso directo (monto, moneda, sentido, estado, pago o
  reembolso, rubro, contraparte, lugar, fecha). Por esta vía se consolida y conecta al instante, sin
  IA. La contraparte se liga a tu directorio de personas y organizaciones.
- **Varios hechos de una misma factura** (por ejemplo, el gasto y el comercio nuevo) se pueden
  agrupar en un **evento** para que se procesen juntos.
- **Ver el detalle** de un pago (incluido su lugar resuelto).
- **Borrar** un pago elimina el movimiento y todos sus avisos crudos. Es **definitivo**; sirve para
  deshacer un registro equivocado.
- **Totales agrupados**: por contraparte, rubro, mes o moneda, con los mismos filtros de la lista.
- Todo lo de este apartado (y asociar un lugar) se hace por comando o por el asistente de Telegram:
  la vista `/finanzas` no tiene botones para registrar, borrar ni asociar un lugar.
- Por API: `GET /finance/transactions` (movimientos con filtros), `GET /finance/pending` (por
  regularizar) y `GET /finance/subscriptions` (suscripciones); y para escribir,
  `PUT`/`DELETE /finance/pending/{id}/resolucion` (ya lo pagué / no aplica / deshacer),
  `POST /finance/subscriptions` (agregar) y `PATCH /finance/subscriptions/{id}` (corregir o cancelar).

### Inspección y actividad del módulo

- El interruptor **Inspección** muestra, por cada movimiento, el **texto original** del que salió,
  enlaces a los **mensajes de origen** y el número del movimiento.
- Con Inspección encendida aparece la **actividad del módulo**: última corrida, cantidad de llamadas
  al modelo, movimientos extraídos y descartados y costo por corrida, con enlace al mensaje de cada
  una.
- Los **errores** que muestra son los que siguen **sin resolver** en los últimos 14 días, explicados
  en palabras. Un fallo que el reintento arregló (por ejemplo, una respuesta del modelo que se cortó
  por larga y después salió bien) ya no aparece. El historial completo está en Métricas.
- Si todavía no hay movimientos, la vista lo dice y muestra esa actividad para saber si el módulo
  corrió.

### Por comando

Desde la consola (`memex finance …` o `memex-finance …`):

- `memex finance register --amount 25000 --currency COP --category comida --counterparty "<comercio>"`:
  registrar un movimiento (también `--direction`, `--status`, `--kind reembolso`, `--place`,
  `--occurred-at`, `--event`, `--json`).
- `memex finance list` y `memex finance summary --by counterparty|category|month|currency`: listar y
  totalizar (`--q --category --direction --status --since --until`).
- `memex finance pending [--days 30]`: pagos por regularizar.
- `memex finance resolve --id N --paid | --dismiss | --undo`: ya lo pagué / no aplica / deshacer.
- `memex finance subs [--all]`, `memex-finance subs-detect`, `memex finance subs-set --id N --status activa|cancelada|descartada`:
  suscripciones.
- `memex finance subs-add --name "<app o plan>" --amount 59000 --currency COP --renews-on 2026-11-01 [--period monthly] [--provider "<quién cobra>"]`
  y `memex finance subs-edit --id N [--name --amount --period --renews-on --notes]`: cargar una a
  mano y corregirla.
- `memex finance rubro --counterparty "<comercio>" --category comida [--note]`, `--list`,
  `--remove "<comercio>"`: reglas de rubro.
- `memex finance show --id N`, `memex finance set-place --id N (--place-id N | --text "<lugar>" | --clear)`,
  `memex finance rm --id N`.
- `memex start` / `memex end` / `memex cancel`: agrupar varios registros en un evento.
- Mantenimiento: `memex finance remark [--dry-run]` (re-marcar la fase 1), `memex finance geo`
  (lugar por GPS); y solo con `memex-finance` (bloqueados para el agente): `dedup [--pair <id>]`,
  `consolidate`, `recategorize [--dry-run]`.

Por el asistente de Telegram:

- Contarle un gasto o ingreso, o mandarle la **foto de un recibo** o un pantallazo de pago: lo
  registra **sin pedir confirmación** (corregir cuesta menos que confirmar todo).
- Mandarle el **PDF del extracto** (o un ZIP o una imagen): lo lee en el acto y te responde qué salió.
- Decirle «este comercio es comida», «este pago fue en tal lugar», «borrá ese pago», «cancelá esa
  suscripción», «agregá el gimnasio como suscripción» o «ese cobro ya lo pagué»: te lo propone con
  un botón para confirmar.
- Preguntarle por pagos, totales o suscripciones: consulta con los mismos comandos.

---

## Bienestar y hábitos (`/bienestar`)

### Qué hace

- Lleva tus **hábitos** (compromisos que se repiten) y cuánto los **cumplís**.
- Distingue dos cosas:
  - **Hábito**: la regla que vos definís: un nombre, **qué cuenta** (una actividad, por ejemplo
    «gimnasio», o una categoría entera), la **cadencia** (diaria o semanal) y la **meta** por periodo
    (cuántas veces).
  - **Registro**: cada vez que lo cumplís («fui al gimnasio hoy»).
- **No es un diario libre**: si registrás algo que ningún hábito activo cubre, se **rechaza** y te
  devuelve la lista de hábitos válidos, para que uses uno o crees el que falta.
- No lee tus correos ni usa IA: los registros los crea el asistente (o vos por consola) con los datos
  ya ordenados. Dos registros iguales son dos cumplimientos (no se deduplican).

### Categorías

- Lista cerrada: **comida, higiene, ejercicio, grooming, salud, otros**. Una categoría que no está en
  la lista se guarda como «otros» (no se rechaza por eso).
- Cada registro lleva además una **actividad** concreta (por ejemplo «almuerzo», «gimnasio»), una
  descripción libre, la fecha y datos extra opcionales (por ejemplo, calorías).

### La página

- **Indicadores**: total de registros, hábitos activos, **mejor racha** y **adherencia de hoy**
  (cuántos hábitos cumpliste en el periodo actual sobre el total).
- **Adherencia**: por cada hábito, su cadencia, el avance del periodo actual contra la meta
  (por ejemplo 1/1), la **racha** y una fila de cuadritos con los últimos 14 periodos (verde =
  cumplido). Una luz indica el estado: cumplido, racha viva pero el periodo actual todavía pendiente,
  o sin racha.
- **La racha tiene gracia**: un periodo en curso incompleto no la rompe; un periodo pasado que no
  cumpliste sí.
- **Crear un hábito**: formulario con nombre, actividad (tiene que coincidir con la actividad de los
  registros), cadencia (diario o semanal) y meta. **Borrar** con el ícono de papelera (pide
  confirmación).
- **Por categoría**: cuántos registros hay de cada categoría, con barras.
- **Actividad reciente**: los registros, más nuevos primero, filtrables por categoría.
- La adherencia no se guarda: se calcula cada vez contando registros por periodo, en tu zona horaria.
- Los registros se conectan en el grafo con el hábito que cumplen.

### Por comando

- `memex bienestar register --category ejercicio --activity gimnasio [--description] [--occurred-at] [--detail '{"…"}'] [--event]`:
  registrar un cumplimiento.
- `memex bienestar list [--days N | --since --until] [--category] [--activity]`: listar registros.
- `memex bienestar summary [--days N]`: total y conteos por categoría y actividad.
- `memex bienestar habit add --name "<nombre>" --cadence daily|weekly [--target N] (--activity <act> | --category <cat>)`,
  `habit list [--all]`, `habit rm --id N`: gestionar hábitos.
- `memex bienestar adherence [--periods 14]`: adherencia y rachas.

Por API: `GET /bienestar/registros`, `GET /bienestar/summary`, `GET|POST /bienestar/habits` y
`DELETE /bienestar/habits/{id}` (lo que usa la página) y `GET /bienestar/daily` (conteo por día y
categoría en tu zona horaria; no tiene gráfico en la página). Los registros no se crean por la API
ni por la página.
- `memex bienestar help`: resumen de estos comandos. Los mismos verbos existen como
  `memex-bienestar …` (el comando del módulo, al que `memex bienestar` reenvía).

Por el asistente de Telegram: contale lo que hiciste («hoy fui al gimnasio») y lo registra como
cumplimiento del hábito que corresponda (te muestra la propuesta con botón de confirmación). También
podés pedirle que cree un hábito o que te diga cómo vas.

---

## Hackatones (`/hackathones`)

### Qué hace

- Lee tus **correos, chats y redes sociales** y saca los **hackatones, datathons, game jams, retos de
  programación y competencias** reales que aparecen.
- No extrae cursos, talleres, webinars, ofertas de empleo ni publicidad genérica.
- Por cada uno guarda: nombre (lo único obligatorio), fechas de inicio y fin, **fecha límite de
  inscripción**, modalidad (presencial, online, híbrido o desconocida), lugar o plataforma, enlace de
  inscripción, organizador, tecnologías o temas, premios, requisitos, una descripción corta y la cita
  del mensaje que lo justifica.
- No inventa datos: lo que el mensaje no dice queda vacío.
- El mismo hackatón anunciado varias veces (mismo nombre y misma fecha de inicio) queda como uno solo.

### La página

- Tabla con hackatón (con enlace a la convocatoria si hay) y organizador, fechas, inscripción,
  modalidad, lugar, tecnologías y premios, de lo más reciente a lo más viejo.
- **Filtro por modalidad** arriba a la derecha.
- Si está vacía, revisá en `/procesamiento` que el módulo esté habilitado y haya corrido.

### Por comando

No tiene comandos propios ni acciones por Telegram: se alimenta solo del procesamiento de mensajes.
Por API: `GET /hackathones/events` (filtros por modalidad y rango de fechas de inicio).

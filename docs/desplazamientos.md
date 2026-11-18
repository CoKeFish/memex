# Desplazamientos: tiempos de viaje y planificación del día (diseño)

> **Estado (2026-10-14): S1 «destinos» y S2 «plan del día» construidos** (geocoding prendido,
> anclas con alias, lugares gruesos, `memex-geo places coverage`; tramos por compromiso en carro
> y transporte público con trazado real, `GET /transport/plan`, `memex-transport plan`, rutas en
> /mapa, «salir a las» en la agenda y «Salidas de hoy» en el resumen). S3 (avisos con tráfico) y
> S4 (GPS) en diseño. Se apoya en el [subsistema geo](subsistema-geo.md) y en el daemon de
> transporte que ya existen; los motivos por los que antes no hacían nada están en «Por qué no
> funcionaba».

## Qué queremos

Que memex sepa **cuánto se tarda en llegar a cada cosa del calendario** y lo use para:

1. **Planificar el día**: ver la secuencia de compromisos con lugar y, entre uno y otro, cuánto se
   tarda, a qué hora salir y en qué modo (a pie, transporte público, carro/Uber).
2. **Detectar choques**: dos compromisos seguidos sin tiempo para moverse de uno al otro («la clase
   termina 15:00 en el Centro y la cita es 15:20 en el Norte: no llegás»).
3. **Avisar a tiempo**: «salí a las 13:20» antes de cada compromiso, con el tráfico del momento.
4. **Responder al preguntar**: «¿a qué hora salgo para la cita?» en el asistente de Telegram.

Todo determinista: Maps + aritmética. El LLM no decide horas ni rutas.

## Qué ya existe

| Pieza | Estado | Qué hace |
|---|---|---|
| Servicio de mapas (`geo/service.py`, Google / OpenRouteService) | hecho | geocodificar texto, tiempo de viaje entre dos puntos por modo (`driving`, `walking`, `transit`), con tráfico en Google |
| Catálogo de lugares (`geo_places`, FK `place_id` desde el calendario) | hecho, **vacío** | lugar canónico por usuario; el calendario lo llena al consolidar si el geocoding está prendido |
| Daemon «¿llego a tiempo?» (`memex.transport`) | hecho, **apagado** | próximo evento con hora y coordenadas + ubicación actual + viaje → `on_time` / `leave_now` / `late`, aviso por el `Notifier` |
| Entrada de GPS (`POST /gateway/location/pings`) | hecho, **sin app** | 0 pings: no hay «dónde estoy ahora» |
| Resumen diario, notificaciones persistentes, dashboard /calendario | hechos | donde esto se va a mostrar |

## Por qué no funcionaba

Medido el 2026-10-14 sobre los próximos 30 días: **40 compromisos, 31 con un lugar escrito, 0 con
coordenadas**. Cuatro causas, en orden (las dos primeras las resuelve S1):

1. **El geocoding está apagado**: `MEMEX_CALENDAR_GEOCODE` y la llave de Maps no están en los
   contenedores → la consolidación nunca resuelve lugares → `geo_places` vacío → el daemon no
   encuentra ningún evento «con coordenadas».
2. **Los lugares del campus no geocodifican**: «Edificio de Ingeniería», «Auditorio
   Principal», «Salón 101 Sede Centro» son nombres internos; Google no los conoce (medido en
   junio: la mayoría de los `location` eran aulas). Hace falta un **catálogo de anclas** del dueño.
3. **No hay origen**: sin GPS, el daemon no sabe desde dónde salís. Hoy eso lo deja en `unknown`.
4. **El job `transport` está apagado** por diseño hasta que lo anterior exista.

## Diseño

Tres capas nuevas sobre lo existente: **destino** (dónde es cada cosa), **origen** (dónde vas a estar
antes) y **plan del día** (la secuencia con sus tramos). El aviso y las superficies consumen el plan.

```mermaid
flowchart LR
  cal["Calendario consolidado<br/>(eventos con hora)"] --> dest["Destino<br/>catálogo + anclas + geocode"]
  dest --> plan["Plan del día<br/>tramos: origen → destino<br/>viaje · salir a las · holgura"]
  origen["Origen<br/>evento anterior · base por horario · GPS"] --> plan
  maps["Maps (Distance Matrix)<br/>con caché por tramo"] --> plan
  plan --> legs[("transport_legs<br/>(persistido, sin red al leer)")]
  legs --> ui["/calendario · resumen diario · asistente"]
  legs --> daemon["Daemon transport<br/>recalcula con tráfico<br/>→ aviso «salí a las»"]
  legs --> conf["Choques<br/>→ aviso al planificar"]
```

### 1. Destino: que cada compromiso con lugar tenga coordenadas

- **Prender el geocoding** al consolidar (ya existe; es configuración + llave en Doppler). Los lugares
  virtuales se saltan (ya); «Lima», «Bolivia», «Estados Unidos» geocodifican a una ciudad/país: se
  marcan `coarse` y no entran al plan (un país no es un destino al que se calcula un viaje).
- **Anclas del dueño** (`geo_places` con `source='ancla'`): lugares que Google no conoce o que el
  dueño nombra a su manera: *casa*, *la universidad*, *el instituto de idiomas*, *la clínica dental*. Cada
  ancla tiene **alias** (`geo_place_aliases`: textos que la nombran, «Edificio de Ingeniería»,
  «Auditorio Principal») y una regla determinista en la consolidación: si el `location` contiene un
  alias (palabra completa, sin acentos ni mayúsculas; el más largo gana) → ese lugar, **sin llamar a
  Maps**. La pasada de alias corre siempre (con el geocoding apagado también) y sobre todos los
  compromisos: un alias declarado hoy corrige lo que Maps resolvió mal ayer y rescata un «sin
  resultados» cacheado. Alta por CLI: `memex-geo places add --name … --address … | --point lat,lng
  --alias "…"` y `memex-geo places alias --name … "…"`; un alias de menos de 4 letras se rechaza
  (emparejaría de más). Las anclas y alias viven en la base de datos, nunca en el repo (privacidad).
- **Lugares gruesos** (`geo_places.coarse`): si el proveedor devuelve un área (país, región,
  ciudad, barrio, código postal) el lugar entra al catálogo marcado; sirve para «dónde estuvo», no
  como destino de un tramo.
- **Cobertura visible**: `memex-geo places coverage [--days N]` clasifica cada compromiso próximo en
  *resuelto*, *grueso*, *virtual* (enlace o «modalidad virtual»/Zoom: no hay viaje), *sin lugar* o
  *sin resolver*, y agrupa los textos sin resolver para que el dueño cree el ancla o alias que
  falta. La fila en /calendario queda para S2. No se adivina (doctrina: geo opera sobre lugares
  precisos).
- **Los datos propios de Google Maps** (casa, trabajo, sitios guardados, historial de ubicaciones)
  **no tienen API**: Google Maps Platform describe el mundo, no la cuenta del usuario. La única vía
  es la exportación de [Google Takeout](https://takeout.google.com) («Maps» → lugares etiquetados y
  guardados; el historial de ubicaciones ya solo se exporta desde el teléfono). Si el dueño exporta
  ese archivo, memex puede importarlo como anclas (`memex-geo places import-takeout`, no construido:
  se construye contra el archivo real, no contra un formato supuesto).

### 2. Origen: desde dónde salís

Orden de resolución, de más a menos cierto, para el tramo hacia el compromiso *E*:

1. **GPS fresco** (cuando exista la app): último ping con menos de N minutos → es el origen. Hoy no
   hay pings; la capa queda enchufada por el seam `StoredLocationSource` que ya existe.
2. **El compromiso anterior del día con lugar**, si termina (o empieza, si no tiene fin) antes de
   *E*: salís de ahí. Encadena el día: casa → clase → cita → casa.
3. **Casa**, solo para el primer tramo del día (no hay compromiso anterior): el ancla *casa* si
   existe; si no, el tramo queda `sin origen` y se muestra, no se inventa.

**Decisión del dueño (2026-10-14): el origen lo dice el calendario.** Dónde vas a estar antes de
cada compromiso es el lugar del compromiso anterior; no hay una «base por horario» que adivine
(queda como perilla opcional para después, si el encadenado falla seguido). Cada tramo muestra de
dónde se asumió que salís, para corregir («hoy salgo de casa») sin tocar código.

### 3. Plan del día: los tramos

Un componente determinista nuevo, `memex.transport.plan`, que para cada día del horizonte (hoy y
mañana; perilla) arma la lista ordenada de compromisos con hora y lugar y calcula un **tramo** por
compromiso:

- `origen` (lugar + cómo se decidió), `destino`, `salida_planeada`, `llegada`, `holgura` respecto
  del compromiso anterior, y **dos estimaciones por tramo**: `uber` (`driving` con tráfico) y
  `transporte público` (`transit`), cada una con su `viaje_s` y su `salir_a_las = inicio − viaje −
  colchón`.
- **Modo — decisión del dueño (2026-10-14): Uber o transporte público, los dos.** Cada tramo se
  calcula y se muestra en ambos («🚌 45 min · salir 13:05 · 🚗 20 min · salir 13:30»). El aviso
  «salí a las» usa por default el **más lento** (transporte público: si llegás en bus, llegás en
  Uber) y menciona la alternativa («si salís en Uber, hasta las 13:30»). Perilla por tramo o por
  ancla para fijar uno («a la universidad siempre en bus»). Reglas deterministas encima: mismo lugar
  o misma ancla → sin tramo; distancia en línea recta < 1,2 km → a pie (un solo modo); vuelos y
  viajes interurbanos (aeropuertos, otra ciudad) → **no se calcula ruta**: el tramo es «llegar al
  aeropuerto N horas antes» con N como perilla (`airport_buffer_min`).
- **Choque**: `llegada > inicio` → «no llegás»; `0 ≤ holgura < colchón` → «justo». Un choque es un
  hecho del plan (se persiste y se avisa), no un veredicto del LLM.
- **Persistencia**: tabla `transport_legs` (una fila por compromiso y fecha de cálculo; la última
  gana). El dashboard, el resumen y el asistente **leen la tabla**, nunca llaman a Maps.
- **Costo controlado**: caché de viajes por (celda origen, celda destino, modo, franja de 30 min del
  día de semana) con vigencia de días para tramos lejanos; para **hoy** se recalcula solo dentro de
  las 2 h previas a la salida (el tráfico de ahora no predice el de la tarde). Estimación: ~10
  tramos/día × 2 modos, ≤ 40 llamadas/día ≈ USD 0,20/día en Distance Matrix; geocodificar los 31
  textos actuales ≈ USD 0,15 una vez. Todo pasa por `llm_calls`-equivalente para geo (`geo_calls`, ya hay
  contador de costo de API en ingesta) y se ve en /costos.

**Hecho (2026-10-14, migración 0124).** `memex.transport.plan` + tablas `transport_legs` (una fila
por compromiso y fecha; la última corrida gana) y `transport_trips` (caché por origen, destino,
modo y franja de media hora del día de semana; vigencia `MEMEX_TRANSPORT_TRIP_CACHE_DAYS`, y para
hoy dentro de la ventana de cálculo se refresca cada `REFRESH_MIN`). Diferencias con el diseño:

- Las rutas salen de la **Routes API** (`computeRoutes`), no de Distance Matrix: mismo precio por
  llamada y además trae el **trazado** (polyline) y las **líneas de transporte público** usadas
  («B12 (bus) → L1 (metro)»). Es una capacidad opcional del proveedor (`RouteProvider`): con
  OpenRouteService el plan funciona solo con duración y sin trazado.
- Carro = `DRIVE` con tráfico a la hora de salida estimada (inicio − colchón − 30 min); bus =
  `TRANSIT` con **«llegar a las»** (inicio − colchón), que respeta horarios reales.
- Un compromiso que **ya empezó** no gasta llamadas (`status = pasado`, usa la caché si la hay).
  Un vuelo no calcula ruta («estar en el aeropuerto `AIRPORT_BUFFER_MIN` antes») y después de él
  el siguiente tramo arranca `sin_origen` (no se sabe dónde quedó la persona).
- `status` mide contra el compromiso anterior: `ok` si algún modo llega con colchón, `justo` si
  llega sin colchón, `no_llega` si ni el más rápido llega (ese es el choque que se avisa). La
  salida recomendada usa el modo **más lento que llega**; si ninguno llega, el más rápido.
- La caché es por lugar del catálogo, no por celda: los tramos van siempre entre lugares
  canónicos, así que es equivalente y más simple.
- El horizonte quedó en **hoy y mañana** (`MEMEX_TRANSPORT_HORIZON_DAYS=2`); el ancla de casa se
  busca por nombre (`MEMEX_TRANSPORT_HOME_NAME`, default «casa»).

### 4. Avisos y superficies

- **Daemon `transport`** (existe): pasa a leer el plan. En vez de «próximo evento con coordenadas»,
  toma el próximo tramo; dentro de las 2 h recalcula con tráfico y emite `transport.leave_by`
  («Salí a las 13:20 hacia la cita; 25 min en carro») — el mismo aviso que ya construye.
- **Choques** (hecho): el job `transport_plan` (cada 30 min, APAGADO por default) recalcula hoy y
  mañana y emite `transport.conflicto` («No llegás a «Cita»: «Clase» termina 13:45 y empieza 14:00
  · 20 min de viaje. Ni en carro alcanza»), una vez por compromiso y día (`dedup_key`), vence al
  empezar el compromiso.
- **Resumen diario** (hecho): bloque «Salidas de hoy» leído de `transport_legs`: «Salir 08:05 en
  transporte público hacia «Clase» (09:00) desde casa: carro 20 min, salir 08:30; transporte
  público 45 min (B12 (bus))»; marca «justo» y «NO LLEGÁS». Los hechos van en `facts.salidas`.
- **/calendario** (hecho): en la agenda, bajo cada evento de hoy y mañana, la línea del tramo
  («salir 08:05 en bus desde casa · carro 20 min · salir 08:30 / bus 45 min (B12 (bus))»), en
  verde/ámbar/rojo según `status`. Solo lectura.
- **/mapa** (hecho): las **rutas reales** del plan (carro continuo, bus punteado; el modo
  recomendado más grueso) sobre el recorrido del día, la misma línea bajo cada parada en el
  panel, y el botón **«Recalcular rutas»** — la única acción de la UI que llama a Maps; muestra
  cuántas llamadas costó. El **recorrido** de cualquier día (pasado o futuro) va **por calles**,
  no en línea recta (pedido del dueño, 2026-10-14): `geo.shapes` pide el trazado UNA vez por par
  de lugares a OpenRouteService (sin costo por llamada; `MEMEX_GEO_SHAPES_PROVIDER`) y lo guarda
  en `geo_route_shapes`; hasta 30 pares nuevos por carga. Solo quedan rectas, a trazos largos, los
  saltos: vuelos / otra ciudad (≥ 150 km), ciudad/país, o un par sin ruta.
- **Asistente / CLI** (hecho): `GET /transport/plan?date=` (lectura) y `POST
  /transport/plan/recompute?date=&days=` (recalcula); `memex-transport plan [--date] [--days]
  [--recompute] [--json]`.
- **/mapa** (hecho 2026-10-14): un punto por lugar (tamaño = cuántas veces), una línea por día (el
  recorrido: pasado continuo, futuro punteado), anclas marcadas aparte, ciudades/países como punto
  sin unir al recorrido (perilla). Rango por preset (últimos/próximos 30 días, ambos), filtro «Mis
  eventos»/«Todo». Lee `GET /geo/map?from&to` (`geo/itinerary.py`, solo DB). **Es lo que dice el
  calendario, no GPS**: cuando exista la app, la traza real se superpone (S4). Teselas de
  OpenStreetMap, sin llave (CARTO pasó a exigir API key; el tema oscuro invierte las teselas por
  CSS).

### Qué NO entra ahora

- Navegación paso a paso o rutas alternativas: se pinta el trazado general y se nombran las
  líneas de bus/metro, nada más. El valor acá es la hora de salida, no la navegación.
- Inferir presencia (estuviste o no) a partir del GPS: diferido a la app.
- Elegir el modo con un modelo: reglas deterministas + perilla del dueño.

## Decisiones del dueño

Tomadas (2026-10-14):
- **Modo**: Uber **y** transporte público, los dos por tramo; el aviso usa el más lento.
- **Origen**: lo dice el calendario (el compromiso anterior); casa solo para el primer tramo del día.

- **Geocoding prendido** (2026-10-14, `MEMEX_CALENDAR_GEOCODE=1` + llave de Maps vía Doppler en los
  contenedores); el dueño pidió probar sin esperar la dirección de casa.

- **Casa declarada** (2026-10-14) como ancla con `memex-geo places add --name Casa --address …`;
  la dirección vive solo en la DB (y en la lista de datos personales fuera del repo). Sin alias:
  en el calendario no aparece salvo en recibos de viajes «A → B», que no son un destino.
- **Horizonte**: hoy y mañana (default `MEMEX_TRANSPORT_HORIZON_DAYS=2`).

Pendientes:
1. **Anclas/alias** para los textos que `coverage` muestre sin resolver (salas y auditorios con
   nombre interno).
2. **Prender el job `transport_plan`** (hoy el plan se recalcula a mano desde /mapa o la CLI) y
   habilitar la Routes API en el proyecto de Google si la primera llamada lo pide.
3. Recibos de viaje «A → B» en el calendario: hoy el lugar es uno de los dos extremos; parsear
   origen/destino (misma deuda que los vuelos).

## Plan incremental

| Paso | Qué entrega | Qué destraba |
|---|---|---|
| S1 — Destinos (**hecho**) | geocoding prendido + anclas con alias + regla alias→lugar + lugares gruesos + `places coverage` + `/mapa` (recorridos por día según el calendario) | compromisos con coordenadas (antes 0/40); verlos en un mapa |
| S2 — Plan del día (**hecho**) | `transport.plan` + `transport_legs` + caché de viajes (`transport_trips`) + Routes API con trazado + API/CLI + tramos en la agenda y rutas en /mapa + «Salidas de hoy» en el resumen + `transport.conflicto` | planificar y ver choques |
| S3 — Avisos | daemon `transport` sobre el plan (prendido) + `transport.conflicto` | «salí a las» con tráfico |
| S4 — GPS | la app del celular ya manda la ubicación (`docs/movil.md`); falta que el plan use el último ping como origen del primer tramo (seam ya existe) | precisión del origen |

S1 y S2 son independientes del GPS: con el encadenado de compromisos y la base por horario el plan
ya es útil. Recomendación: empezar por **S1 + la perilla de modo/base**, medir cobertura real una
semana, y recién ahí S2.

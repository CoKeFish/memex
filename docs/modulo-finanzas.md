# Módulo finanzas — arquitectura

El **registro de movimientos de plata** de memex: extrae **ingresos y egresos** de tus correos y
chats (recibos, alertas del banco, SMS de la tarjeta) y los deja como un libro contable limpio.

Su problema central, en una frase: **el mismo pago llega varias veces** (el recibo por correo + la
alerta del banco + el SMS de la tarjeta). Si los contara todos, contaría una compra como tres. Por
eso su trabajo más fino es **deduplicar**: darse cuenta de que esos avisos son **la misma compra** y
dejar **una sola** transacción real.

La analogía: un contador que recibe el mismo gasto por tres canales y tiene que reconocer que es **un
solo** asiento, no tres.

## Arquitectura

```mermaid
flowchart TB
  subgraph entra["CÓMO ENTRA UN MOVIMIENTO"]
    ext["Mensajes (extracción)<br/>recibos · alertas del banco · SMS"]
    ag["Agente (vos)<br/>memex finance register"]
  end

  cruda[("CRUDOS<br/>cada aviso tal como llega,<br/>sin fusionar")]
  dedup{"DEDUP<br/>¿estos avisos son la misma compra?"}
  cons[("CONSOLIDADO<br/>la transacción real, una sola vez<br/>(= el vértice del grafo)")]
  ident["Directorio de identidades<br/>(¿a quién le pagué?)"]

  ext --> cruda
  ag --> cruda
  cruda -. "resuelve la contraparte" .-> ident
  cruda --> dedup
  dedup --> cons
  cons --> grafo["Grafo de relaciones<br/>(arista a la contraparte)"]
  cons --> front["Vista /finanzas y reportes"]

  classDef store fill:#fde68a,stroke:#b45309,color:#1f2937;
  class cruda,cons store;
```

**De un vistazo:** un movimiento entra por dos lados (mensajes o el agente). Cada aviso se guarda
**crudo** (tal como llegó, sin tocar). El **dedup** decide cuáles avisos son la misma compra, y la
**consolidación** los funde en **una** transacción real — ese consolidado es el dato canónico (lo que
ves en la vista) y el **nodo** del grafo. De paso, la contraparte ("a quién le pagué") se resuelve
contra el **directorio de identidades**.

## Responsabilidades

1. **Extraer movimientos de plata** — ingresos y egresos de correos y chats. Pide monto, moneda,
   categoría, contraparte y fecha, y **clasifica** cada movimiento en vez de omitirlo: `status`
   (¿la plata se movió? `completada` / `fallida` / `pendiente`) y `kind` (`pago` / `reembolso`).
   Publicidad y montos en cero no generan nada.
2. **Guardar cada aviso crudo** — sin fusionar; varios avisos del mismo gasto **coexisten**.
3. **Deduplicar** — reconocer cuándo varios avisos son la misma compra (mismo monto + cerca en el
   tiempo + misma contraparte). Lo clarísimo lo marca solo; lo dudoso lo deja para que la IA decida.
4. **Consolidar** — fundir cada grupo de duplicados en **una** transacción real (la "consolidada");
   es el dato que se lee y se reporta.
5. **Multimoneda** — comparar montos en distintas monedas (con tasas aproximadas) para el dedup;
   **nunca** fusiona automáticamente un cruce de monedas.
6. **Saber a quién le pagaste** — resuelve la contraparte (el texto "Uber") contra el directorio de
   identidades. Si dos movimientos tienen contrapartes **distintas**, no pueden ser el mismo.
7. **Alimentar el grafo** — la transacción consolidada es un nodo, conectado a su **contraparte**
   (identidad) y al **evento** que la originó.
8. **Vía del agente** — podés registrar una transacción directo (`memex finance register`), sin IA;
   por esa vía sí consolida y teje todo al instante.

## Cómo procesa un movimiento de la extracción

Cuando el orquestador procesa un mensaje, llama `finance.persist(...)` con los movimientos que el LLM
extrajo. **Importante:** por esta vía, `persist` solo **deja el movimiento en bruto, lo liga a su
contraparte y lo dedupea**. **Consolidar** (fundir duplicados) y **tejer las conexiones** pasa
**después**, en un ciclo por lotes — no en el momento.

```mermaid
flowchart TD
  start["La extracción entrega los movimientos<br/>que encontró en un mensaje"]
  start --> filter{"¿hay movimientos?"}
  filter -->|no| z["nada que hacer"]
  filter -->|sí| insert["Guarda cada uno CRUDO (tal como llegó)<br/>y le fija la fecha/hora"]
  insert --> who{"¿reconozco la contraparte<br/>en el directorio de identidades?"}
  who -->|sí| link["lo liga a esa identidad"]
  who -->|no| nolink["lo deja sin identidad"]
  link --> dd{"DEDUP: ¿este movimiento ya estaba?<br/>(mismo monto + cerca en el tiempo)"}
  nolink --> dd
  dd -->|"clarísimo: es el mismo"| confirmed["marca el par como 'el mismo' (confirmado)"]
  dd -->|"dudoso"| candidate["lo deja como candidato → la IA decide después"]
  dd -->|"distinto"| alone["queda solo"]
  confirmed --> save["se guarda junto con el mensaje (cursor, atómico)"]
  candidate --> save
  alone --> save
  save -. "MÁS TARDE — ciclo por lotes, no en el momento" .-> cycle["FASE 2: la IA resuelve los dudosos →<br/>CONSOLIDA los grupos en una transacción real →<br/>teje la arista a la contraparte"]

  classDef later fill:#e5e7eb,stroke:#6b7280,color:#374151;
  class cycle later;
```

En palabras:
1. **Guarda crudo** cada movimiento (tal como llegó) y le fija la mejor fecha/hora que tenga (si no
   hay fecha, usa cuándo llegó el mensaje).
2. **Liga la contraparte** a una identidad del directorio, si la reconoce (si no, la deja sin
   identidad).
3. **Dedupea** contra los movimientos cercanos: **clarísimo** → marca "es el mismo"; **dudoso** →
   candidato para la IA; **distinto** → queda solo.
4. **Guarda y cierra** — todo junto con el mensaje, en una sola transacción (si algo falla, se repite).
5. **Lo demás es después** — la IA desempata los dudosos, la **consolidación** funde los grupos en la
   transacción real y recién ahí se tejen las conexiones del grafo.

### Qué nunca se compara y qué pesa más

- **Mismo origen, nunca par.** Dos movimientos extraídos del mismo mensaje o documento son hechos
  distintos por construcción: un extracto no lista dos veces el mismo movimiento, y dos giros
  iguales en días seguidos son dos giros. Antes de esta regla (2026-09-12), 7 de 10 pares marcados
  sobre extractos reales eran filas del mismo extracto.
- **Fuentes independientes pesan más.** Si los dos movimientos los reportan observadores distintos
  (el extracto del banco y el correo del comercio; el aviso de la pasarela y el recibo de la
  tienda, que son correos de remitentes distintos), son dos sistemas viendo el mismo cobro: mismo
  monto + mismo día ya alcanza para ir al juez aunque la contraparte no coincida, y una contraparte
  distinta deja de vetar (el intermediario y el comercio se nombran distinto). Dos alertas del mismo
  banco o dos recibos del mismo comercio no son independientes: dos cafés iguales siguen siendo dos.
  El juez ve el tipo de fuente y el remitente de cada lado, más las descripciones.
- **Con solo fecha, se compara el día.** Una fila sin hora (la de un extracto) se guarda a la
  medianoche de su fecha. Medirla en horas contra una fila con hora era asimétrico: un recibo del
  día siguiente a las 05:00 entraba (29 h) y uno a las 10:00 no (34 h), y el mismo pago quedaba
  contado dos veces. Si alguna de las dos tiene solo fecha, la compuerta compara **días calendario
  locales con uno de holgura** (`DATE_SLACK_DAYS`): el banco suele fechar el cobro un día antes o
  después que el comercio. Entre dos filas con hora, o con fecha inferida de la recepción, sigue
  la ventana en horas.
- **Desfase de contabilización.** A veces el banco registra el cobro varios días después (un
  viaje del día 4 aparece en el extracto el 8), y dos extractos seguidos repiten el movimiento
  del borde con otra fecha. Hasta `POSTING_LAG_DAYS` (4) el par sigue entrando, marcado
  `desfase`, con tres cuidados: solo con el **monto exacto** (misma moneda; entre monedas el
  monto es aproximado y emparejaría cualquier cosa), con la **corroboración de siempre** (fuentes
  independientes o misma contraparte) y solo contra la **fila más cercana** de cada documento
  (un recibo no puede ser dos filas del mismo extracto). Siempre lo decide el juez.
- **Re-marcar lo ya cargado.** `memex-finance remark [--dry-run]` recomputa los pares de todo lo
  cargado con las reglas vigentes: quita los que la regla ya no produce (salvo los que decidió el
  juez) y agrega los nuevos. **Corre solo al inicio de cada ciclo del job `finance`** (es
  determinista y tarda segundos): comparar al insertar solo mira lo nuevo contra lo existente, y
  sin este barrido un par que no se formó al ingresar no se formaba nunca. La FASE 2 y la
  consolidación siguen después (`memex-finance dedup`, `memex-finance consolidate`).
- **Si queda pegado, avisa.** Un posible cobro repetido que lleva más de dos horas sin decidirse
  sale como alerta («posibles cobros repetidos sin resolver»): mientras tanto los totales pueden
  contar de más.
- **Automático.** El job `finance` del scheduler corre esos dos pasos cada
  `MEMEX_SCHEDULER_INTERVAL_FINANCE`. Se enciende desde el dashboard (`/procesamiento`, toggle del
  scheduler + job `finance`) o con `PATCH /processing/scheduler`; el env solo da el arranque y el
  intervalo. Encendido en la instalación del dueño desde 2026-09-12, cada 10 min. El juez va por
  codex: costo 0, ~2 pares por minuto.
- **Re-juzgar.** Si el juez se equivocó por una instrucción del prompt, se corrige el prompt y se
  re-juzga el par con `memex-finance dedup --pair <id>` (repetible); luego `consolidate`. No se
  toca la decisión a mano.

## Las vías de entrada

| Vía | En simple |
|---|---|
| **Mensajes (extracción)** | Automática. Solo guarda crudo + liga contraparte + dedupea. **Consolida después**, en el ciclo por lotes. |
| **Agente** (`memex finance register`) | Vos (o Hermes) registrás una transacción directo, sin IA. Acá **sí** consolida y teje las aristas **al instante**, en la misma operación. |
| **Cierre de evento multi-hecho** | Variante del agente: cuando una factura genera varios hechos, ata la contraparte **por id** a la identidad creada en el mismo evento (sin depender del match por nombre). |

## Precisiones (lo no obvio)

- **La extracción solo deja el movimiento en bruto.** Consolidar (fundir duplicados en la transacción
  real) y tejer las conexiones pasa **después**, en el ciclo por lotes — no al procesar el mensaje.
- **La vía del agente sí hace todo al instante** (consolida + teje en la misma operación).
- **Dos contrapartes distintas impiden la fusión** — aunque coincidan monto y hora, si sabemos que
  son personas/orgs distintas, no son el mismo movimiento.
- **Los cruces de moneda nunca se auto-confirman** — si los montos están en monedas distintas,
  siempre van a revisión (IA), nunca automático.
- **El monto se guarda tal cual** (sin convertir); la conversión solo se usa para **comparar** en el
  dedup.
- **Solo cuenta lo que se movió** (`status = completada`). Un cobro rechazado («payment failed») o
  una cuenta por pagar («saldo pendiente», factura emitida) se guardan con su estado para tener la
  traza (y para los asuntos, que siguen «Pagos Notion» por sus intentos fallidos), pero la API los
  excluye por defecto y el dashboard no los suma. Se pidió esto como **clasificación** y no como
  «ignorá los fallidos» porque el LLM, con la instrucción de omitir, igual los extraía como gasto.
- **Un reembolso no es un ingreso.** Devolución, nota crédito, reversión o contracargo entran como
  `direction = ingreso` + `kind = reembolso`: descuentan del gasto en su rubro y no inflan «lo que
  entró». El dedup nunca empareja naturalezas distintas: un cobro y su devolución, o un intento
  fallido y el cobro que después sí pasó, son dos hechos aunque compartan monto y contraparte.

---

## Rubros: «otros» solo cuando no se sabe

Los rubros son una lista cerrada: comida, transporte, software, servicios, educación, salud,
entretenimiento, **compras** (tiendas y productos físicos), **transferencia** (plata a o de
una persona), **traspaso** (entre cuentas propias: la recarga de la billetera desde el banco),
**ingreso** (pago recibido por trabajo o de una organización), **rendimientos** (intereses) y
otros. La guía de qué es cada uno (`rubros.CATEGORY_GUIDE`) la ven tanto el extractor como la
reclasificación, así clasifican igual. «Otros» es SOLO para cuando no se sabe qué es el
comercio ni el motivo (decisión del dueño, 2026-09-16); antes era el rubro más grande porque
la lista era solo de gastos.

**Regla por contraparte.** Cuando el extracto trae solo el nombre («COMPRA EN SAZONARTE
SAS»), nadie puede adivinar qué es; el dueño sí lo sabe. `memex finance rubro --counterparty
"Sazonarte SAS" --category comida` guarda la regla (`mod_finance_counterparty_rules`, llave
= contraparte normalizada con `memex_norm`) y la aplica a TODO lo de esa contraparte, pasado y
futuro: al insertar (extracción y `register`), al consolidar y hacia atrás. En la vista
`/finanzas` el cuadrito de color de cada fila es un selector: elegir un rubro ahí es lo mismo.
Por Telegram alcanza con decirlo. La regla del dueño (`source=user`) pisa la del modelo
(`llm`), nunca al revés.

**Reclasificación** (`memex finance recategorize [--dry-run]`, mantenimiento): relee lo que
está en «otros» agrupado por contraparte (o por descripción sin montos cuando no hay
contraparte: «Envío con Bre-B»), resuelve determinista lo obvio (recarga desde el propio
banco = traspaso, intereses = rendimientos) y le pregunta al modelo el resto en lotes de 60
(consumer `finance_categorize`, DeepSeek). Lo que decide con confianza ≥ 0,6 queda como regla
`llm` y se aplica; lo que no reconoce sigue en «otros», que es lo correcto.

## Suscripciones (qué se renueva y cuándo)

Una **suscripción** no es una transacción: es la REGLA que las genera (proveedor + cadencia + monto
típico + estado). Vive en finanzas, en `mod_finance_subscriptions`, y sus cargos quedan como
evidencia en `mod_finance_subscription_charges` (un cargo pertenece a lo sumo a UNA, así no se
cuenta dos veces).

**Cómo se deducen** (`subscriptions.py`, determinista, sin LLM): agrupa los egresos consolidados
`completada`+`pago` por proveedor (la identidad del directorio si la hay, si no el nombre
normalizado) y moneda, y busca una cadencia. Lo que enseñaron los cargos reales:

- **El indicio fuerte es el DÍA DEL MES, no el monto.** Hay suscripciones que facturan por uso y
  cobran de 5 a 37 USD siempre el día 1; y recargas de saldo con el importe idéntico en fechas
  sueltas. Una regla tipo «mismo monto cada mes» falla en los dos sentidos.
- Para llamarlo mensual se exige que encaje la mayoría de los **meses** y la mayoría de los
  **cargos**: sin lo segundo, unas compras que por azar rozan el mismo día pasarían por suscripción.
- Las cadencias cortas (semanal/quincenal) piden 4 cargos: con dos, un solo intervalo no es un
  ritmo (dos cuotas de una matrícula separadas 6 días no son una suscripción semanal).
- La ingesta tiene huecos, así que faltar meses **baja la confianza**, no descalifica.

Por eso el detector **propone** con `confidence` y el usuario decide: `pinned` (lo que corrigió no
se pisa) y `status='descartada'` (no era una suscripción; deja de proponerse). `sin_cobros` marca
las que llevan más de dos periodos sin cargo: probablemente canceladas.

**Lo que el recibo declara no espera al segundo cobro** (2026-10-01). Inferir por ritmo tiene un
costo: una suscripción nueva no aparecía hasta el segundo mes, y una con cobros irregulares o
fallidos, nunca. Pero el recibo muchas veces lo dice («plan mensual, se renueva el 1 de
noviembre»). El extractor ahora lo anota en tres campos del `TransactionItem`, que quedan en el
`metadata` de la cruda:

| Campo | Qué es |
|---|---|
| `billing_period` | `weekly` / `biweekly` / `monthly` / `yearly`, **solo** si el mensaje declara que el cobro se repite. No se deduce por el tipo de comercio. |
| `renews_on` | La próxima renovación, solo si el mensaje la dice. |
| `product` | Cómo conoce el dueño lo que pagó (la app, el plan) cuando quien cobra es una razón social o un intermediario. |

Con eso `detect` tiene dos caminos por proveedor+moneda:

- **declarada** (`source='declarada'`, confianza 0,9): nace del PRIMER recibo. Sus cobros son los
  `completada` de ese producto; un `pendiente` declarado (un contrato o alta de plan, todavía sin
  cargo) también la crea, con el monto y el periodo. Si hay historial y su ritmo coincide con lo
  declarado, el ritmo afina el día de cobro.
- **inferida**: lo de siempre, sobre los cargos que ninguna declarada reclamó.

Un producto declarado **no arrastra** el resto de lo que se le compra al mismo proveedor (una
membresía entre muchas compras sueltas): lleva su propia clave (`<proveedor>|p:<producto>`) y su
propio monto. Se queda con la clave llana del proveedor solo si es casi todo lo que ese proveedor
cobra (`PRODUCT_SHARE_FOR_PLAIN_KEY = 0.6`), y una vez elegida la clave no cambia de un mes a otro.

**El dueño administra.** Alta a mano (`create_manual`: algo que se paga por un medio que memex no
lee), corrección (`update_subscription`: nombre, monto, periodo, próxima renovación) y estado
(`cancelada` / `descartada` / `activa`). Lo que toca queda `pinned`: el detector deja de pisarle el
nombre, el monto, la regla y el estado, pero le **sigue refrescando los hechos** (cobros vistos,
último cobro, próxima renovación). `next_renewal_on` nunca queda en el pasado: si pasó, se corre a
la siguiente de la regla (que el cobro no llegue lo dice `sin_cobros`).

**Corre solo.** El detector era solo manual y la lista quedaba vieja; ahora es el tercer paso de
`run_finance_cycle` (después de consolidar), y también corre al resolver un cobro o crear una
suscripción desde la página.

Al correr solo sobre TODO el historial (ya con los extractos del banco) aparecieron dos cosas que
la corrida manual sobre datos parciales no mostraba, y cada una tiene su regla:

- **Un hábito no es una suscripción** (`RECURRING_CATEGORIES`). El restaurante de siempre, una
  transferencia a una persona o los rendimientos de una cuenta también caen «el mismo día cada
  mes». Para INFERIR, además del ritmo, el rubro de la mayoría de los cargos tiene que ser uno
  donde cobrar cada periodo es lo normal: software, servicios, entretenimiento, educación, salud.
  No aplica a lo declarado ni a lo manual: ahí alguien ya dijo que se repite.
- **Las propuestas viejas se borran** (`_drop_stale_proposals`). El detector recalcula todo cada
  vez; una fila que esta corrida no produjo (los cargos se deduplicaron hacia otro proveedor, se
  re-leyeron con otro producto, dejó de calificar) es un resto que duplicaba a la nueva. Nunca
  toca lo del dueño (fijadas, canceladas, descartadas).

`sin_cobros` **no es «cancelada»**: muchas quedan así porque falta el extracto del banco de los
últimos meses, no porque se dieran de baja. Por eso la página las separa en un grupo plegado
(«N sin cobros recientes · ¿las cancelaste, o falta subir un extracto?») con la fecha del último
cobro, fuera del compromiso mensual, y el dueño decide.

`recurrence` guarda la regla en líneas RFC 5545 y se expande con el motor del calendario
(`modules/calendar/recurrence.py`, puro): «cada mes el día 1» significa lo mismo en agenda y en
finanzas. `next_renewal_on` se materializa porque es lo que se lee y por lo que se avisa.

| Vía | Comando |
|---|---|
| Ver qué se renueva y cuándo | `memex-finance subs [--all] [--json]` · `GET /finance/subscriptions` |
| Releer recibos y cargos | `memex-finance subs-detect` (y sola, en cada ciclo de finanzas) |
| Cancelar / descartar | `memex-finance subs-set --id N --status cancelada\|descartada` · `PATCH /finance/subscriptions/{id}` |
| Cargar una a mano | `memex-finance subs-add --name … --amount … --currency … --renews-on …` · `POST /finance/subscriptions` |
| Corregir | `memex-finance subs-edit --id N [--name --amount --period --renews-on]` · `PATCH /finance/subscriptions/{id}` |

El aviso previo lo da el productor `renovaciones` del daemon de notificaciones
(`dias_anticipacion=3` por default). `monthly_commitment()` suma el costo mensual **por moneda**:
no convierte USD a COP, porque una tasa aproximada daría un número que parece exacto y no lo es.

## Cobros que no se movieron: «ya lo pagué» y «no aplica»

Finanzas guarda el aviso de «falló» o «pendiente» (`status`), y `pending_payments` lista los que no
tuvieron un pago posterior al mismo proveedor en 30 días. Faltaban dos cosas, y sin ellas la lista
mentía (2026-10-01):

1. **Nada cerraba un cobro pagado por fuera.** Si el dueño pagó y no llegó un recibo emparejable,
   el «falló» quedaba abierto para siempre. Ahora hay **resolución** sobre el pago consolidado
   (migración 0118: `resolution`, `resolved_at`, `settled_by_id`):
   - `pagado` («ya lo pagué»): sale de lo pendiente y **pasa a contar como gasto** en su fecha
     (`status='completada'`)… salvo que memex ya tenga el pago real de esa obligación (un
     `completada` del mismo proveedor y monto a ±10 días): entonces solo se cierra y apunta a él
     (`settled_by_id`), para no sumar dos veces la misma plata.
   - `descartado` («no aplica»): sale de lo pendiente y no cuenta (no era una deuda, o está
     registrado de otra forma).
   - Se deshace (`unresolve_pending`): la fila vuelve a lo que dicen sus mensajes.
2. **El mismo cobro salía dos veces**: la factura emitida (`pendiente`) y el intento que falló
   (`fallida`). Mismo proveedor, moneda y monto (±1 %) con hasta 10 días de diferencia son UNA
   obligación: la lista las pliega en una fila (`twin_ids`) y resolver una cierra la otra.

La palabra del dueño sobrevive a re-consolidar (`_write_consolidated` respeta `resolution`). Y si
el recibo llega **después** de que dijo «ya lo pagué», `reconcile_resolutions` (en el ciclo, tras
consolidar) le apunta el pago real a la fila que marcó, que deja de sumar.

| Vía | Comando |
|---|---|
| Ver lo pendiente | `memex-finance pending` · `GET /finance/pending` |
| Ya lo pagué / no aplica | `memex-finance resolve --id N --paid\|--dismiss` · `PUT /finance/pending/{id}/resolucion` |
| Deshacer | `memex-finance resolve --id N --undo` · `DELETE /finance/pending/{id}/resolucion` |

En el prompt de extracción, un **contrato o alta de plan** que solo informa el cargo de cada
periodo va `pendiente` con su `billing_period` y **sin fecha inventada**.

**Facturas de débito automático: a propósito no hay regla.** Un servicio que cobra solo manda
únicamente «tenés una factura nueva por X»: no dice si se pagó. Se probó forzarlo a `pendiente` y
se descartó antes de desplegar: obligaría a marcar «ya lo pagué» todos los meses por algo que se
cobra solo. Se deja al criterio del modelo (suele darla por pagada) y la red de seguridad es
determinista: si el débito falla llega el aviso de fallo, aparece en «por regularizar», y al
resolverlo `_real_payment` encuentra la factura ya contada y no la suma otra vez.

## La vista `/finanzas`

El **periodo manda**. Arriba se elige un mes (con flechas) o una ventana de 3, 6 o 12 meses, o todo;
de ahí cuelgan el resumen, las categorías y la lista. Todo el recorte ocurre en el cliente sobre un
único fetch de `/finance/transactions` (~1.600 movimientos), así que cambiar de mes es instantáneo.
El periodo y los filtros viven en la URL (`?p=6m&m=2026-07&cat=transporte&q=uber&dir=egreso&cur=USD`),
así una vista sobrevive al reload y se puede compartir.

- **Cabecera**: cuánto SALIÓ en el periodo (la cifra que uno viene a ver), con cuántos movimientos,
  qué entró y el balance. En el mes en curso, además, el **ritmo**: «día 14 de 30, a esta altura del
  mes solías llevar $778.285: vas 64% por encima», comparando contra el mismo día de los tres meses
  anteriores. Sin eso, un mes a mitad de camino siempre parece barato.
- **Tira de meses**: doce columnas con dos barras finas (salió / entró) que además ES el navegador —
  al hacer clic, el periodo salta a ese mes— y resalta los meses que entran en la cifra grande.
- **En qué se fue**: las categorías como barras de datos dentro de la fila, de mayor a menor, con su
  cuenta y su porcentaje. La fila entera es un filtro de la lista de al lado.
- **Por regularizar** (arriba, solo si hay): los cobros que no se movieron, una fila por
  obligación, con «Ya lo pagué» y «No aplica» en la fila y «Deshacer» en el aviso.
- **Se repite**: las suscripciones (`GET /finance/subscriptions`) con el compromiso mensual por
  moneda y el próximo cobro. Cada una se muestra por el nombre que el dueño reconoce (el producto)
  y, debajo, quién cobra. «Agregar» carga una a mano; el menú de la fila corrige, cancela o dice
  que no era una suscripción.
- **Movimientos**: agrupados por día como el extracto de un banco, o en lista plana al ordenar por
  monto. Filtros de sentido, categoría, texto y «incluir lo que no se movió»; al tocar una
  contraparte, la lista se queda con ella. El título de la fila es el producto cuando el recibo
  lo trae («cobra <razón social>» va debajo), y el buscador también lo encuentra por ese nombre.

**Un mes sin extracto no es un mes barato.** Los meses con el PDF del banco traen decenas de
movimientos; los que solo tienen los avisos que llegaron por correo traen un puñado, y la cifra se
lee como si fuera el gasto real. Cada movimiento dice ahora si vino de un documento subido
(`from_document`), la vista avisa qué meses cerrados no tienen extracto («falta el extracto de
agosto: de ese mes solo están los cobros que llegaron por correo»), no compara el mes en curso
—cuyo extracto el banco todavía no emitió— contra meses que sí lo tienen, y el botón **Subir
extracto** lo carga ahí mismo (`POST /documentos`: se lee, se extraen los movimientos y se
deduplican contra los que ya estaban, así un cobro que llegó por correo y aparece en el extracto
queda como uno solo).

Reglas de presentación del dinero (`lib/money.ts`, `lib/finance-period.ts`):

- los decimales los decide la **moneda**: en pesos no hay centavos (ni sumando un periodo entero),
  en dólares solo si el monto los trae; una cripto que Intl no conoce se escribe «5 USDT»;
- el **gasto va en tinta normal**, no en rojo: son el 90 % de las filas y una lista toda roja no se
  lee. Verde solo lo que entró, azul lo devuelto, tachado y apagado lo que no se movió;
- un **reembolso descuenta** del gasto y no cuenta como ingreso; lo fallido o pendiente se ve pero
  no suma; **nunca se suman monedas distintas** (no hay tipo de cambio).

Los ids de los movimientos, el texto original del que salió cada uno y la actividad del módulo viven
detrás del interruptor **Inspección** (compartido con `/asuntos`). En la actividad, los errores
son los **sin resolver** de los últimos 14 días, en palabras (`lib/llm-errors.ts`): un fallo que
el reintento arregló —la respuesta cortada por larga que al tercer intento salió bien— ya no se
lista, y el texto crudo («truncated (length)») queda en el tooltip. El historial completo está en
Métricas.

## Apéndice técnico

Para quien mantiene el código. Vive en `src/memex/modules/finance/`. Es un `InterestModule` (consume
`EMAIL`+`CHAT`, excluye `SOCIAL`); calca el patrón de calendar (cruda → dedup FASE 1 procedimental →
FASE 2 LLM → consolidación).

### Equivalencias con el diagrama

| En el diagrama | En el código |
|---|---|
| Guardar crudo | `FinanceModule.persist` → `dedup` → `_insert_transactions` (`module.py`); `mod_finance_transactions` (append-only, sin UNIQUE; `identity_fields=()`) |
| Ligar contraparte | `_resolve_identity` vía `ctx.deps['identidades']` (`optional_deps`, dependencia blanda); FK `counterparty_identity_id` |
| Dedup (¿es el mismo?) | `dedup.py`: `mark_duplicates` → `_gate` (monto+proximidad) + `_evaluate_pair` (score) → 3 bandas; `mod_finance_dedup_candidates` |
| Veto por contraparte distinta | `_same_responsible` — ids distintas → `_evaluate_pair` devuelve `None` y veta el par |
| Multimoneda | `fx.py` (`DEFAULT_RATES`, tolerancia `0.12`); un cruce de monedas nunca cumple `_both_timed` → nunca auto-confirma |
| Consolidar → transacción real | `consolidate.py`: `build_groups` (union-find) + `pick_winner`/`merge_fields`; `mod_finance_consolidated` (el vértice) + `mod_finance_transaction_links` (N:1) |
| La IA desempata dudosos | `dedup_llm.run_finance_dedup_phase2` (FASE 2), en el ciclo |
| Aristas del grafo | `weave_finance_consolidated` (`relations/deterministic.py`): «contraparte» (finance→identidad) + «mismo_evento» (por `event_id`) |
| Ciclo por lotes | `run_finance_cycle` = dedup FASE 2 (LLM) → `run_consolidation` (`scheduler/jobs.py`) |
| Vía agente (inline) | `finance.register` / `memex finance register` (`cli.py`): insert + dedup + `ensure_consolidated` + weave en la misma tx |
| Cursor | lo escribe el **orquestador** (`_insert_cursor`) en la misma tx que `persist` |

### Qué guarda (tablas)

Migración **0036** (v2, reemplazó el viejo `mod_finance_expenses` solo-gastos); **0040** agregó
`event_id`; **0090** agregó `status` y `kind` (crudas y consolidadas); **0118** agregó la
resolución del dueño al consolidado (`resolution`, `resolved_at`, `settled_by_id`) y `product` a
la suscripción. Lo que un recibo declara (`product`, `billing_period`, `renews_on`) vive en el
`metadata` de la cruda, sin columna propia.

- **`mod_finance_transactions`** — los movimientos **crudos** (append-only, **sin UNIQUE**).
  `direction` (ingreso/egreso), `status` (completada/fallida/pendiente), `kind` (pago/reembolso),
  `amount`/`currency`, `category`, `counterparty` + `counterparty_identity_id`, `occurred_at` +
  precisión (`datetime`/`date`/`inferred`), `processing_outcome`, `event_id` (solo por la vía
  agente).
- **`mod_finance_dedup_candidates`** — los pares "quizás iguales" (`a<b`, `score`, `status`
  candidate/confirmed/rejected, `decided_by` procedural/llm).
- **`mod_finance_consolidated`** — la **transacción real** (el vértice del grafo); `winner_transaction_id`,
  `deleted` (tombstone), `status`/`kind` heredados del ganador. **El front lee de aquí**
  (`GET /finance/transactions`, que por defecto devuelve solo `status=completada`; `status=all|
  fallida|pendiente` y `kind=` para el resto).
- **`mod_finance_transaction_links`** — qué crudas pertenecen a cada consolidado (N:1).

Costura: `counterparty_identity_id → mod_identidades(id) ON DELETE SET NULL`.

### Archivos clave

| Archivo | Rol |
|---|---|
| `module.py` | `FinanceModule`: contrato, `persist`→`dedup` (insert cruda + ligar identidad + dedup FASE 1), superficie de lectura, y `register` (vía agente: insert + dedup + consolida + teje inline). |
| `schema.py` · `prompt.py` | `TransactionItem` (contrato de extracción) y los prompts (extracción + dedup FASE 2). |
| `dedup.py` | FASE 1 pura: `_gate`, `_same_responsible` (veto de identidad), `_evaluate_pair` (score), `mark_duplicates` (3 bandas). |
| `fx.py` | Multimoneda: tasas, tolerancia, `convert`/`approx_equal`. |
| `consolidate.py` | Union-find → ganador → `mod_finance_consolidated` + links; `run_consolidation` (lote) y `ensure_consolidated` (inline). |
| `dedup_llm.py` | FASE 2: desambigua con LLM los pares "candidate". |
| `cli.py` | `memex-finance`: `register` (agente, sin LLM) / `dedup` / `consolidate`; `register_from_args` (reusado por el cierre de evento). |
| `relations/deterministic.py` · `relations/vertices.py` | Tejido de aristas (contraparte/mismo_evento) y proyección del vértice `finance`. |
| `scheduler/jobs.py` · `agent_event.py` | `run_finance_cycle` (lote) y el cierre de evento (ata contraparte por id). |
| `migrations/0036`, `0040` | Schema v2 (4 tablas) + `event_id`. |

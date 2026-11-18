# Filtros y relevancia: qué se procesa y qué no

Esta sección cubre todo lo que decide qué pasa con cada mensaje que llega: qué ni siquiera entra, cuánto se gasta en él y si vale la pena procesarlo (resumirlo y sacarle tareas, eventos, pagos, etc.). También cubre cómo corregir esas decisiones a mano, cómo el sistema aprende de tus correcciones y las páginas donde revisas lo que salió mal.

## Las tres perillas, en simple

Antes de los detalles, estas tres cosas se parecen pero no son lo mismo:

| Perilla | Pregunta que responde | Qué pasa si dice «no» |
|---|---|---|
| **Filtro previo** (reglas de filtro) | ¿Guardo este mensaje? | No entra: se olvida sin guardarse. Solo queda un contador en los logs. |
| **Tier** (lista negra / lote / individual) | ¿Cuánto gasto en él? | Nada se pierde: solo regula el costo (procesarlo en grupo o uno por uno). |
| **Relevancia** (el portero o «gate») | ¿Vale la pena procesarlo? | Se guarda y lo ves en /datos, pero no se resume ni se extraen datos de él. |

Regla práctica: si nunca quieres ver algo, usa un **filtro**. Si lo quieres guardar pero no gastar en él, usa una **regla de bloqueo** del portero. Si lo quieres procesar pero con más o menos cuidado, cambia su **tier**.

Todo es **hacia adelante**: reglas y ajustes afectan lo que llega o se procesa después, no lo que ya estaba. Para rehacer lo viejo está el reproceso (en el detalle de cada mensaje o con `memex-reprocess`).

---

## 1. Reglas de filtro (antes de guardar)

Qué hace: descarta mensajes **antes de guardarlos**, en cualquier fuente (correo, Telegram, redes, notas). Sirve para cortar de raíz lo que nunca te interesa.

- Está en la página **Filtros** (`/filtros`), panel «Reglas de filtro».
- Cada regla tiene:
  - **Tipo de fuente** (por ejemplo `imap`, `outlook`, `telegram`, `instagram`; vacío = todas). Por comando también se puede limitar a una cuenta concreta.
  - **Alcance** (qué debe cumplir el mensaje), escrito en un pequeño lenguaje JSON. Ejemplo: `{"from.email": {"equals": "promos@tienda-ejemplo.com"}}`.
  - **Acción**: `ignore` (se descarta), `keep` (pasa, explícito), `archive` (prevista; hoy funciona igual que `keep`).
  - **Prioridad**: se evalúan de mayor a menor y **la primera que coincide decide**. Un `keep` con prioridad alta sirve de excepción a un `ignore` más general.
- Botones por regla: **Activar/Desactivar** y **Borrar**.
- El lenguaje del alcance:
  - Las claves son campos del mensaje; los anidados van con punto (`from.email`, `sender.username`).
  - Varias claves en la misma regla = todas deben cumplirse (Y).
  - Operadores: `equals` (igual), `in` (uno de una lista), `regex` (patrón), `prefix` (empieza por).
  - Alcance vacío `{}` = coincide con todo (junto con el tipo de fuente, corta una fuente entera).
  - Límites: las listas (destinatarios, adjuntos, medios) no se pueden filtrar elemento por elemento; `regex` y `prefix` solo sirven para texto; si un campo viene vacío, esa condición no coincide.
- **Panel de referencia** «Cómo se filtra y qué se puede filtrar» (botón Abrir), con cuatro partes:
  - Dónde corta cada mecanismo, en orden (filtro previo, tier automático, tier por remitente, tier por mensaje, reparto a cada módulo, cuentas permitidas de redes, relevancia).
  - La tabla de operadores con ejemplos copiables.
  - **Atributos filtrables por tipo de fuente**, en pestañas: Correo, Telegram, **Redes** y Notas. En Redes, por ejemplo: plataforma, cuenta, texto del post, tipo de medio (reel, carrusel…), likes/comentarios/vistas, si es colaboración paga. Ojo: la cuenta de una red siempre es la de tu lista de cuentas permitidas.
  - Limitaciones.
- **Redes sociales**: además de estas reglas, de cada red solo se traen las cuentas que configuraste en la fuente (lista de cuentas permitidas); eso se ve en Carga / ingesta.
- Atajos para crear un filtro sin escribir JSON:
  - En el detalle de un mensaje (/datos), menú **Filtros → Bloquear remitente**: crea un `ignore` por ese correo.
  - En Relevancia, botón **Descartar** de un remitente.

Por comando:
- `memex-filters add --user-id 1 --source-type imap --scope '{"from.email":{"equals":"x@ejemplo.com"}}' --action ignore --priority 100`
- `memex-filters list` (con `--source-type`, `--enabled-only`)
- `memex-filters enable <id>` · `memex-filters disable <id>` · `memex-filters remove <id>`
- `memex-filters test --user-id 1 --payload '<json>'`: prueba en seco qué regla coincidiría con un mensaje de ejemplo.

---

## 2. Tier: el dial de costo

Qué hace: a cada mensaje guardado se le asigna un tier que decide **cuánto se gasta** en procesarlo. Ya no decide si se procesa (eso es la relevancia).

- **Lista negra**: correo masivo o automático. Se detecta sin IA, mirando cabeceras: pertenece a una lista de correo, trae enlace de «darse de baja», se declara masivo o es auto-generado. Con el portero **apagado**, la lista negra no se procesa; con el portero **encendido**, es solo una pista más y el portero puede rescatarlo (entonces se procesa como lote, barato).
- **Lote**: el valor por defecto. Se procesa en grupo, por ventanas, más barato.
- **Individual**: atención uno a uno. Nunca se asigna solo: solo por ajuste por remitente o a mano.
- Chat y redes no traen esas cabeceras, así que caen en Lote.

### Tier por remitente

- En **Filtros**, panel «Tier por remitente»: escribes un correo exacto, eliges Lote o Individual y un motivo opcional → **Aplicar**. Afecta los mensajes futuros de ese remitente y le gana a la detección automática.
- En la lista puedes cambiar el tier de cada remitente o **quitar** el ajuste (vuelve a la detección automática).
- «No procesar un remitente» ya no es un tier: para eso se bloquea con una regla del portero (sección 3).
- En Relevancia, si un remitente tiene tier forzado aparece una etiqueta con él.

### Tier por mensaje

- En el detalle de un mensaje (/datos), menú **Filtros**:
  - **Reasignar tier**: Individual, Lote o Lista negra, solo para ese mensaje.
  - **Re-clasificar (reglas actuales)**: recalcula el tier con las reglas de hoy.
  - **Bloquear remitente**: crea un filtro previo (ver sección 1).

Por comando:
- `memex-classify run` (con `--source <id>`, `--limit N`, `--dry-run` para ver los tiers sin guardarlos)
- `memex-reprocess --inbox <id> --stage classify` para re-clasificar mensajes concretos.
- El tier por remitente no tiene comando propio; se maneja desde la página.

---

## 3. El portero de relevancia (gate)

Qué hace: antes de resumir o extraer, un juez de IA lee cada **correo** y decide si tiene valor para tu archivo personal. Lo que no vale la pena se guarda igual (lo ves en /datos) pero no gasta más.

- **Solo actúa sobre correo** (IMAP y Outlook). Chat, redes y calendario pasan sin portero.
- **Apagado por defecto**. Se enciende en Filtros, panel «Intereses personales (correos)», con el interruptor Encendido/Apagado.
- Cuando está encendido corre como una etapa más del procesamiento (después de clasificar, antes de extraer), lote por lote.
- Procesar un mensaje a mano desde su detalle en /datos no pasa por el portero.

### Los tres veredictos

- **Relevante**: se procesa. Por defecto entran los hechos de tu vida (compras y pagos, cobros y pagos rechazados, eventos a los que vas, trámites, viajes, mensajes de personas dirigidos a ti) y las oportunidades concretas que encajan con un interés.
- **No relevante**: publicidad genérica, boletines, notificaciones rutinarias, avisos de cuenta repetitivos. Se guarda pero no se procesa.
- **Insuficiente** (en duda): el juez no pudo decidir. **Nunca adivina**: el correo va a la cola de revisión manual (ver más abajo) y no se procesa hasta que decidas.

Además, el juez anota el **tipo** de cada correo, independiente del veredicto: **oferta** (descuento, promoción, precio), **evento** (charla, convocatoria, feria con fecha) u **otro**. El Radar usa ese tipo para mostrarte ofertas y anuncios que quizás te interesen.

### Orden en que se decide

1. **Tu marca manual** gana siempre.
2. Si no hay marca, las **reglas del portero** (bloquear/permitir) deciden sin IA y gratis.
3. Si ninguna regla aplica (o hay reglas de los dos lados que chocan), decide el **juez de IA** con tus intereses.

### Ajustes del portero (Filtros → «Intereses personales»)

- **Encendido / Apagado.**
- **Modo**: *Por ventana* (una llamada al juez por grupo de correos, más barato; el valor por defecto) o *Por correo* (una llamada por correo; experimental).
- **Umbral de minería**: cuántos correos del mismo veredicto debe acumular un remitente antes de que el sistema intente escribir una regla para él (por defecto 3).
- **Auditar 1 de N**: de cada N correos que decide una regla, uno pasa igual por el juez como segunda opinión (el primero siempre); 0 = apagado.
- **Proveedor** del juez: en la página, Anthropic o Codex; por comando también DeepSeek (el más barato). Se muestra el modelo en uso.

### Intereses personales

Qué son: una lista en texto libre de cosas que te importan aunque lleguen como publicidad (por ejemplo «ofertas de equipos de fotografía» o «convocatorias de becas de posgrado»). El juez la usa para **rescatar** esa publicidad en vez de descartarla.

- Agregar un interés (campo de texto + **Agregar** o Enter).
- Cada interés tiene un interruptor para **pausarlo/activarlo** y un botón para **borrarlo**.
- Sin intereses, el portero igual deja pasar los hechos personales; los intereses solo rescatan publicidad que sí quieres.
- Diferencia con una regla «permitir»: un interés **inclina** al juez (el juez igual lee el correo); una regla «permitir» **se salta** al juez.

### Sugerencias de intereses

Qué hace: mira tus marcas manuales (lo que rescataste o descartaste a mano) y **propone** agregar intereses nuevos o quitar/afinar los que chocan con tus descartes.

- Botón **Minar intereses (LLM)**: una sola llamada a la IA; necesita el portero encendido y al menos 5 marcas manuales.
- Cada sugerencia dice **agregar** o **quitar**, el texto y el porqué. Botones **Aplicar** (agregar crea el interés; quitar lo pausa) o **Descartar**.
- Nunca se aplican solas.

Por comando:
- `memex-relevance settings show` · `memex-relevance settings set --enabled true --mode per_window --provider deepseek --mining-min 3 --audit-sample-every 10` (también `--model`, `--codex-model`)
- `memex-relevance interests list|add "<texto>"|enable <id>|disable <id>|remove <id>`
- `memex-relevance run` (juzga los correos pendientes; con `--source-id`, `--limit`, `--inbox-ids`, `--force` para re-juzgar y `--provider` para cambiar de proveedor en esa corrida). Paga IA.
- La minería de intereses no tiene comando: se corre desde la página.

---

## 4. Reglas del portero (bloquear y permitir)

Qué hacen: deciden sin IA, al instante y gratis, para clases de correo que ya se sabe cómo tratar.

- Dos tipos:
  - **Bloquear**: el correo queda como no relevante.
  - **Permitir** («marcar como de interés»): el correo entra como relevante sin pasar por el juez.
- Una regla combina **remitente** (correo exacto, dominio o identificador de lista) **y/o** un **patrón** (expresión regular en minúscula) sobre el **asunto**, el **cuerpo** o cualquiera de los dos. Ejemplo: remitente `boletin@ejemplo.com` + asunto que empieza por `resumen semanal`. El patrón sirve para separar lo útil de lo que no lo es cuando el mismo remitente manda de las dos cosas.
- Los patrones tienen un dialecto restringido (sin `\b`, `\w`, ni búsquedas hacia adelante/atrás) para que se comporten igual en todas partes.

### Crear una regla a mano

- En Filtros, panel «Reglas automáticas y revisión»: remitente (correo o dominio) y/o patrón + campo (asunto / cuerpo / asunto o cuerpo) → **Bloquear** o **Marcar como de interés**.
- En Relevancia, **Bloquear** un remitente crea una regla de bloqueo por ese correo.

### Prueba en seco (dry run)

- Toda regla, sea tuya o de la IA, se prueba contra **todo el histórico** antes de activarse. Si una regla de bloqueo atraparía aunque sea un correo que ya se consideró relevante (o una de permitir, uno no relevante), queda **rechazada** y se guarda el reporte. Si pasa, se activa sola.

### Minería de reglas (la IA escribe reglas)

- Botón **Minar reglas (LLM)**: la IA mira los correos que el juez ya marcó (y tus rescates manuales) por remitente y propone reglas de las dos clases. Cada propuesta pasa la prueba en seco; el aviso dice cuántas se propusieron, activaron, rechazaron o eran duplicadas.
- Solo mira remitentes con suficientes correos acumulados (el umbral de minería); si no ve un patrón claro, no propone nada.
- Con el portero encendido, la minería también corre **entre lote y lote** del procesamiento, así el lote siguiente ya aprovecha las reglas nuevas.

### Lista de reglas

- Cada regla muestra: si es de bloquear o permitir, sus condiciones, estado (**activa**, **apagada**, **rechazada**), cuántas veces decidió, cuántas fueron auditadas, cuántas contradicciones tuvo y el motivo.
- Interruptor para **activar/apagar**.
- Al desplegarla: el reporte de la prueba en seco (cuántos correos atrapó y de qué lado, con ejemplos) y las **auditorías** (segundas opiniones del juez, con enlace a cada correo).

### Auditoría y contradicciones

Qué resuelve: los remitentes cambian lo que mandan; una regla vieja puede empezar a tirar cosas buenas.

- **Auditoría en línea**: 1 de cada N decisiones de una regla la revisa igual el juez (según «Auditar 1 de N»). Si el juez no está de acuerdo, es una **contradicción**.
- Con **una sola** contradicción, la regla deja de decidir sola: sigue activa, pero sus correos pasan al juez. Si varias reglas atrapan el mismo correo y una está bajo sospecha, ninguna decide ese correo.
- Con 2 contradicciones (o 1 en sus primeras auditorías) la regla sale marcada **«para revisar»**, arriba de la lista y abierta. Dos botones:
  - **Confirmar regla**: la regla sigue igual y el contador vuelve a cero.
  - **Apagar y re-juzgar**: apaga la regla y vuelve a pasar por el portero los correos que había decidido.
- Botón **Auditar reglas (juez)**: auditoría retroactiva; el juez opina sobre hasta 3 correos ya decididos por cada regla activa. El aviso muestra contradicciones, coincidencias y costo.

Por comando:
- `memex-relevance rules list` (con `--status active|disabled|rejected|all`, `--effect block|allow|all`, `--review` para ver solo las que piden revisión)
- `memex-relevance rules add --effect block --sender-kind sender_domain --sender-value ejemplo.com --pattern "^resumen semanal" --match-field subject`
- `memex-relevance rules enable <id>` · `memex-relevance rules disable <id>`
- `memex-relevance mine` (con `--effect block|allow|all`, `--min-count N`, `--limit`, `--provider`). Paga IA.
- `memex-relevance rules audit` (con `--per-rule K`, `--rule <id>`) · `memex-relevance rules audits <id>`
- `memex-relevance rules confirm <id>` · `memex-relevance rules rejudge <id>` (con `--keep-active` para re-juzgar sin apagarla)

---

## 5. Cola de correos en duda

Qué es: los correos con veredicto **insuficiente**. No se procesan hasta que decidas.

- Está al final del panel «Reglas automáticas y revisión» en Filtros.
- Cada uno muestra número (enlace al mensaje), remitente, asunto, por qué el juez dudó y un fragmento.
- Botones **Relevante** o **No relevante**. Tu decisión queda como marca manual y como veredicto.

Por comando:
- `memex-relevance review list` (con `--limit`)
- `memex-relevance review resolve <id> --relevant` o `--not-relevant` (con `--reason` opcional)

---

## 6. Marca manual de relevancia (por mensaje)

Qué hace: corriges la relevancia de **un solo mensaje**. Gana sobre todo lo demás.

- En el detalle de un mensaje (/datos), botón **Relevancia** → **Es relevante**, **No es relevante** o **Quitar marca**. El botón muestra la marca actual.
- No bloquea al remitente ni crea filtros: marcar un correo no condena a los demás del mismo remitente.
- Tus marcas alimentan la métrica por remitente (Relevancia), la minería de reglas «permitir» (tus rescates) y las sugerencias de intereses.

---

## 7. Página Relevancia (`/relevancia`)

Qué hace: te muestra, remitente por remitente, **qué tan útil es lo que te manda**, sin IA, con el ruido primero. Sirve para decidir a quién bloquear o descartar.

- Filtro por tipo: **Todos**, **Correo**, **Chat**, **Redes**.
- Tabla por remitente (columnas ordenables con clic):
  - **Mensajes**, **% relevancia** (con color: rojo bajo, ámbar medio, verde alto), **Relevantes** (produjeron algún dato: pago, tarea, evento…), **Solo lectura** (solo se resumieron), **Inertes** (ni dato ni resumen), **Marcados** (tus marcas manuales), **Volumen** (cuánto manda comparado con el promedio), **Costo LLM**, **$/msg**, **Último** mensaje y **Tiers** (mezcla de tiers de sus mensajes).
  - Tu marca manual cuenta por encima de lo medido.
- Acciones por remitente de correo:
  - **Bloquear**: crea una regla de bloqueo del portero (necesita el portero encendido; se rechaza si su histórico tiene correos relevantes; reversible en Filtros).
  - **Descartar**: crea un filtro previo; sus próximos mensajes ni se guardan (reversible en Filtros).
  - Ambas piden confirmación. Para chat y redes no hay acción aquí (se saca el canal de la lista permitida).

### Candidatos a revisar

- Recuadro arriba de la tabla: remitentes que un **procedimiento automático** marcó como posible ruido. Hoy el principal es «procesado sin hecho»: remitentes de correo con volumen que casi nunca produjeron un dato. «Sin dato» no es «sin valor», por eso no se cortan solos.
- Si hay más de un procedimiento, se filtra por cada uno.
- Cada candidato muestra mensajes, % de relevancia, inertes y enlaces a mensajes de muestra.
- Botones:
  - **Re-evaluar**: pasa la muestra por el mismo juez del portero (con tus intereses) y dice cuántos salieron relevantes, no relevantes o en duda.
  - **Bloquear**: regla de bloqueo del portero y lo marca como confirmado.
  - **No es ruido**: lo saca de la cola.

Por comando:
- `memex-relevance detect`: corre los procedimientos (sin IA).
- `memex-relevance candidates` (con `--status open|confirmed|dismissed|all`)
- Re-evaluar, bloquear y sacar de la cola se hacen desde la página.

---

## 8. Estado de cada mensaje en Datos (`/datos`)

Qué hace: en la lista de mensajes, un **LED** de color junto a cada uno y una etiqueta de tier te dicen en qué quedó.

- El estado combina el avance real del procesamiento con la **relevancia efectiva** (tu marca manual si existe; si no, el veredicto del portero):
  - **Error al procesar** (rojo).
  - **Sin clasificar**.
  - **Procesado** (o «Procesado · rescatado de lista negra» si era masivo y el portero lo rescató).
  - **Relevante · sin procesar** / **Rescatado · sin procesar**: pasó el portero y espera su turno.
  - **Descartado (no relevante)** / **Ignorado (lista negra)**.
  - **Relevancia sin decidir · sin procesar**: está en la cola de duda.
  - **Clasificado · sin procesar** / **Lista negra · sin veredicto**: todavía no pasó por el portero.
- En el detalle del mensaje:
  - Etiqueta del tier.
  - Línea **«Gate de relevancia»**: el veredicto (Relevante / No relevante / Relevancia en duda), cómo se decidió (regla, juez de IA o manual), el motivo y, si fue una regla, sus condiciones con enlace a Filtros.
  - Sello de versión del código que hizo cada etapa (incluidos tier y portero).
  - Botones **Relevancia** (sección 6), **Reportar** (sección 9) y menú **Filtros** (secciones 1 y 2).

---

## 9. Página Calidad y precisión (`/calidad`)

Qué hace: junta los problemas que **reportaste** sobre el procesamiento (no sobre la relevancia). Es la lista de trabajo para calibrar filtros, prompts y parámetros.

- Se reporta desde el detalle de un mensaje, botón **Reportar**, eligiendo una o más categorías y una nota:
  - No registró todos los datos importantes.
  - No destacó / notificó algo importante.
  - Resumen incorrecto o incompleto.
  - Extracción incorrecta.
  - OCR / adjunto mal leído.
  - Otro.
- Reportar solo **captura**: no corrige nada automáticamente.
- En la página: selector de estado (**Abierto**, **Revisado**, **Descartado**, **Todos**); tabla con estado, asunto (enlace al mensaje), remitente y tier, categorías, nota y fecha.
- Botones por caso: **Revisado**, **Descartar**, **Reabrir**.

---

## 10. Página Revisión (`/revision`)

Qué hace: una sola bandeja de cosas que necesitan tu mano. El menú lateral muestra cuántas hay.

- Pestañas: **Todos**, **Dead-letter**, **Conflictos**.
- **Dead-letter**: mensajes cuyo procesamiento falló 3 veces en una etapa (por ejemplo extracción o relevancia). Muestra etapa, intentos, último error y el texto original. Botón **Reencolar**: vuelve a intentarse en la próxima corrida. (Quedarse sin saldo no llega aquí: detiene la corrida.)
- **Conflictos**: dos eventos importantes del calendario que se solapan, lado a lado. Aquí solo se ven; se resuelven desde Calendario.
- La cola de correos **en duda** del portero no está aquí: vive en Filtros (sección 5).

Por comando:
- `memex-extract review` · `memex-extract requeue --inbox <id>` (dead-letter de extracción).

---

## 11. Automático en segundo plano

Tareas programadas relacionadas (no vienen encendidas por defecto; se activan en el programador):

- **relevance_gate** (cada hora): juzga los correos pendientes.
- **relevance_rules** (diaria): minería de reglas de bloquear y permitir.
- **relevance** (diaria): detecta candidatos para la página Relevancia.

El portero y su minería también corren dentro del procesamiento normal (Procesamiento, `memex-process`, `memex-reprocess`) cuando el portero está encendido.

---

## Por el asistente de Telegram

Hoy el asistente de Telegram no tiene comandos para filtros, tiers, relevancia, calidad ni revisión: todo esto se maneja desde las páginas o con los comandos de arriba.

## Otros detalles

- Los textos de instrucciones del juez, de la minería de reglas y de la minería de intereses se pueden ajustar en la página **Prompts**.
- Nada de esto borra mensajes: lo no relevante queda íntegro en /datos y se puede rescatar con una marca.
- El gasto del portero, la minería y la auditoría queda registrado aparte en Métricas y costo.

# Personas, organizaciones y el grafo

Esta sección cubre el **directorio** de memex (personas, organizaciones, productos y lo que
todavía no tiene tipo), cómo se arma solo a partir de tus mensajes y contactos, la **jerarquía**
de «quién pertenece a quién», los **canales de chat** y el **grafo de relaciones**, que es sobre
todo una herramienta para revisar y depurar lo que el sistema conectó.

---

## Qué es una identidad

Una **identidad** (o «ficha») es una persona, una organización o un producto (app, marca,
herramienta o IA) que aparece en tu vida digital.

- **Cuatro tipos:** persona, organización, producto y **desconocido** (existe, pero todavía no se
  sabe qué es; queda pendiente de clasificar).
- **Cada ficha guarda:** nombre, alias (otros nombres con que aparece), notas, y para personas
  nombre de pila, apellido y cumpleaños.
- **Identificadores:** correos, teléfonos, usuarios de redes (handles), dominios web e ids de
  plataforma, cada uno con su plataforma (por ejemplo, un handle «de Instagram»). Un correo o
  dominio pertenece a **una sola** ficha: es una seña de alguien, no alguien en sí.
- **Sedes:** las organizaciones pueden tener direcciones (etiqueta, dirección y país).
- **Menciones (avistamientos):** cada vez que la ficha aparece en un mensaje queda un rastro
  ligado a ese mensaje, con cómo se reconoció (por remitente, nombre exacto, parecido, etc.).
- **Interés vs. detectada:** lo que el sistema encuentra entra como «Detectada»; vos la
  **promovés** a «de interés» con un clic cuando te importa.

---

## Cómo se arma el directorio solo

El directorio se llena por tres vías y el sistema decide, para cada nombre que ve, si **ya lo
conoce o es nuevo**, sin duplicar.

- **Desde tus mensajes (automático):** al procesar correos, chats y redes, la extracción saca las
  personas, organizaciones y productos mencionados.
- **Tarjeta manual:** registrás un contacto a mano (o se lo pasás al asistente). Es la única vía
  por la que entra un teléfono.
- **Tus contactos de Google:** se sincronizan directo, sin pasar por la IA (ver más abajo).

Cómo decide «¿conocido o nuevo?», de lo más seguro a lo más dudoso:

- **Señal fuerte primero:** mismo correo, mismo usuario o mismo nombre exacto (o alias) → es esa
  ficha. Los buzones automáticos tipo «noreply» y los dominios que envían por cuenta de otros
  (pasarelas de pago, plataformas de envío masivo) no cuentan como seña.
- **Parecido por nombre:** muy parecido → es la misma (y el nombre queda como alias); parecido a
  medias → queda como **candidato de fusión** para revisar; nada que ver → nueva.
- **Vínculo antes que nombre:** la extracción dice cómo se relaciona cada uno contigo (remitente,
  contraparte, organizador, firmante, miembro o simple mención). Lo que **solo se nombra** (la
  empresa que cita un boletín, un patrocinador, una marca comparada) **no crea ficha**: se ata si
  ya existe; si no, queda como avistamiento sin identidad.
- **Sub-unidades:** si un correo viene del dominio de una institución pero el nombre es de una
  parte de ella (por ejemplo «Facultad de Artes» dentro de «una universidad»), se crea como
  **hija** de la institución en vez de fundirse con ella.

---

## El remitente como identidad

Además de lo que dice el cuerpo, **quién envió** cada mensaje queda registrado como su propio
avistamiento, sin IA y con confianza máxima. La regla cambia según el medio:

- **Correo corporativo:** se atribuye a la **organización** dueña del dominio (y si el buzón es de
  una persona, además se cuelga como contacto de esa organización).
- **Correo personal** (Gmail, Outlook…): a la **persona** dueña de la dirección.
- **Chat:** a la **persona** que escribió (una sola ficha aunque su nombre visible diga «Ana Pérez
  | Una empresa»: el nombre queda como alias y la empresa como pista).
- **Red social:** la cuenta queda como ficha (desconocido si es nueva).
- Lo que el código no puede decidir solo (un correo corporativo de un dominio sin dueña, un correo
  personal nuevo) lo resuelve el **resolvedor contextual**.

---

## Chats: quién gana ficha

La naturaleza de cada chat (se configura en la lista de chats permitidos de la fuente) cambia qué
entra al directorio:

- **Chat íntimo:** todo cuenta; todos los nombrados pueden ganar ficha.
- **Programa o anuncios:** solo ganan ficha los **remitentes** (recurrentes o vos). Lo nombrado en
  el texto nunca crea ficha nueva.
- **Re-aplicar la regla a lo ya cargado:** convierte en avistamiento las fichas que solo existían
  por menciones en chats no íntimos (sin remitente, identificadores ni dependientes).
- **Tejer remitentes de un chat ya cargado:** crea la persona, su id de plataforma, el canal y el
  vínculo «participa en».

Por comando:
- `memex-identidades prune-chat-mentions [--dry-run]`
- `memex-identidades weave-chat-senders --source <id>`

---

## Canales de chat

Cada grupo de chat es una **entidad propia** (un «canal») en el grafo, no una persona ni una
organización.

- Se deriva solo del mensaje (id, título y tipo del chat) y toma el **título más reciente** si el
  grupo se renombra.
- Cada remitente queda unido a su canal con la relación **«participa en»**.
- Los canales participan en los cúmulos: un grupo activo suele ser el centro de un contexto.
- Hoy cubre los chats ingeridos de Telegram; la estructura admite otras plataformas.

---

## Resolvedor contextual

Una IA que mira **cada correo completo** (remitente, asunto, cuerpo, las fichas que aparecen y
fichas candidatas del directorio) y decide en una sola llamada:

- **Fusiones:** qué fichas son la misma entidad.
- **Pertenencias:** quién es parte o miembro de qué organización. Persona → organización queda
  como **afiliación**; organización o producto → organización queda como **jerarquía**. Solo
  acepta «es parte de», «fabricado por» y «es miembro de» (descarta «usa», «patrocina», etc.).
- **Remitente:** si el correo es el buzón de una organización o de una persona concreta.
- **Atribución de dominios:** para un dominio corporativo sin dueña, elige entre las
  organizaciones que aparecen con él (y sus padres) cuál es la dueña, prefiriendo la institución
  de más alto nivel. No inventa organizaciones.
- Tiene perillas (encendido, umbrales de confianza, tope de llamadas por ventana); arranca
  **apagado** hasta que se valida. Lo que no pasa el umbral queda en el **libro de evidencia**
  (ver Jerarquía) en vez de aplicarse.

Por comando:
- `memex-identidades attribute-domain <dominio> [--dry-run]` — atribuir a mano un dominio huérfano.

---

## Clasificar el tipo (desconocidos)

Las fichas que nacen sin tipo (típicamente un remitente nuevo) quedan como **desconocido**.

- **Clasificador con IA:** pregunta una por una si es persona, organización o producto, con
  **sesgo a no adivinar**: si no está segura, sigue como desconocido. Solo promueve por encima de
  un umbral de confianza.
- **Cambio manual:** podés reclasificar cualquier ficha (incluido volver a «desconocido» para
  marcarla pendiente). Al cambiar el tipo, el grafo se re-teje solo. La página no tiene selector
  de tipo: se hace por comando o por el asistente.

Por comando:
- `memex-identidades classify [--limit N]`
- `memex identidad set-kind --id <id> --kind persona|organizacion|producto|desconocido`

---

## Duplicados: candidatos de fusión y unificar

Evitar tener la misma cosa dos veces.

- **Candidatos de fusión:** pares que se parecen «a medias». Aparecen arriba en /directorio como
  «Posibles duplicados», con dos botones: **son la misma → fusionar** o **son distintas →
  descartar** (descartar es recuperable).
- **Desempate con IA:** una pasada de IA puede resolver la cola de candidatos, con sesgo a
  mantenerlas separadas si duda (parte del mantenimiento por lotes, apagado por defecto).
- **Unificar a mano:** fundir dos fichas aunque sean de distinto tipo; la que se absorbe pasa sus
  alias, identificadores, menciones y relaciones a la que sobrevive, y queda auditado el porqué.
- **Deshacer una fusión:** separar un nombre de una ficha para que vuelva a ser identidad propia.
- **Segunda verificación:** reglas baratas marcan fichas raras (persona de una sola palabra,
  nombre que es prefijo de otra ficha, organización de ≤3 letras sin identificadores) y solo esas
  van a un juez de IA que decide: atar a otra ficha, dejarla, o borrarla (sus menciones vuelven a
  «sin identidad»).
- **Re-resolver menciones sueltas:** vuelve a intentar atar, sin IA, las menciones que quedaron
  sin identidad, contra el directorio actual (sirve cuando la ficha correcta apareció después).

Por comando:
- `memex identidad candidates` · `memex identidad resolve --candidate <id> --same|--distinct`
- `memex identidad unify --into <id> --from <id> --why "..."`
- `memex-identidades split --from <id> --name "Ana Pérez"`
- `memex-identidades merge` (desempate IA) · `memex-identidades verify [--dry-run]` ·
  `memex-identidades reresolve`

---

## Afiliaciones y roles

Qué persona es **miembro** de qué organización, con su **rol** (por ejemplo «Ana Pérez —
coordinadora — en una empresa de software»).

- Muchos a muchos: una persona puede estar en varias organizaciones y al revés.
- Se llena sola desde los correos (resolvedor), desde la tarjeta manual (`--org` y `--role`) o a
  mano (por comando, por el asistente o por la API `POST /identidades/{id}/orgs`).
- En la ficha se ven como «Organizaciones» (en una persona) o «Personas» (en una organización);
  la página solo las muestra, no tiene botón para afiliar.
- Si varios correos dicen roles distintos, gana el más sustentado; los demás quedan en el libro.
- Una persona **nunca** va en la jerarquía: su vínculo con una organización siempre es afiliación.

Por comando:
- `memex identidad affiliate --person <id> --org <id> [--role "..."]`
- `memex identidad list --org <id o nombre>` — personas de una organización y de sus partes.

---

## Página Directorio (/directorio)

La página principal del directorio. De arriba a abajo:

- **Posibles duplicados:** la cola de candidatos con «fusionar» / «descartar».
- **Jerarquía de pertenencia:** un árbol compacto de organizaciones y productos; clic en uno abre
  su ficha.
- **Lista del directorio:** búsqueda por nombre o alias, filtro por tipo (personas,
  organizaciones, productos) y por estado (interés, detectadas o ambas); estrella para marcar de
  interés; contador de menciones; alta rápida de una identidad nueva por nombre y tipo; botón
  **Organizar** que pide a la IA ordenar la jerarquía (sub-unidad → institución).
- **Detalle de la ficha:**
  - tipo, estado y botón **Promover** a interés; número de menciones;
  - **Pertenece a** (organizaciones y productos): el padre actual, quitarlo o buscar otro;
  - **Partes:** las sub-unidades que cuelgan de ella;
  - **Alias** y **Notas** editables;
  - **Identificadores:** agregar (plataforma, tipo, valor) o quitar;
  - **Sedes** (organizaciones): agregar o quitar direcciones;
  - **Organizaciones / Personas** afiliadas con su rol;
  - **Menciones recientes** con cómo se resolvió cada una y la evidencia;
  - **Eliminar** la ficha (con confirmación).
- **Sincronización de contactos:** las cuentas vinculadas, el botón **Sincronizar** y las corridas
  recientes.
- **Solo por la API** (sin control en la página): renombrar una ficha y editar nombre de pila,
  apellido y cumpleaños (`PATCH /identidades/{id}`, que también acepta el tipo), y listar todas las
  menciones, resueltas o sin identidad (`GET /identidades/mentions?resolved=false`).

---

## Anotar una ficha

Agregar contexto a una ficha para que el sistema la reconozca mejor.

- **Alias:** otros nombres con que aparece (siglas, apodos, nombre comercial).
- **Nota/descripción:** texto libre que ven la IA de desempate y el resolvedor al decidir.
- **Identificadores:** agregar un correo, teléfono, handle o dominio con su plataforma.

Por comando:
- `memex identidad annotate --id <id> --alias "..." --note "..."`
- `memex identidad add-id --id <id> --kind email|phone|handle|domain --value ... [--platform ...]`

---

## Registrar un contacto (tarjeta)

Dar de alta a alguien a mano, con sus datos.

- Pasa por el mismo motor: si ya existe, lo reconoce y le suma lo nuevo; si no, lo crea. Repetirlo
  no duplica.
- Acepta nombre, tipo, correo, teléfono, handle, y para personas su empresa y rol (teje la
  afiliación).
- **Por el asistente de Telegram:** le mandás la tarjeta o le decís «guardá a Ana Pérez,
  coordinadora en una empresa de software, su correo es…»; el asistente propone el comando y te
  lo muestra como «Guardar contacto: Ana Pérez (persona) · …» para que confirmes.

Por comando:
- `memex identidad add --name "Ana Pérez" --kind persona --email ... --phone ... --org "..." --role "..."`

---

## Tu propia ficha («soy yo»)

Una ficha del directorio, y solo una, lleva la marca de que es la tuya. Sirve para que el asistente
y cualquier otro agente sepan quién eres y te den tus datos cuando los pidas: «dame mi número»,
«¿cuál es mi correo?», «¿cuál es mi cédula?». No tiene pantalla propia: se consulta preguntando.

Qué lleva la ficha:

- **Teléfonos, correos y usuarios** (los identificadores de siempre) y **direcciones** (sedes).
- **Datos con nombre**: una etiqueta y un valor, con el nombre que quieras («Cédula», «Tipo de
  sangre», «Placa del carro»). Una etiqueta no se repite en la misma ficha: guardar otra vez la
  misma cambia su valor. Los datos con nombre sirven para cualquier ficha, no solo la tuya.

Cómo se usa:

- **Por el asistente:** preguntas por un dato tuyo y te lo contesta leyendo la ficha, sin pedir
  confirmación. Para guardar algo («anota que mi cédula es…») propone el comando y lo confirmas.
- **Por comando:** `memex identidad yo [--json]` muestra la ficha; `memex identidad set-dato --yo
  --label "Cédula" --value "…"` guarda un dato (`--remove` lo quita; `--id N` en vez de `--yo`
  para otra ficha); un teléfono o un correo se agregan con `memex identidad add-id --id N --kind
  phone|email --value …`; `memex identidad set-yo --id N` marca cuál ficha es la tuya.
- **Otros agentes, por la API:** `GET /identidades/yo` devuelve la ficha (404 si no hay ninguna
  marcada) y `GET /owner-profile` la trae en `ficha`. `PUT /identidades/yo {"identity_id": N}` la
  marca; `POST /identidades/{id}/datos {"label", "value"}` y `DELETE /identidades/{id}/datos?label=`
  guardan y quitan un dato.

Qué conviene saber:

- Fundir dos fichas no pierde nada: la que queda hereda la marca y los datos de la otra (si las
  dos tenían la misma etiqueta, vale la de la que queda).
- Estos datos **no** viajan en cada lectura de un mensaje. El perfil que reciben los modelos al
  extraer sigue siendo solo cómo te llaman; la ficha se lee únicamente cuando alguien la pide. Al
  pedirle un dato al asistente, ese dato sí pasa por el proveedor del modelo.
- No es un lugar para contraseñas, claves ni números de tarjeta: no están cifrados como las
  credenciales.

---

## Consultar el directorio

- **Listar** con filtros: por tipo, solo las que no cuelgan de nadie, personas de una organización,
  solo las de interés, solo las sin descripción.
- **Buscar** por nombre, alias o identificador (por ejemplo, un correo).
- **Ver una ficha completa:** identificadores, jerarquía, afiliaciones.
- **Ver sus relaciones** en el grafo, filtrando por estado (confirmadas, ambiguas, rechazadas).
- Todo sale también en JSON (`--json`) para otras herramientas.

Por comando:
- `memex identidad list [--kind ...] [--no-parent] [--org ...] [--interest] [--no-desc]`
- `memex identidad search --q "..."` · `memex identidad show --id <id>`
- `memex identidad relations --id <id> [--verdict confirmed|ambiguous|rejected]`
- Por Telegram: preguntale «¿quién es…?» o «¿qué sabés de…?» y el asistente usa estas consultas.

---

## Organizaciones de interés

Una lista corta de organizaciones y productos que te importan (con alias y dominios de correo),
para marcarlas de interés y reconocerlas mejor.

Por comando:
- `memex-identidades interest add --name "..." --alias ... --domain ...`
- `memex-identidades interest list` · `memex-identidades interest remove --id <id>`

---

## Sincronización de contactos de Google y cuentas de proveedor

Trae tu agenda de Google al directorio, **directo y sin IA**.

- **Cuenta de proveedor:** se registra una vez, apuntando a la cuenta de Google ya conectada en la
  bóveda de credenciales (el token no se copia).
- **Sincronizar:** la primera vez trae todo; después solo los cambios (delta). Se puede forzar una
  resincronización completa.
- **Automático:** el ciclo del directorio sincroniza cada hora las cuentas habilitadas, si el
  planificador está encendido.
- En /directorio se ven las cuentas, el último sync, el botón **Sincronizar** y las corridas
  recientes.

Por comando:
- `memex-identidades add-account --provider google --label "..." --account-id <id de la bóveda>`
- `memex-identidades accounts` · `memex-identidades sync --account <id> [--full]`

---

## Jerarquía (/jerarquia)

Qué organización o producto **es parte de** cuál (carrera → facultad → universidad; producto →
empresa que lo fabrica), con la **evidencia** detrás de cada vínculo. Solo organizaciones y
productos; cada uno tiene como mucho un padre.

Cómo funciona:

- **Libro de evidencia:** cada vez que un correo, la IA, el curador, vos, el asistente o la
  sincronización dicen «A pertenece a B» (o «Ana es miembro de B con tal rol»), queda un
  **reclamo** con su correo de origen, su confianza y su vía. Nada se pisa.
- **Padre efectivo derivado:** gana el padre con más soporte (varios correos distintos, o uno solo
  con confianza muy alta). Un correo desviado no tumba lo que varios dijeron. Lo que **confirmás**
  queda fijo (pineado) y la derivación no lo toca. Nunca se permiten ciclos.
- **Nombres sin inventar:** si un correo nombra un padre que no existe, el reclamo queda por nombre
  («sin resolver») para que vos o el curador decidan; no se crea una organización por eso.

La página:

- **Filtros:** todas, en disputa (otro padre con soporte), débiles (un solo correo), sin resolver,
  raíces sospechosas (buzones tipo «noreply», creadas sin menciones) y confirmadas.
- **Vista árbol o lista plana**, con búsqueda de organización.
- **Al elegir una entrada:** sus padres candidatos con soporte, el libro de reclamos (cada uno
  enlazado a su correo en /datos), posibles duplicados, personas afiliadas y sub-unidades.
- **Acciones:** confirmar el padre (pinear), elegir otro padre, quitar el padre, rechazar o
  reactivar un reclamo, fusionar un duplicado, derivar esa entrada.
- **Arriba:** «Derivar padres desde el libro» (recalcula todo) y **Curar**, con un selector de
  alcance (árbol completo, todo lo dudoso, disputas, débiles, nombres sin resolver, fusiones grises
  o raíces sospechosas) y dos casillas: **solo proponer** (dry-run, no aplica nada) y **contrastar
  en la web** (solo organizaciones). Al terminar muestra cuántos ítems vio y qué hizo con cada uno
  (mantuvo, colgó, creó, dejó como raíz, fundió, borró, saltó).
- El sembrado del libro (`seed-claims`) no tiene botón: por comando o por la API
  (`POST /identidades/seed-claims`).

**Curador:** un agente (codex) toma lo dudoso (disputas, débiles, nombres sin resolver, fusiones
en zona gris, raíces sospechosas, o el árbol completo), arma un expediente por ítem y decide:
confirmar, cambiar de padre, dejar como raíz, fusionar, borrar basura o saltar. Puede **contrastar
en la web solo organizaciones y productos; las personas nunca**. Tiene modo «solo proponer» (no
aplica nada). Lo que decide queda pineado. Hay un trabajo diario de mantenimiento con el curador
(apagado por defecto).

Por comando:
- `memex identidad tree [--id <raíz>]` — el árbol.
- `memex identidad set-parent --id <hija> --parent <id>` / `--clear`
- `memex identidad confirm-parent --id <id>`
- `memex-identidades hierarchy [--filter disputed|weak|unresolved|roots|pinned]` — jerarquía evaluada contra el libro.
- `memex-identidades claims --id <id> [--all]` · `memex-identidades reject-claim --claim <id> [--restore]`
- `memex-identidades derive [--id <id>]` · `memex-identidades seed-claims`
- `memex-identidades curate --scope tree|all|disputed|weak|unresolved|candidates|roots [--no-web] [--dry-run]`
- `memex-identidades maintain` — la pasada automática de salud (igual que el trabajo diario).
- `memex-identidades organize [--cleanup]` — ordenar la jerarquía con IA (y limpiar nombres de
  sub-unidades, dejando el original como alias).
- Por Telegram: el asistente puede ver el árbol, colgar y confirmar padres.

---

## Salud e higiene del directorio

Revisiones para mantener el directorio limpio. Ninguna borra por sí sola sin una regla clara.

- **Diagnóstico (solo lectura):** fichas huérfanas, un mismo correo/dominio en dos fichas,
  homónimos de distinto tipo, nombres contenidos en otros («Ana» dentro de «Ana Pérez»), ciclos de
  jerarquía y la lista de desconocidos pendientes.
- **Higiene:** alias que en realidad son el nombre de otra ficha viva, dominios que no se pueden
  atribuir, fichas sostenidas solo por menciones de «solo nombrada» y fichas huérfanas sin
  menciones ni identificadores; también separa los «Nombre | Organización» de chats viejos.

Por comando:
- `memex-identidades health` · `memex-identidades hygiene`

---

## Grafo de relaciones (/grafo)

Un mapa de **qué está conectado con qué** en todo memex. Es sobre todo una **herramienta de
depuración**: sirve para ver por qué el sistema cree que dos cosas se relacionan y de qué mensaje
salió eso. El uso diario pasa por las otras vistas (asuntos, tareas, finanzas).

Vértices y aristas:

- **Vértices:** cualquier entidad, no solo identidades: personas, organizaciones, productos,
  canales, cobros/pagos, eventos, hackatones, registros y hábitos de bienestar, asuntos, tareas y
  cúmulos. Cada tipo tiene su color.
- **Aristas any-to-any:** cualquier vértice puede unirse con cualquier otro. Cada arista tiene un
  **tipo** (afiliado, pertenece a, contraparte, organiza, asiste, participa en, cumple, involucra,
  parte de, miembro de, co-ocurrencia…), quién la produjo, su confianza y los mensajes de origen.
- **Dos ejes de estado:**
  - **Procedencia:** *leída de la fuente* (un hecho: «este pago fue a esta empresa») o *deducida
    por la IA*.
  - **Veredicto:** **confirmada**, **ambigua** (una **pista**: aparecieron juntas en un mensaje,
    sin juzgar) o **rechazada** (coincidencia casual).
  - Colores: verde fuerte = hecho leído; verde claro = deducido y confirmado; gris punteado =
    pista; rojo punteado = rechazada.
- **Las aristas reales se tejen solas:** cada módulo, al guardar su dato, crea las conexiones
  seguras (afiliación, pertenencia, contraparte de un pago, organizador/asistentes de un evento,
  remitente en su canal, tarea dentro de su asunto…).

Confirmar pistas:

- **Confirmación por mensaje:** abre cada mensaje que tiene pistas y la IA juzga cuáles son
  relación real, con una justificación. Lo evidente se confirma sin IA («recibo»).
- **Compuerta anti-alucinación:** una relación con una identidad solo se acepta si su nombre (o un
  alias o identificador) **aparece de verdad** en el mensaje.
- Tiene presupuesto de llamadas, simulación sin escribir nada y modo sin IA.

Cómo se usa la página:

- **Navegar:** rueda = zoom, arrastrar = mover. Clic en un vértice → su tipo, sus relaciones (con
  justificación y mensajes de origen) y los mensajes de donde salió. Clic en una arista → su tipo,
  «por qué existe», quién la produjo, confianza y mensajes de origen, enlazados a /datos.
- **Leyenda-filtro:** clic en un tipo lo oculta o muestra; contador de vértices y aristas.
- **Interruptores:** «Ver completo» (despliega todos los cúmulos), «Solo conectados» (oculta
  sueltos), «Ocultar chats ambiguos» y filtro por veredicto (todas, confirmadas, ambiguas).
- **Desde un mensaje:** en el detalle de un mensaje en /datos, «ver en el grafo» abre el grafo
  filtrado a lo que produjo ese mensaje (con «quitar filtro»).
- **Layout:** cada grupo conectado se acomoda por separado (fuerzas) y los grupos se ordenan como
  un mosaico para que todo entre al encuadrar.
- **Botones:** Reconciliar, Confirmar (IA, con costo y aviso previo), Detectar cúmulos y Validar
  (IA, con costo y aviso previo).

Por comando:
- `memex-graph confirm [--budget N] [--dry-run] [--no-llm]`
- `memex identidad relate --from <id> --to <id> --type ... --why "..."` — crear una relación
  confirmada entre dos identidades.
- `memex identidad confirm-relation --edge <id>` — promover una pista a confirmada.
- `memex identidad unrelate --edge <id>` — descartar una arista (queda rechazada).
- Por Telegram: el asistente puede relacionar, confirmar o descartar relaciones de una identidad.

---

## Cúmulos y su historia (/grafo/cumulo/:id)

Un **cúmulo** es un grupo de cosas que forman **un mismo contexto** (por ejemplo, todo lo de un
curso: el canal, los profesores, la institución, los pagos y los eventos).

- **Detectar:** un algoritmo sin IA encuentra grupos densos en el grafo y los compara con los que
  ya existían (nuevos, mantenidos, disueltos).
- **Validar:** la IA revisa cada grupo candidato, lo parte en contextos reales, les pone **nombre y
  descripción**, poda lo que no pertenece y puede promover pistas a confirmadas.
- **Estados:** candidato, confirmado, desactualizado, rechazado, disuelto.
- **En el grafo:** cada cúmulo es un vértice violeta; sus miembros van plegados dentro. Desde su
  panel podés **expandir/plegar miembros** o **abrir la cronología**.
- **Cronología (historia):** página propia con el nombre, la descripción, cantidad de miembros,
  sucesos y confianza; los miembros **con fecha** (pagos, eventos, registros, hackatones) aparecen
  como sucesos en una línea de tiempo en tu hora local (con «≈» si la hora es aproximada), cada uno
  enlazado a su mensaje; los miembros sin fecha (personas, organizaciones, hábitos) forman el
  **elenco**.

Por comando:
- `memex-graph cluster` · `memex-graph validate [--limit N]` · `memex-graph list [--status ...]`
  (la lista de cúmulos también por la API `GET /graph/clusters`; en la página solo se ven dentro
  del grafo)
- `memex-graph cycle` — confirmar → detectar → validar → reconciliar, de corrido.

---

## Mantenimiento del grafo: reconciliar y podar

Los tejedores solo **agregan**; el mantenimiento limpia lo que quedó viejo. No usa IA.

- **Podar huérfanas:** borra aristas cuyo extremo ya no existe (ficha absorbida en una fusión,
  dato borrado, cúmulo disuelto).
- **Reconciliar reales:** borra aristas cuyo dato cambió aunque ambos extremos sigan vivos (una
  contraparte re-resuelta, una afiliación o un padre quitado, un invitado que declinó).
- **Re-tejer:** reparación que vuelve a crear las aristas reales que falten y reconcilia; se puede
  repetir sin riesgo.
- **Automático:** hay trabajos diarios del grafo (ciclo de cúmulos y confirmación por mensaje),
  apagados por defecto.

Por comando:
- `memex-graph reconcile` · `memex-graph weave` · botón **Reconciliar** en /grafo.

---

## GraphWriter: un solo punto de escritura

Detrás de escena, **toda** modificación del grafo (crear, confirmar, rechazar o borrar aristas;
fusionar o borrar vértices; el ciclo de cúmulos) pasa por un único componente, el **GraphWriter**.

- Marca qué cambió y avisa a los vecinos afectados, para que el mantenimiento sepa exactamente qué
  revisar sin barrer todo.
- Garantiza que una fusión de identidades, un borrado o un rechazo no dejen el grafo inconsistente.
- No es algo que uses directamente: es la razón por la que editar fichas o relaciones desde
  cualquier lado (página, comando o asistente) deja el grafo coherente.

---

## Resumen de comandos

- **Uso diario (también vía el asistente de Telegram):** `memex identidad add | list | search |
  show | relations | tree | set-parent | confirm-parent | set-kind | add-id | affiliate | unify |
  annotate | relate | confirm-relation | unrelate | candidates | resolve | help`
- **Mantenimiento del directorio:** `memex-identidades sync | add-account | accounts | interest |
  merge | reresolve | verify | classify | organize | attribute-domain | split | hierarchy | claims
  | reject-claim | derive | seed-claims | curate | maintain | hygiene | health |
  prune-chat-mentions | weave-chat-senders | help`
- **Grafo:** `memex-graph confirm | cluster | validate | reconcile | weave | cycle | list | help`

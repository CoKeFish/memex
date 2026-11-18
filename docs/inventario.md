# Colecciones (inventario)

> **Estado: tercera versión (2026-11-15).** Colecciones de cosas para lo que se quiera llevar: lo
> que hay en la cocina o el armario y toca comprar, los libros leídos, las películas vistas. Se usa
> desde la app (sección «Colecciones», `/app/inventario`) y hablándole al asistente. Sin LLM propio:
> el asistente entiende la frase y llama a los comandos; memex guarda.
>
> Cómo llegó acá, por correcciones del dueño el mismo día: (1) agrupaba por «lugar» con tres
> estados fijos → los estados son abstractos y dependen de la colección; lo general va primero y
> lo específico se crea después, por colección. (2) una colección nueva traía tres estados de
> arranque → empieza en blanco: la misma abstracción sirve para otros propósitos (libros,
> películas), así que nada de compras puede venir puesto.
>
> En el código, la API y los comandos el nombre sigue siendo `inventario`.

## Lo general

Tres piezas, iguales para cualquier colección y cualquier propósito:

- **Colección**: el conjunto que se lleva (cocina, armario, libros, películas vistas).
- **Cosa**: algo de una colección. La misma cosa en la misma colección es una sola («Papel
  higiénico» y «papel higienico» son la misma); puede repetirse en colecciones distintas.
- **Estado**: en qué está la cosa. Lo general no sabe qué estados existen ni cómo se llaman.

Una colección **nace en blanco**: sin estados y sin campos. Así ya sirve como lista.

## Lo específico: lo define cada colección

Se crea y se cambia en la app («Estados y campos» de la colección) o con el asistente. Son datos,
no código: una colección nueva, para un propósito nuevo, no necesita programar nada.

| Qué define la colección | Cómo funciona |
|---|---|
| **Sus estados** (opcionales), en orden | El primero es el **de partida**: ahí queda una cosa recién anotada. Ejemplos: libros = Por leer, Leyendo, Leído; armario = Bien, Gastada, Para reemplazar. Sin estados, sus cosas no tienen estado. |
| **Sus campos** | Los datos propios de sus cosas: autor en los libros, talla y color en el armario. Cada campo es de **texto** o de **fecha** (cuándo se leyó, cuándo se vio). Aparecen en la ficha de cada cosa de esa colección; los de fecha, con el selector de fecha. Una cosa solo acepta los campos de su colección. |
| **Si lleva compras** | Cada estado puede marcarse como «manda a la lista de compras». La colección lleva compras cuando alguno de sus estados lo hace. Solo entonces sus cosas tienen cantidad, punto de aviso, duración y «ya lo compré», y pueden salir en «Por comprar». Una colección sin ningún estado así es solo un registro. |

Reglas al cambiar lo específico:

- Renombrar o reordenar un estado no toca las cosas: siguen en ese estado, con su nombre nuevo.
- Quitar un estado deja sin estado a las cosas que estaban en él.
- Ponerle estados a una colección que no tenía no le inventa uno a lo ya anotado.
- Quitar un campo borra ese dato de las cosas de la colección.
- El tipo de un campo no se cambia: se quita y se crea de nuevo. Un campo de fecha solo acepta
  fechas (se guardan como `AAAA-MM-DD`).
- Pasar una cosa a otra colección conserva el estado si allá hay uno que se llame igual (si no,
  queda en el de partida, o sin estado si esa colección no tiene) y los datos de los campos que
  las dos tienen.
- En una colección que lleva compras, el estado de partida no puede mandar a comprar: es donde
  queda lo recién comprado.

## Compras: cuándo toca comprar

Solo para las colecciones que llevan compras. La lista se arma con tres motivos, del más firme al
más blando:

1. **Por estado**: la cosa está en un estado de su colección que manda a comprar.
2. **Por cantidad**: la cosa lleva la cuenta y lo que queda bajó a su punto de aviso (sin punto
   de aviso, al quedar en cero). No cambia el estado: el estado lo dice la persona.
3. **Por acabarse**: nadie dijo nada, pero por lo que dura ya debería estar acabándose. Entra tres
   días antes de la fecha estimada y se queda hasta que se compre o se diga «todavía hay» (deja de
   sugerirse unos días: un cuarto de lo que dura, mínimo dos).

**Cuánto dura** una cosa es lo que la persona declaró o, si no declaró nada, la mediana del tiempo
entre sus últimas compras (hacen falta dos compras en días distintos). Cada «lo compré» guarda la
fecha y deja la cosa en el estado de partida; también cuenta como compra pasar de un estado que
manda a comprar a uno que no. Las reglas están en `src/memex/inventario/reglas.py`.

## Cómo se usa

**En la app** (el ícono de cajas de la barra de arriba):

- **Cada colección**: sus cosas; si la colección tiene estados, el de cada cosa se elige en su
  fila. Lo que se escribe arriba se anota ahí; varias cosas de una vez separadas por coma.
  «Estados y campos» abre lo propio de la colección. «+ Colección» crea una, en blanco, y abre su
  hoja.
- **La ficha** (tocar el nombre): estado, colección, los campos de su colección y nota; la cuenta
  y la duración, solo si la colección lleva compras.
- **Por comprar**: aparece cuando alguna colección lleva compras. El visto marca «ya lo compré».
  **Hoy** muestra el bloque «Por comprar» cuando hay algo.

**Con el asistente** (texto, audio o el micrófono de la app, que sabe qué cosas se están viendo y
qué estados y campos acepta la colección abierta):

| Se dice | Hace |
|---|---|
| «Crea una colección de libros con estados por leer, leyendo y leído, el campo autor y la fecha en que lo leí» | `memex inventario coleccion add --name Libros --estado "Por leer" --estado Leyendo --estado Leído --campo autor --campo "leído el:fecha"` |
| «Ya leí Rayuela, lo terminé el 2 de noviembre» | `memex inventario update --name Rayuela --estado Leído --detalle "leído el=2026-11-02"` (o `add` con eso si no estaba) |
| «Anota que vi Paprika» | `memex inventario add --coleccion "Películas vistas" --name Paprika` |
| «¿Qué libros me faltan por leer?» | `memex inventario list --coleccion Libros --estado "Por leer"` |
| «En la cocina, que falta mande a comprar» | `memex inventario coleccion update --coleccion Cocina --estado Hay --estado "Falta:comprar"` |
| «Se acabó el arroz» | `memex inventario update --name arroz --estado Falta` (el estado de su colección que lo diga) |
| «Compré arroz» | `memex inventario comprado --name arroz` |
| «¿Qué tengo que comprar?» | `memex inventario por-comprar` |

Las escrituras pasan por la confirmación del asistente, como las demás. Un estado o un campo que
la colección no tiene se rechaza diciendo cuáles sí tiene; una cosa que no está anotada necesita
que se diga en qué colección va; «comprado» sobre una colección que no lleva compras se rechaza.

## Piezas

| Ruta | Qué es |
|---|---|
| `migrations/versions/0134…0137_inventario*.py` | Tablas `inventario_colecciones` (con sus campos y el tipo de cada uno), `inventario_estados`, `inventario_cosas` (estado opcional) e `inventario_compras` (una fila por compra). |
| `src/memex/inventario/reglas.py` | Reglas sin base de datos: punto de aviso, duración estimada, motivo de compra, orden de la lista. |
| `src/memex/inventario/store.py` | Colecciones (crear, cambiar estados y campos, borrar) y cosas (anotar, cambiar, comprar, posponer, borrar, listar). |
| `src/memex/inventario/cli.py` | `memex-inventario` (y `memex inventario` para el asistente). |
| `src/memex/api/routers/inventario.py` | `GET /inventario`, `/inventario/colecciones` y las escrituras de cosas. |
| `frontend/src/cliente/pages/inventario.tsx` · `inventario-ficha.tsx` · `inventario-coleccion.tsx` · `inventario.ts` | La pantalla, la ficha de una cosa, la hoja de una colección y los datos (con tests). |

## No entra (todavía)

- Más tipos de campo: hoy hay texto y fecha (una calificación se escribe como texto).
- Ordenar o filtrar una colección por un campo (por ejemplo, lo último leído primero).
- Reglas que dependan de un campo (por ejemplo, avisar por vencimiento).
- Avisos fuera de la app (resumen diario, Telegram): la lista de compras se ve en «Hoy» y en la
  pantalla.
- Que una compra detectada en un recibo actualice una colección.
- Renombrar un campo (hoy es quitar y sumar, y se pierde el dato) y deshacer un «ya lo compré».
- Anotar o cambiar sin conexión con el PC.
- Renombrar `inventario` en el código, la API y los comandos.

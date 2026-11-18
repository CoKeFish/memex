# Radar: lo que quizás te interese (sin confirmar)

> En el código: `src/memex/radar.py`, router `/radar`, página `/radar`. Migración **0117**.

## Qué es

El dueño (2026-09-28): «necesito ver en algún espacio cosas que quizás me pueden interesar pero que
no están confirmadas: eventos que quizás me interesen o descuentos». Ni la agenda (compromisos) ni
el resumen matutino (lo que hay que hacer) son ese espacio. El radar sí: se mira cuando se quiere,
y **nada de lo que hay ahí es un hecho ni un compromiso**.

Dos listas, deterministas (sin LLM propio):

- **Eventos anunciados**: los eventos del calendario con estado `anuncio` (convocatorias, charlas,
  ferias con fecha que llegaron por correo; ver `docs/modulo-eventos.md`) en los próximos `dias`
  (45 por default, 14/30/45/90 en la página). Con quién lo anunció (remitente del correo de
  origen), lugar y hora.
- **Ofertas y descuentos**: correos que el **juez de relevancia** etiquetó `tipo = oferta` (en la
  misma llamada que el veredicto: `relevance_verdicts.tipo` ∈ `oferta | evento | otro`) en los
  últimos `dias_ofertas` (30), y que cumplen UNA de dos: el gate los marcó `relevant` (p. ej. un
  descuento de tu wishlist), o **vienen de quien ya te escribe cosas relevantes** (el dominio del
  remitente tiene al menos un correo `relevant`). La publicidad de desconocidos sigue fuera, como
  siempre. La regla es general: no hay lista de marcas.

## Acciones

- **Me interesa** (anuncio): pasa a `provisional` con `commitment_source='user'` (tu palabra manda,
  ninguna regla lo vuelve a tocar), entra a «Mis eventos» y al resumen; sale del radar solo.
- **Descartar** (anuncio u oferta): lo esconde del radar. **No borra nada**: el evento sigue en el
  calendario como anuncio y el correo en el inbox. Se deshace con `DELETE /radar/{kind}/{id}/descartar`.

## API

| Ruta | Qué hace |
|---|---|
| `GET /radar?dias=45&dias_ofertas=30` | Las dos listas. |
| `POST /radar/anuncios/{id}/interesa` | El anuncio pasa a provisional. |
| `POST /radar/{anuncio\|oferta}/{id}/descartar` · `DELETE …/descartar` | Esconde / vuelve a mostrar. |

## Datos

- `relevance_verdicts.tipo` (0117): lo escribe el gate (`VerdictItem.tipo`); los veredictos
  anteriores a 0117 se sembraron `oferta` cuando el `reason` del juez hablaba de descuento,
  promoción o publicidad (regex), para que el radar no arrancara vacío.
- `radar_dismissed (user_id, kind, item_id)`: los descartes.

## Lo que NO hace (todavía)

No extrae la oferta en sí (qué es, cuánto, hasta cuándo): muestra el correo (asunto, remitente,
primeras líneas) con enlace a `/datos/:id`. Si algún día hace falta, va como módulo (`ofertas`) con
su prompt, no como excepción en el gate.

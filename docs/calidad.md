# Calidad del contenido: cómo se mide y qué la sostiene

Que una corrida termine sin errores no dice si lo que memex sacó es cierto, es de la persona o le
sirve. Esta página junta lo que existe para eso: una vara de medir con casos reales y lo que los
modelos reciben para no leer a ciegas.

## La vara de medir (`memex-eval`)

Un **caso** es un mensaje real (o varios) más lo que el sistema debería sacar de él. Correr los
casos ejecuta el **código de producción en seco** —mismos prompts, mismos modelos, mismo
agrupamiento— sin escribir en tareas, calendario, finanzas, veredictos ni asuntos. Cada corrida se
guarda y se compara con la anterior: qué se **arregló**, qué se **rompió**, qué sigue fallando.

- Etapas medibles: extracción por módulo (`extract` + `tareas`, `calendar`, `finance`…), el filtro
  de relevancia (`gate`: reglas y, si ninguna decide, el juez) y el asignador de asuntos
  (`asuntos`).
- Lo esperado se escribe corto: `{"max": 0}` (no debe salir nada), `{"min": 1}`,
  `{"some": [{campo: regex}]}` (debe haber un item así), `{"none": [{campo: regex}]}` (no debe
  haberlo), `{"verdict": "relevant"}`. El campo `*` busca en el item entero; las expresiones
  ignoran mayúsculas y tildes.
- Un caso termina en `pass`, `fail` o `error`. `error` es que la llamada falló (cuota, proveedor
  caído, respuesta cortada): no dice nada de la calidad y no cuenta como arreglado ni roto.

```
memex-eval add --name "acta: lo mío sí, lo de otros no" --stage extract --module tareas \
    --inbox 123 --expect '{"none": [{"title": "identidad visual"}]}' --note "de dónde salió"
memex-eval load --file casos.json     # muchos casos; el archivo vive FUERA del repo
memex-eval run --target tareas --label "antes del cambio"
memex-eval run                        # todos; sale con 2 si algo que pasaba se rompió
memex-eval run --target tareas --provider deepseek --model <modelo>   # medir con otro modelo
memex-eval runs · show --run N · diff --before A --after B · list · rm --name …
```

Reglas de uso:

- **Los casos son datos del dueño**: viven en la base (`eval_cases`), nunca en el repositorio.
- **Antes y después con el mismo modelo.** Dos corridas con modelos distintos no dicen nada del
  código; por eso `--provider/--model` queda escrito en la etiqueta de la corrida.
- **Correr cuesta** (llama a los modelos de verdad): `run` muestra el costo al final.
- Un caso nace de un error real o de una corrección del dueño, y guarda en `note` de dónde salió.
  Si lo esperado es una opinión y no un hecho, se le pregunta al dueño antes de registrarlo.
- Un cambio de prompt o de regla se mide antes de desplegar: se corre el objetivo tocado antes y
  después, y no se despliega con algo en «roto».

Tablas (0119): `eval_cases`, `eval_runs`, `eval_results`. Código: `src/memex/evals/`.

## Quién lee: el perfil del dueño

Los prompts hablan de «la persona que lee» sin saber cómo se llama. En un chat alcanza con marcar
el mensaje propio; cuando **otro** la nombra, o el texto es un acta con responsables por nombre,
el modelo no puede saber cuál de los nombres es ella. Medido: descartó la tarea del dueño por
creerla de otro y tomó como suyas las de los demás.

- El perfil es cómo lo nombran (nombre, apodos, nombre completo; hasta 8) y, opcional, unas líneas
  que ayuden a interpretar (hasta 600 caracteres). Se edita en **Cuenta → Cómo te llamás** o con
  `GET/PUT /owner-profile`.
- Vive en la base (`owner_profiles`, 0120) y entra en el **contenido** de cada llamada de
  extracción y del asignador de asuntos como un bloque «QUIÉN LEE». Nunca en un prompt del
  repositorio. Sin perfil, nada cambia.
- Código: `src/memex/core/owner.py`.

## Documentos largos: cada parte sabe de qué documento es

Un documento largo se extrae por tramos, cada uno en su llamada. Antes cada tramo iba a ciegas:
sin saber que era un pedazo ni de qué. Ahora cada llamada dice qué parte es («parte 3 de 8») y, de
la segunda en adelante, lleva como `context` el **comienzo del documento** (título, encabezado,
resumen, responsables, periodo de un extracto). Sirve para interpretar; se extrae solo del tramo,
así nada sale dos veces. Código: `orchestrator._document_parts`.

En tareas, la regla de documentos distingue tres clases: **material** (solo es tarea lo marcado
como trabajo para la casa o entrega), **acta o plan que reparte trabajo** (solo lo asignado a la
persona por su nombre o a todos; la lista de pendientes manda sobre la transcripción) y **notas
propias** (lo anotado como pendiente es suyo).

## Cuando un proveedor rechaza un mensaje

El filtro de contenido de un proveedor es una política de ese proveedor: su rechazo pasa al
proveedor de respaldo en vez de dejar sin procesar a toda la ventana del mensaje. Si el respaldo
también falla, el error que queda es el rechazo (describe al pedido), no el del respaldo.

Una falla registrada describe un intento, no al mensaje: se borra cuando la etapa queda hecha
(veredicto de relevancia, extracción correcta, también al reprocesar un mensaje solo), y cada
corrida automática barre las que quedaron resueltas por otro camino.

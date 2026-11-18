"""Vara de medir la calidad del contenido: casos reales con la respuesta correcta.

Por qué existe (2026-10-01). La calidad de lo que memex le dice al dueño —qué es tarea suya, qué
es relevante, a qué hilo pertenece un mensaje— solo se conocía auditando a mano. Los prompts
habían crecido a entre 130 y 225 líneas de reglas, cada una escrita para arreglar un caso, y se
desplegaban sin medir: una regla nueva podía arreglar su caso y romper otros diez sin que nadie
lo viera.

Acá cada error real se vuelve un CASO: los mensajes de origen y lo que debería salir. Antes de
desplegar un cambio de prompt, de regla o de modelo se corren todos y se compara contra la corrida
anterior: qué se arregló, qué se rompió, cuánto costó.

- `checks`   — verificación PURA de lo que salió contra lo esperado (sin LLM, sin DB).
- `store`    — casos y corridas en la base. Los casos son datos privados del dueño (mensajes
               reales): viven en la base, nunca en el repo.
- `runner`   — corre cada caso EN SECO (no escribe nada en los dominios) con el mismo código de
               producción y guarda el resultado.
- `cli`      — `memex-eval add | load | list | run | runs | show | diff | rm`.
"""

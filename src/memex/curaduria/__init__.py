"""Curaduría de duplicados por LOTES (calendario y gastos).

El juez par por par (una llamada por cada par sospechoso) quemaba la cuota de codex: cada llamada
carga ~15 000 tokens de instrucciones propias del agente para responder «sí/no» sobre ~500 tokens
de datos (2026-10-19: 90 pares en cinco minutos). Ahora la FASE 1 determinista sigue marcando
pares sospechosos, pero se juntan en LOTES (los que comparten sospechas van juntos) y un modelo
potente cura el lote entero de una vez: ve todas las fichas, puede inspeccionar los mensajes de
origen con herramientas de solo lectura (`python -m memex.curaduria.ver …`) y devuelve los grupos
que son la MISMA cosa. Las decisiones se escriben en los mismos pares candidatos, así la
consolidación no cambia.
"""

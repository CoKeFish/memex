"""Respuestas: los mensajes dirigidos a la persona que piden contestar, con el borrador listo.

`dirigido` decide (sin LLM) si un mensaje es PARA la persona: un correo donde está en Para o CC y
que no es un envío masivo; un chat privado; en un grupo, solo lo que le responde a ella o la nombra.
`service` junta esos candidatos, descarta los ya respondidos y le pide al modelo qué piden, para
cuándo y un borrador; `borradores` deja ese borrador en Gmail u Outlook, sin enviarlo.
"""

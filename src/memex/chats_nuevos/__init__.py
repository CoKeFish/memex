"""Chats nuevos: avisar cuando el dueño entra a un grupo de Telegram o WhatsApp que memex no lee.

memex solo lee los chats elegidos a mano; un grupo nuevo (el del viaje, el de un curso) quedaba
afuera sin que nadie lo dijera. `service.descubrir` compara los grupos de cada cuenta con los ya
vistos (`chats_conocidos`); el productor de avisos `chats_nuevos` pregunta por cada uno con botones
y `service.decidir` lo registra (cercano = íntimo, abierto = anuncios) o lo descarta.
"""

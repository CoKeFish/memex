# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
One owner, in Bogotá, Spanish speaker. memex is their personal memory: it reads their email, chats,
calendar and documents and turns them into agenda, tasks, money and ongoing matters. They use the
daily-use client (`/app`) on the phone (the Android app wraps the same web UI through Capacitor) and on
the desktop PC equally often: a glance on the street, a calmer review at home or at the desk.

## Product Purpose
Answer the everyday questions in seconds without opening the debug console: what is next and when to
leave, what has to be done today, what money is pending, what memex flagged. Success is that the owner
opens `/app` instead of asking the Telegram assistant or digging through the console.

## Positioning
Everything on the screen was assembled from the owner's own messages, not typed into a planner:
the agenda, the tasks and the payments come from mail, chats and documents, with the trip time to each
event already computed.

## Operating Context
- Two surfaces share one frontend: the debug console (`/`, a tool for understanding what the system did)
  and the daily-use client (`/app`: Hoy, Agenda, Pendientes, Plata, Avisos, plus «Anotar»).
- Phone (Android, Capacitor WebView, works offline for fonts and assets) and desktop browser.
- Light and dark theme both exist (toggle); the console defaults to dark.
- Notices also arrive by Telegram; the assistant there is the other entry point.

## Capabilities and Constraints
- Reads: calendar events (with confirmed / provisional / announcement status and recurrences), the trip
  plan per event (leave-at time and mode), tasks grouped by due date with their matter, pending payments,
  month spending by category, notifications.
- Writes from the client: complete a task (undo), resolve a pending payment (undo), quick-add a task or an
  event, mark notices read or remove them.
- Copy in neutral Spanish (no voseo, no marked tuteo). No internal ids, methods or confidence in the client.

## Product Principles
- The day in five seconds: the next thing and the time to leave beat everything else.
- Color must carry meaning (overdue, today, done), never decoration.
- Plain words over system words: «Atrasada 3 días», not states or codes.
- The console keeps the depth; the client stays practical.

## Brand Commitments
The owner rejected the first two client renditions: generic / template-like, washed out with low contrast,
and disliked palette and type. They do not want it corporate and cold, nor empty minimalism.

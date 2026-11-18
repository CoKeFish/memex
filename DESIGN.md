---
name: memex · app de uso diario
description: The daily-use client (/app) read like a cinema showtime board drawn in thick black outline.
colors:
  ground: "#e9edf3"
  surface: "#ffffff"
  surface-soft: "#f4f6f9"
  ink: "#0d0e12"
  ink-muted: "#4a4f5c"
  outline: "#0d0e12"
  shadow: "#0d0e12"
  on-field: "#0d0e12"
  marquee-yellow: "#ffd23f"
  overdue-coral: "#ff6b57"
  action-blue: "#4f7cff"
  done-green: "#3ccf8e"
  notice-lilac: "#b9a2ff"
  ground-dark: "#14151b"
  surface-dark: "#1f2129"
  surface-soft-dark: "#272a34"
  ink-dark: "#f1f2f6"
  ink-muted-dark: "#b3b8c5"
  overdue-coral-dark: "#ff7a66"
  action-blue-dark: "#7d9dff"
  done-green-dark: "#4fdc9c"
  notice-lilac-dark: "#c3b0ff"
typography:
  display:
    fontFamily: "Archivo Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "68px"
    fontWeight: 900
    lineHeight: 1
    letterSpacing: "-0.01em"
    fontVariation: "\"wdth\" 72"
    fontFeature: "\"tnum\" 1"
  headline:
    fontFamily: "Archivo Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "32px"
    fontWeight: 900
    lineHeight: 1
    letterSpacing: "-0.025em"
    fontVariation: "\"wdth\" 100"
  time:
    fontFamily: "Archivo Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "28px"
    fontWeight: 800
    lineHeight: 1
    letterSpacing: "-0.01em"
    fontVariation: "\"wdth\" 72"
    fontFeature: "\"tnum\" 1"
  title:
    fontFamily: "Archivo Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "19px"
    fontWeight: 800
    lineHeight: 1.3
    letterSpacing: "-0.025em"
    fontVariation: "\"wdth\" 100"
  body:
    fontFamily: "Archivo Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "17px"
    fontWeight: 700
    lineHeight: 1.375
    fontVariation: "\"wdth\" 100"
  body-sm:
    fontFamily: "Archivo Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 700
    lineHeight: 1.45
    fontVariation: "\"wdth\" 100"
  label:
    fontFamily: "Archivo Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 500
    lineHeight: 1.4
    fontVariation: "\"wdth\" 100"
  label-chip:
    fontFamily: "Archivo Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "13px"
    fontWeight: 700
    lineHeight: 1
    fontVariation: "\"wdth\" 100"
rounded:
  inner: "4px"
  box: "6px"
  sheet: "10px"
  pill: "9999px"
spacing:
  hair: "4px"
  xs: "8px"
  sm: "12px"
  md: "16px"
  gutter: "20px"
  section: "28px"
  section-lg: "32px"
  time-column: "76px"
  date-column: "104px"
components:
  button-primary:
    backgroundColor: "{colors.marquee-yellow}"
    textColor: "{colors.on-field}"
    typography: "{typography.body}"
    rounded: "{rounded.box}"
    padding: "12px 16px"
  button-action:
    backgroundColor: "{colors.action-blue}"
    textColor: "{colors.on-field}"
    typography: "{typography.body-sm}"
    rounded: "{rounded.box}"
    height: "44px"
  button-secondary:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    typography: "{typography.body-sm}"
    rounded: "{rounded.box}"
    height: "44px"
  tab-active:
    backgroundColor: "{colors.action-blue}"
    textColor: "{colors.on-field}"
    typography: "{typography.body-sm}"
    rounded: "{rounded.box}"
    padding: "4px 12px"
  tab-idle:
    textColor: "{colors.ink-muted}"
    typography: "{typography.body-sm}"
    rounded: "{rounded.box}"
    padding: "4px 12px"
  chip:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.pill}"
    height: "36px"
    padding: "0 12px"
  chip-active:
    backgroundColor: "{colors.marquee-yellow}"
    textColor: "{colors.on-field}"
    rounded: "{rounded.pill}"
    height: "36px"
    padding: "0 12px"
  pill-overdue:
    backgroundColor: "{colors.overdue-coral}"
    textColor: "{colors.on-field}"
    typography: "{typography.label-chip}"
    rounded: "{rounded.pill}"
    height: "28px"
    padding: "0 10px"
  pill-today:
    backgroundColor: "{colors.marquee-yellow}"
    textColor: "{colors.on-field}"
    typography: "{typography.label-chip}"
    rounded: "{rounded.pill}"
    height: "28px"
    padding: "0 10px"
  input:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.box}"
    height: "48px"
    padding: "0 12px"
  box:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.box}"
    padding: "12px 16px"
---

# Design System: memex · app de uso diario

Scope: this file documents only the daily-use client at `/app` (source in `frontend/src/cliente`, tokens in the `.cliente` block at the end of `frontend/src/index.css`). The debug console that shares the same frontend (everything outside `frontend/src/cliente`, with its own shadcn tokens, IBM Plex type and amber accent at the top of `index.css`) is a separate world and is out of scope. Nothing here applies to it, and nothing from it should leak into `/app`.

## Overview

**Creative North Star: "The Showtime Board"**

The day is read like a cinema showtime board drawn in thick black outline. Big condensed times own the left edge of every schedule; everything else is a flat, saturated box with a hard offset shadow, sitting on a cool pale ground. The look is loud on purpose: the owner rejected washed-out, low-contrast, template-like renditions, so contrast is maximal and color is never decorative. Each field color is a word: yellow means today or now, coral means overdue or will not make it, blue means act here, green means done, lilac means a notice.

Density is calm and phone-first: one reading column, rows at least 44px tall, generous 28 to 32px between sections, and a bottom tab bar within thumb reach with the add button seated in the middle. On wide screens the tabs move to the top bar and Hoy splits into two columns. Buttons are physical: they rest on a 3px hard shadow, lift 1px on hover and sink fully into the page when pressed.

Dark theme keeps the same world inverted at the material level: deep ink ground, light outlines, and the hard shadow takes the outline color. Field colors stay saturated and text on a field stays dark ink in both themes.

**Key Characteristics:**
- Thick ink outline (2.5px) on every container, button and field; rows inside a box are divided by the same ink (2px).
- Hard offset shadow, never blurred: 4px on boxes, 3px on buttons.
- Flat saturated fields with semantic meaning, always with dark ink text on top.
- One variable family, Archivo: condensed width for times, numerals and money; normal width for words.
- Times and dates as the anchor of the schedule, in a fixed left column.

## Colors

A cool pale ground under white boxes, black ink for every line and word, and five flat saturated fields that each mean one thing.

### Primary
- **Marquee Yellow** (`marquee-yellow`): today and now. The big date block on Hoy, the "leave at" stub rows in the day board, the primary save/add button, the active date chip, the "today" deadline pill, the brand tag and text selection. Same value in both themes.
- **Action Blue** (`action-blue`): where to act. The active tab and active segment, the "already paid" button, spending bars, focus outlines, caret and native control accent.

### Secondary
- **Overdue Coral** (`overdue-coral`): late or failing. Overdue deadline pills, failed-charge pills, the "now" rule across the day board, a leave-at stub that will not arrive in time, and load-error boxes.
- **Done Green** (`done-green`): completed. The checked task box, the row tint while a completion is pending undo (green at 25%), and incoming money amounts.

### Tertiary
- **Notice Lilac** (`notice-lilac`): memex flagged something. The unread dot on notice rows and the unread count badge on the Avisos tab.

### Neutral
- **Cool Ground** (`ground`): page background behind all boxes.
- **Board White** (`surface`): every box, list, bar, sheet and idle button.
- **Soft Panel** (`surface-soft`): the all-day cell of the time column, row hover, loading skeleton bars, empty track of a spending bar.
- **Ink** (`ink`, `outline`, `shadow`): text, every outline and divider, and the hard shadow. In light theme they are one color on purpose.
- **Muted Ink** (`ink-muted`): secondary lines only (place, matter, age of a charge, form labels, idle tab labels).
- **On-field Ink** (`on-field`): text on any colored field. It does not flip in dark theme.

Dark theme swaps the neutrals and nudges the fields lighter (the `-dark` tokens); outline and shadow both become `ink-dark`, and Marquee Yellow and On-field Ink keep their light values.

### Named Rules
**The Field Means Something Rule.** A saturated field is only used for its meaning (yellow today/now, coral overdue, blue action, green done, lilac notice). Anything without one of those meanings sits on Board White.

**The Ink on Color Rule.** Text on a colored field is always On-field Ink, in both themes. Never white text on a field.

## Typography

**Display Font:** Archivo Variable at condensed width (`wdth` 72), with ui-sans-serif, system-ui fallback
**Body Font:** Archivo Variable at normal width (`wdth` 100)

**Character:** One grotesque family, stretched two ways: condensed, heavy and tabular for anything you read as a number (times, the day numeral, money, counts), normal width for words. Weights run heavy; regular 400 is not used for content. The font ships with the app (Fontsource), so it works offline.

### Hierarchy
- **Display** (900, 68px, condensed, line-height 1): the day-of-month numeral in the Hoy date block. One per screen.
- **Headline** (900, 32px, line-height 1, tracking -0.025em): page titles (Agenda, Pendientes, Avisos; the month title on Plata at 30px). The Hoy date line uses the same voice at 26px.
- **Time** (800, 28px, condensed, tabular): event start times in the board's left column. Leave-at stubs use 22px, the "now" stamp 16px, money totals 24 to 28px, amounts in lists 18px.
- **Title** (800, 19px, tracking -0.025em): section headings ("Tu día", "Para hoy").
- **Body** (700 for event and payment titles, 600 for task titles; 17px, line-height 1.375): the main line of every row. Notice titles 16px.
- **Body small** (700, 15px): buttons, tabs, section links, summary line.
- **Label** (500, 14px): secondary lines in Muted Ink; form labels at 14px regular.
- **Chip label** (700, 13px): text inside pills; 12px for tab-bar labels and badges.

### Named Rules
**The Numbers Go Condensed Rule.** Every time, date numeral, count and amount uses the condensed width with tabular figures. Words never do, except the short "Todo el día" cell that shares the time column.

**The Sentence Case Rule.** Labels, tabs and buttons are plain sentence case Spanish. No all-caps tracked micro-labels in this world.

## Layout

Phone first. The shell is a sticky 56px top bar (white, 2.5px ink bottom rule) and, below 768px, a fixed 68px bottom tab bar (white, 2.5px ink top rule) with five tabs and the yellow add button seated in the middle slot; content gets bottom padding to clear it plus the safe-area inset. At 768px and up the tabs move into the top bar and the add button becomes a labeled button at its right.

Containers: the shell centers content at 64rem with a 20px gutter. Sub pages (Agenda, Pendientes, Plata, Avisos) narrow to a 42rem reading column. Hoy uses the full width and, at 1024px and up, splits into two columns (about 1.15fr : 1fr): the day board and tomorrow on the left, tasks, payments and notices on the right; on phone it stacks in urgency order with tomorrow last.

Rhythm on a 4px base: 12px between a section title and its box, 28 to 32px between sections, 16px row side padding, 12 to 16px row vertical padding. The schedule board has a fixed 76px time column; the Hoy date block a 104px numeral column.

## Elevation & Depth

Depth is graphic, not atmospheric: there is no blur, no gradient and no tonal stacking. Every box sits on a solid offset shadow in the outline color, so it reads like a printed card standing on the board. Interactive elements ride a slightly smaller shadow that collapses when pressed.

### Shadow Vocabulary
- **Box** (`box-shadow: 4px 4px 0 var(--c-sombra)`): lists, the day board, the date block, summary boxes, segmented controls, error boxes.
- **Button rest** (`box-shadow: 3px 3px 0 var(--c-sombra)`): buttons and checkboxes at rest.
- **Button hover** (`box-shadow: 4px 4px 0 var(--c-sombra)` with `translate(-1px, -1px)`): lifts toward the viewer.
- **Button pressed** (`box-shadow: 0 0 0` with `translate(3px, 3px)`): the button sinks into its own shadow.
- **Field focus** (`box-shadow: 3px 3px 0 var(--c-azul)`): text inputs show a blue hard shadow on focus.

### Named Rules
**The Hard Shadow Rule.** Shadows are solid offsets with zero blur, in the outline color (blue only for focused inputs). A soft or blurred shadow does not belong in this world.

**The Sink on Press Rule.** Buttons move 90ms on `cubic-bezier(0.2, 0.8, 0.2, 1)`: up 1px on hover, down into the shadow on press. Under reduced motion they stay still.

## Shapes

Gently softened rectangles (6px) with thick ink edges are the base silhouette: boxes, buttons, tabs, inputs, the brand tag. Elements nested inside a box (segment buttons, bar tracks, amount tags) step down to 4px; the bottom sheet opens with 10px top corners. Deadline pills, date chips, count badges and unread dots are full pills or circles with a 2px ink edge. Empty states use the same 6px box with a 2.5px dashed ink edge and no shadow, so "nothing here" reads as a slot rather than a card.

## Components

### Buttons
Physical and blunt: a flat field, a thick edge, a hard shadow that gives way under the finger.
- **Shape:** softened rectangle (6px), 2.5px ink edge, 3px hard shadow.
- **Primary (yellow):** Marquee Yellow, On-field Ink, heaviest weight; used for add/save ("Anotar", "Guardar") and the 48px add button in the tab bar.
- **Action (blue):** Action Blue, On-field Ink, 44px tall; for the confirming choice in a row ("Ya lo pagué").
- **Secondary (white):** Board White, Ink; for the alternative choice ("No aplica"), retry, load more, month arrows (44px square).
- **Hover / Focus / Active:** lift 1px with a 4px shadow; 3px blue focus outline offset 2px; press sinks 3px with no shadow. Disabled drops to 40 to 50% opacity and does not move.

### Chips
- **Style:** full pill, 36px tall, 2px ink edge, Board White, 14px bold.
- **State:** active is Marquee Yellow; idle hovers to Soft Panel. Used for date shortcuts in the add sheet; the "other date" chip hides the native date picker under its label.

### Pills (deadline and status)
- **Style:** full pill, 28px tall, 2px ink edge, 13px bold.
- **State:** coral for overdue or failed, yellow for today, white for everything else (later dates, "pending", "to be confirmed", "important" with a flag icon).

### Cards / Containers
- **Corner Style:** 6px.
- **Background:** Board White; Marquee Yellow for the Hoy date block; Overdue Coral for load errors.
- **Shadow Strategy:** Box (4px hard), see Elevation & Depth.
- **Border:** 2.5px ink; rows inside divided by 2px ink rules, clipped to the box.
- **Internal Padding:** 16px sides, 12 to 16px top and bottom.

### Inputs / Fields
- **Style:** 48px tall, 6px corners, 2.5px ink edge, Board White, 17px medium text.
- **Focus:** a 3px blue hard shadow plus the world's blue focus outline; caret is Action Blue.
- **Labels:** 14px Muted Ink above the field; placeholders are questions in plain Spanish.

### Navigation
- **Top bar:** white, 56px, the brand as a small yellow outlined tag in condensed heavy type; on wide screens tabs are 15px bold rectangles, idle with a transparent edge that turns ink on hover, active in Action Blue with an ink edge.
- **Bottom bar (phone):** six-slot grid, icon (22px line icon) over a 12px label; idle in Muted Ink, active as a blue outlined tile. The unread count rides the Avisos icon as a lilac outlined badge.
- **Segmented control:** a Box holding two 4px-corner segments; the active segment is blue with an ink edge.

### Showtime Board (signature)
The day schedule. One Box; a fixed 76px left column of condensed times divided from the content by a 2px ink rule; the right side carries the title (17px bold), the place with a pin icon, and a status pill when the event is provisional or an announcement. All-day items sit on top with "Todo el día" in a Soft Panel cell. A leave-at step is its own full-width Marquee Yellow stub row (coral if the trip does not arrive in time) with a navigation icon, and "now" cuts across the board as a coral rule carrying the current time. The same board renders tomorrow without the "now" rule.

### Date Block (signature)
The head of Hoy: a yellow Box whose left cell is a white 104px column holding the 68px condensed day numeral, and whose right side carries the weekday-and-date line and a one-sentence summary of the day.

### Task Row
A 28px square button-checkbox on the left (white, hover green tint, checked green with a heavy check), the task title, and a meta line of pills and the matter in Muted Ink. Completing is optimistic: the row tints green and a toast offers undo.

## Do's and Don'ts

### Do:
- **Do** outline every box, button, field and pill in ink (2.5px for boxes, buttons and fields; 2px for pills, dividers and inner edges).
- **Do** use the hard offset shadow (4px boxes, 3px buttons) in the outline color, with zero blur.
- **Do** put On-field Ink text on every saturated field, in both themes.
- **Do** set times, the day numeral, counts and money in condensed Archivo with tabular figures; set words at normal width.
- **Do** reserve each field color for its meaning: yellow today/now, coral overdue, blue action, green done, lilac notice.
- **Do** keep rows at least 44px tall and keep the add button reachable in the bottom bar on phone.

### Don't:
- **Don't** use blurred, soft or tinted ambient shadows; depth here is the hard offset only.
- **Don't** put white text on a colored field, or use a field color as decoration with no meaning.
- **Don't** use thin 1px hairline borders or borderless floating cards; the edge is the world.
- **Don't** add all-caps tracked micro-labels above titles; section titles stand on their own.
- **Don't** borrow the console's tokens (IBM Plex, amber brand, shadcn neutrals, grid-paper background) inside `/app`.

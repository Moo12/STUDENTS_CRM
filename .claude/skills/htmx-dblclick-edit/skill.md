---
name: htmx-dblclick-edit
description: Pattern for opening an edit modal on double-click of a list row using HTMX + Alpine.js. Use whenever a table or card-list row should support dblclick-to-edit in this codebase.
---
# Double-Click to Edit — HTMX Pattern

## When to use

Any list row (lessons, schedules, leads, etc.) where double-clicking should open the row's edit modal without requiring the user to click the explicit edit button.

## Pattern

Add HTMX `hx-trigger="dblclick"` directly on the row element, targeting `#modal-body`. The base modal infrastructure already fires `open-modal` after every swap into `#modal-body` via:

```html
<div id="modal-body"
     hx-on::after-swap="window.dispatchEvent(new CustomEvent('open-modal'))">
```

So no extra JS is needed — the modal opens automatically.

## Row markup

```html
<div
  hx-get="/resource/{{ item.id }}/edit"
  hx-target="#modal-body"
  hx-swap="innerHTML"
  hx-trigger="dblclick"
  title="לחץ פעמיים לעריכה"
  style="... cursor:pointer;"
  onmouseover="this.style.background='var(--surface-3)'"
  onmouseout="this.style.background='var(--surface-2)'">
  
  <!-- row content + explicit edit/delete buttons remain unchanged -->
</div>
```

## Notes

- Inner action buttons (edit/delete) have their own single-click handlers and don't interfere with the row's `dblclick` trigger.
- `cursor: pointer` + hover background (`var(--surface-3)`) signal interactivity without being heavy-handed.
- Mobile/touch: `dblclick` does not fire on touch devices — always keep the explicit edit button visible as the primary action.
- If the row has `x-show` from Alpine.js, place the HTMX attributes on the same element — they coexist fine.

## Applied in this codebase

- Lesson rows: `student_detail.html`
- Recurring schedule rows: `student_detail.html`

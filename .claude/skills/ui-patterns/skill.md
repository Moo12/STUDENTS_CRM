---
name: ui-patterns
description: All recurring UI/UX patterns used in this HTMX + Alpine.js + Jinja2 RTL codebase. Use whenever adding interactive UI elements, filters, modals, forms, or list rows.
---
# UI / UX Patterns — Reference

## 1. Row Interactions: Double-Click to Edit

Any list row (lessons, schedules) where double-clicking should open the row's edit modal.

Add `hx-trigger="dblclick"` on the row `<div>`, targeting `#modal-body`. The base modal fires `open-modal` after every swap via `hx-on::after-swap` on `#modal-body`, so no extra JS is needed.

```html
<div
  hx-get="/resource/{{ item.id }}/edit"
  hx-target="#modal-body"
  hx-swap="innerHTML"
  hx-trigger="dblclick"
  title="לחץ פעמיים לעריכה"
  style="cursor:pointer; background:var(--surface-2); ..."
  onmouseover="this.style.background='var(--surface-3)'"
  onmouseout="this.style.background='var(--surface-2)'">

  <!-- inner edit/delete buttons keep their own single-click handlers -->
</div>
```

**Notes:**
- Inner action buttons don't interfere — `dblclick` vs `click` are separate events.
- Always keep an explicit edit button for mobile (touch devices don't fire `dblclick`).
- If the row also has Alpine `x-show`, the HTMX attributes coexist fine on the same element.

**Applied in:** lesson rows and schedule rows in `student_detail.html`.

---

## 2. HTMX Modal Chain

The global modal lives in `base.html`. All modal-opening flows use the same chain:

```
hx-get → swaps HTML into #modal-body → hx-on::after-swap fires open-modal CustomEvent → Alpine x-data on #modal-root sets open=true
```

**`base.html` wiring (already in place — do not duplicate):**
```html
<!-- Overlay listens for the event -->
<div id="modal-root"
     x-data="{ open: false }"
     @open-modal.window="open = true"
     @close-modal.window="open = false"
     @keydown.escape.window="open = false"
     x-show="open" ...>

  <!-- Click backdrop to close -->
  <div @click="$dispatch('close-modal')" class="absolute inset-0"></div>

  <!-- Swappable body fires open-modal after every swap -->
  <div id="modal-body"
       hx-on::after-swap="window.dispatchEvent(new CustomEvent('open-modal'))">
  </div>
</div>
```

**To open a modal from any button:**
```html
<button hx-get="/resource/{{ id }}/edit" hx-target="#modal-body" hx-swap="innerHTML">
  עריכה
</button>
```

**To close from inside a partial:**
```html
<button type="button" onclick="window.dispatchEvent(new CustomEvent('close-modal'))">ביטול</button>
```

**To set the modal title from inside a partial:**
```html
<script>
  document.getElementById('modal-title-display').textContent = "{{ 'עריכת פריט' if item else 'פריט חדש' }}";
</script>
```

---

## 3. Alpine.js Client-Side Filtering

For list sections that need instant filter-by-status without a server round-trip, use Alpine `x-data` on the container and `x-show` on each row that reads from `data-*` attributes.

**Container:**
```html
<div class="card" x-data="{
  filter: 'upcoming',
  showMoreUpcoming: false,
  showPast: false,
  upcomingCount: {{ ns.upcoming_count }},
  pastCount: {{ ns.past_count }},
}">
```

**Each row (server-rendered, data attrs carry state):**
```html
<div
  data-upcoming="{{ 'true' if is_upcoming else 'false' }}"
  data-status="{{ lesson.status.value }}"
  data-upcoming-idx="{{ loop_ns.upcoming_idx if is_upcoming else 0 }}"
  x-show="
    (filter === 'upcoming' && $el.dataset.upcoming === 'true' && (showMoreUpcoming || parseInt($el.dataset.upcomingIdx) <= 5)) ||
    (filter === 'upcoming' && $el.dataset.upcoming === 'false' && showPast) ||
    filter === 'all' ||
    (filter !== 'upcoming' && filter !== 'all' && $el.dataset.status === filter)
  " ...>
```

**Key:** use `$el.dataset.*` (not Alpine state) to read per-row attributes inside `x-show`. All filtering is pure client-side — no HTMX request on pill click.

**Show-more pattern** (paginate within Alpine):
```html
<div x-show="filter === 'upcoming' && !showMoreUpcoming && upcomingCount > 5"
     style="text-align:center; padding-top:0.5rem; display:none;">
  <button class="btn btn-link" @click="showMoreUpcoming=true">
    הצג {{ ns.upcoming_count - 5 }} שיעורים קרובים נוספים ▾
  </button>
</div>
```

---

## 4. Filter Pills

```html
<div style="display:flex; gap:0.375rem; flex-wrap:wrap; margin-bottom:0.75rem;">
  <button class="pill" :class="filter==='upcoming' ? 'pill-on' : 'pill-off'"
    @click="filter='upcoming'; showMoreUpcoming=false; showPast=false">עתידיים</button>
  <button class="pill" :class="filter==='all' ? 'pill-on' : 'pill-off'"
    @click="filter='all'">הכל</button>
  <button class="pill" :class="filter==='completed' ? 'pill-on' : 'pill-off'"
    @click="filter='completed'">הושלם</button>
</div>
```

CSS classes `.pill`, `.pill-on`, `.pill-off` are defined in `base.html`. Active pill uses `var(--accent)` fill; inactive has border + hover state.

---

## 5. Alpine.js Collapsible Form

For add-note / add-item sections that should be hidden by default:

```html
<div x-data="{ open: false, kind: 'note' }">

  <button @click="open = true" x-show="!open" class="btn btn-secondary" ...>
    + הוסף הערה
  </button>

  <div x-show="open" x-transition class="card" style="padding:1.125rem;">
    <form @submit="open = false" ...>
      <!-- form fields -->
      <button type="button" @click="open = false" class="btn btn-ghost btn-sm">ביטול</button>
    </form>
  </div>
</div>
```

---

## 6. Stats Strip

Accumulate server-side stats using Jinja2 `namespace` (the only way to mutate a variable across a loop):

```jinja
{% set ns = namespace(upcoming_count=0, past_count=0, completed_count=0, earned=0) %}
{% for lesson in lessons %}
  {% if lesson.scheduled_at >= now %}
    {% set ns.upcoming_count = ns.upcoming_count + 1 %}
  {% else %}
    {% set ns.past_count = ns.past_count + 1 %}
  {% endif %}
  {% if lesson.status.value == 'completed' %}
    {% set ns.completed_count = ns.completed_count + 1 %}
    {% set rate = lesson.lesson_rate if lesson.lesson_rate else (student.lesson_rate if student.lesson_rate else 0) %}
    {% set ns.earned = ns.earned + rate %}
  {% endif %}
{% endfor %}
```

Display strip:
```html
<div style="display:flex; gap:0.375rem; font-size:0.75rem; color:var(--text-faint);">
  <span>{{ lessons | length }} סה״כ</span>
  {% if ns.completed_count > 0 %}<span>· {{ ns.completed_count }} הושלמו</span>{% endif %}
  {% if ns.earned > 0 %}<span>· {{ ns.earned | int }}₪</span>{% endif %}
</div>
```

---

## 7. Relative Date Labels

Dates close to today get special contextual labels with color coding:

```jinja
{% if lesson.scheduled_at.date() == today %}
  {% set date_label = "היום" %}
  {% set date_color = "#10b981" %}   {# green — today is good news #}
{% elif lesson.scheduled_at.date() == tomorrow %}
  {% set date_label = "מחר" %}
  {% set date_color = "var(--accent)" %}
{% else %}
  {% set date_label = lesson.scheduled_at.strftime("%d/%m/%y") %}
  {% set date_color = "var(--text)" %}
{% endif %}

<span style="font-weight:700; color:{{ date_color }}; white-space:nowrap; min-width:3.5rem;" dir="ltr">
  {{ date_label }}
</span>
```

`today` and `tomorrow` must be passed from the router as `date` objects:
```python
from datetime import datetime, timedelta
today = datetime.utcnow().date()
tomorrow = today + timedelta(days=1)
# pass to template: today=today, tomorrow=tomorrow, now=datetime.utcnow()
```

---

## 8. Inline Status Pills on Rows

For lesson/item status that appears inline in a row (not a badge with a dot):

```html
<span style="font-size:0.6875rem; padding:0.125rem 0.5rem; border-radius:999px; white-space:nowrap;
             border:1px solid {{ lesson_status_colors[lesson.status.value] }};
             color:{{ lesson_status_colors[lesson.status.value] }};">
  {{ lesson_status_labels[lesson.status.value] }}
</span>
```

Color map (define once at top of template or in context):
```jinja
{% set lesson_status_colors = {
  "scheduled": "var(--accent)",
  "completed": "#34d399",
  "canceled":  "var(--text-faint)",
  "no_show":   "#f87171"
} %}
```

---

## 9. Button Hierarchy

Use these in order of visual weight (most prominent → least):

| Class | Use |
|---|---|
| `btn btn-primary` | Main CTA per form/section |
| `btn btn-secondary` | Secondary action, add button |
| `btn btn-muted` | Inline row action (edit) |
| `btn btn-ghost` | Cancel / close in forms |
| `btn btn-link` | "Show more", low-priority text action |
| `btn btn-danger` | Destructive action (delete, remove) |

Add `btn-sm` to any of the above to reduce padding for use in row-level actions.

---

## 10. Form Conventions

**Two-column grid for paired fields:**
```html
<div style="display:grid; grid-template-columns:1fr 1fr; gap:0.625rem;">
  <div>
    <label class="field-label">תאריך <span style="color:var(--accent);">*</span></label>
    <input type="date" name="scheduled_date" required class="field" dir="ltr">
  </div>
  <div>
    <label class="field-label">שעה</label>
    <input type="time" name="scheduled_time" class="field" dir="ltr">
  </div>
</div>
```

**`dir="ltr"` on date/time/number/phone fields** — these always render LTR even in RTL layout.

**Optional float/int fields — do NOT use `Optional[float] = Form(None)`** — FastAPI raises a validation error when the browser submits an empty string. Use:
```python
lesson_rate: str = Form("")
# then convert manually:
rate = float(lesson_rate.strip()) if lesson_rate.strip() else None
```

Same pattern for any optional enum field:
```python
location: str = Form("")
loc = LessonLocation(location) if location.strip() else None
```

---

## 11. Empty States

Centered, faint text — no icons, no illustrations:

```html
<p style="font-size:0.8125rem; color:var(--text-faint); text-align:center; padding:1.5rem 0;">
  אין שיעורים רשומים עדיין
</p>
```

For sections with an add button, use a compact inline row instead of a full card:

```html
<div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:1rem;
            padding:0.625rem 0.875rem; background:var(--surface); border:1px solid var(--border-light);
            border-radius:12px;">
  <span style="font-size:0.8125rem; color:var(--text-faint);">אין שיעורים קבועים</span>
  <button hx-get="/schedules/new?student_id={{ student.id }}"
    hx-target="#modal-body" hx-swap="innerHTML"
    class="btn btn-secondary btn-sm">+ הוסף שיעור קבוע</button>
</div>
```

---

## 12. Status Badges (Lead/Entity Status)

For entity-level status (lead status, student status):

```html
<span class="badge badge-{{ student.status.value }}">
  <span class="badge-dot"></span>
  {{ status_labels[student.status.value] }}
</span>
```

CSS classes `badge`, `badge-dot`, and `badge-{new,contacted,active,inactive,rejected}` are in `base.html`.

---

## 13. Section Headers

Use `.label-section` for section titles inside cards:

```html
<span class="label-section">שיעורים קבועים</span>
```

This renders as small-caps uppercase tracking, faint color. Pair with a row-level action button for the standard header layout:

```html
<div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:0.75rem;">
  <span class="label-section">שיעורים קבועים</span>
  <button class="btn btn-secondary btn-sm">+ הוסף</button>
</div>
```

---

## 14. Phone Links (WhatsApp)

```html
<a href="https://wa.me/{{ parent.phone_e164 | replace('+', '') }}"
   class="phone-num"
   target="_blank" rel="noopener"
   style="color:var(--accent); text-decoration:none; opacity:0.85; transition:opacity 0.15s;"
   onmouseover="this.style.opacity='1'" onmouseout="this.style.opacity='0.85'"
   dir="ltr">
  <!-- WhatsApp SVG icon (fill #25D366) -->
  {{ parent.phone_e164 }}
</a>
```

`.phone-num` applies monospace font for alignment. `dir="ltr"` keeps phone numbers left-to-right.

---

## 15. Hebrew Copy Conventions

| Context | Phrase |
|---|---|
| Back link | חזרה |
| Add lesson | + הוסף שיעור |
| Add recurring schedule | + הוסף שיעור קבוע |
| Edit button (row) | עריכה |
| Delete button (row) | מחיקה |
| Remove (soft-end) | הסר |
| Save changes (edit form) | שמור שינויים |
| Add new (create form) | הוסף |
| Cancel | ביטול |
| Confirm delete dialog | למחוק שיעור זה? |
| Double-click hint tooltip | לחץ פעמיים לעריכה |
| Recurring indicator glyph | ↻ (with `title="שיעור קבוע"`) |
| Filter: upcoming | עתידיים |
| Filter: all | הכל |
| Filter: completed | הושלם |
| Filter: no-show | לא הגיע |
| Filter: canceled | בוטל |

---

## 16. Lesson/Schedule Location Enum Display

Location is stored as `LessonLocation` enum. Define the display map once at the top of the template:

```jinja
{% set location_labels = {"student_place": "אצל התלמיד", "my_place": "אצלי", "online": "אונליין"} %}
```

Then render inline in a row:
```jinja
{% if lesson.location %}
<span style="font-size:0.75rem; color:var(--text-faint);">{{ location_labels[lesson.location.value] }}</span>
{% endif %}
```

Default location pre-selection: pass `lesson_type` as a query param from the "add lesson" button, then in the router convert it via `_LESSON_TYPE_TO_LOCATION = {"online": "online", "in_person": "student_place", "hybrid": "student_place"}`.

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

**`base.html`**** wiring (already in place — do not duplicate):**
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
| --- | --- |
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

**`dir="ltr"`**** on date/time/number/phone fields** — these always render LTR even in RTL layout.

**Optional float/int fields — do NOT use \****`Optional[float] = Form(None)`** — FastAPI raises a validation error when the browser submits an empty string. Use:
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
| --- | --- |
| Back link | חזרה |
| Add lesson | - הוסף שיעור |
| Add recurring schedule | - הוסף שיעור קבוע |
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

---

## 17. Stack Constraints (Read Before Writing Any UI)

This project uses **server-rendered Jinja2 templates + HTMX + Alpine.js v3**. There is no build toolchain, no bundler, no Tailwind, no React, no Vue.

Rules that always apply:
- Write inline `style="..."` attributes or use existing CSS classes from `base.html`. Do **not** create new `.css` files or `<style>` blocks in templates.
- Do **not** introduce new JS libraries. Alpine.js and HTMX are already loaded globally in `base.html`.
- Do **not** invoke the `frontend-design` global skill — it assumes creative freedom and a build toolchain, neither of which apply here.
- All pages are RTL (`<html dir="rtl">`). Logical CSS properties (`margin-inline-start`, `padding-inline-end`) follow RTL automatically; `left`/`right` in absolute/fixed positioning do not — be explicit.
- The `<main>` container is `max-width:720px; padding:1.5rem 1rem` centered. Never break out of this container (no negative margins, no `width:100vw`).
- The fixed navbar height is **52px**. Any `position:sticky` or `position:fixed` content inside `<main>` must account for this offset.

---

## 18. Design Tokens Reference

All CSS custom properties are defined in `base.html` `:root`. Use these in every inline style — never hardcode colour values that duplicate them.

**Palette (derived from \****`--bg`***\* and \****`--accent`**\*\*):**

| Token | Default value | Use |
| --- | --- | --- |
| `--bg` | `#b4eae3ff` | Page canvas background |
| `--surface` | `color-mix(--bg 15%, ``````#fff``````)` | Card / panel background |
| `--surface-2` | `color-mix(--bg 50%, ``````#fff``````)` | Hover background, nested surfaces |
| `--surface-3` | `color-mix(--bg 75%, ``````#fff``````)` | Pressed / selected rows |
| `--border` | `color-mix(--bg 65%, ``````#fff``````)` | Standard border |
| `--border-light` | `color-mix(--bg 48%, ``````#fff``````)` | Subtle / inner borders |
| `--accent` | `#110014` | Primary action, links, focus rings |
| `--accent-hover` | `color-mix(--accent 80%, #000)` | Button hover state |
| `--accent-dim` | `color-mix(--accent 10%, --surface)` | Tinted background behind accent element |
| `--text` | `#1a1714` | Body text |
| `--text-muted` | `#736e67` | Secondary / helper text |
| `--text-faint` | `#5e5a56` | Placeholder, captions, metadata |
| `--danger` | (red) | Destructive action text/border |

**Typography scale:**

| Size | rem | Use |
| --- | --- | --- |
| caption | `0.75rem` | Timestamps, metadata labels, pill text |
| label | `0.8125rem` | Row action buttons, stats, secondary copy |
| body | `0.875rem` | Form inputs (`.field`), standard body text |
| nav | `0.9375rem` | Nav links |
| base | `1rem` | Section headings, modal titles |

---

## 19. Responsive / Mobile

The only breakpoint in this codebase is **480px** (phone portrait). Desktop-first: write for desktop, then collapse for mobile inside a `<style>` block at the bottom of the template or as a one-time entry in `base.html`.

### 19.1 Two-column grid → single column

Every `grid-template-columns:1fr 1fr` form grid **must** include a media-query collapse. Use a wrapper class:

```html
<div class="two-col">
  <div>...</div>
  <div>...</div>
</div>
```

Add once to `base.html`:
```css
.two-col { display:grid; grid-template-columns:1fr 1fr; gap:0.625rem; }
@media (max-width: 480px) { .two-col { grid-template-columns:1fr; } }
```

Do not use an inline `style="display:grid; grid-template-columns:1fr 1fr"` for paired fields — use `.two-col` so the collapse is automatic.

### 19.2 iOS input zoom fix

iOS Safari zooms the viewport when any `<input>`, `<select>`, or `<textarea>` with `font-size < 16px` receives focus. The `.field` class uses `0.875rem` (14px) which triggers this.

Add to `base.html` once:
```css
@media (max-width: 480px) {
  .field { font-size: 1rem; }
}
```

### 19.3 Tap target minimum

All interactive elements on mobile must have a minimum **44×44px** tap target (Apple HIG / WCAG 2.5.5). The `.btn-sm` class has `0.3125rem 0.75rem` padding which falls short.

Add to `base.html`:
```css
@media (max-width: 480px) {
  .btn-sm { padding: 0.6rem 0.875rem !important; }
  /* icon-only buttons: enforce minimum size */
  .btn-icon { min-width:44px; min-height:44px; }
}
```

For row-action buttons inside dense lists, wrap the icon in a `<button class="btn-icon">` so it gets the minimum size without reflowing text.

### 19.4 Modal on mobile

The modal overlay uses `max-width:500px`. On a 375px screen this is fine, but the horizontal padding disappears. Use a width floor:

```html
style="width: min(500px, calc(100vw - 2rem)); max-height:88vh; ..."
```

This is already correct in `base.html` — do **not** change it. Modal *content* (forms inside the modal) must still use `.two-col` so their grids collapse.

### 19.5 Horizontal overflow protection

Any flex row with many children (stat strips, pill filters, lesson rows) can cause horizontal scroll. Rules:

- Pill filter rows: always `flex-wrap:wrap`
- Stat strips: always `flex-wrap:wrap`
- Lesson/schedule rows: use `min-width:0` on flex children that contain long text so they can truncate rather than overflow
- Never set `overflow:visible` on `<main>` or `.card` — the default `overflow:hidden` on the page container prevents scroll bleed

```html
<!-- safe lesson row child -->
<span style="flex:1; min-width:0; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">
  {{ student.name }}
</span>
```

### 19.6 Touch vs. mouse interactions

**Alpine.js wiring:** `x-data="{ menuOpen: false }"` is on `<nav>`. The hamburger button toggles it. The dropdown uses `x-show="menuOpen" x-cloak x-transition`. Both the hamburger SVGs (open/close) use `x-show` to swap icons.
Touch devices do not fire `dblclick`. Every row that uses `hx-trigger="dblclick"` for inline edit **must** also have an explicit edit button visible at all times on mobile. The double-click is a desktop convenience, not the primary affordance.

Alpine.js `x-show` / `x-transition` works on touch — no changes needed there.

### 19.7 Checklist before shipping any template change

- [ ] All `grid-template-columns:1fr 1fr` → replaced with `.two-col`
- [ ] No hardcoded colour values — using CSS tokens
- [ ] Font sizes use the typography scale (not arbitrary `px` values)
- [ ] Flex rows that could overflow have `flex-wrap:wrap` or truncation
- [ ] Interactive elements that are small on desktop have `.btn-icon` or sufficient padding on mobile
- [ ] Tested at 375px viewport width in browser DevTools

---

## 20. Mobile Navbar (Hamburger Menu)

The navbar in `base.html` is responsive. On desktop (>480px) it shows all links inline. On mobile it collapses to logo + hamburger button that reveals a dropdown.

**Key classes (defined in \****`base.html`**\*\*):**

| Class | Desktop | Mobile |
| --- | --- | --- |
| `.nav-desktop-only` | visible (`display:contents`) | `display:none !important` |
| `.nav-hamburger` | `display:none` | `display:flex !important` |
| `.nav-mobile-link` | n/a | Full-width row, `min-height:44px` |

**Pattern — apply to any new nav links:**

Desktop link (inside the `.nav-desktop-only` div):
```html
<a href="/new-route" class="nav-link {% if request.url.path == '/new-route' %}nav-link-active{% endif %}">
  תווית
</a>
```

Mobile link (inside the `x-show="menuOpen"` dropdown div, after the last `<a>`):
```html
<a href="/new-route" class="nav-mobile-link {% if request.url.path == '/new-route' %}nav-link-active{% endif %}">
  תווית
</a>
```
Both must be added in sync whenever a new top-level route is created.


**Active state:** `.nav-link-active` is reused for mobile links — it sets `color:var(--accent); font-weight:700`.

**Logout on mobile:** Rendered as a `<button>` inside a `<form method="post" action="/logout">` with matching `.nav-mobile-link` min-height and `color:var(--danger)` to distinguish it visually.
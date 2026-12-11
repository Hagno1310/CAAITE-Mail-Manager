---
name: page-design
description: MailTools page design — the look and UX rules for every page. Use before creating or restyling any page in app/templates.
---

# Page design

`DESIGN.md` at the repo root is the design source of truth: read it in full before touching a template, and follow it over anything below.

- Components are the Jinja macros in `app/templates/components.html` (`ui.alert`, `ui.action`, `ui.badge`, `ui.field`, `ui.back`); tokens and classes live in `app/static/site.css`. A page is built from those only. A missing component is added there (and to `DESIGN.md`), never as a one-off `style=""` in the page.
- Server-rendered Jinja with plain HTML forms; a few lines of inline JS only where a form cannot do it. No frontend framework or build step (decided 2026-12-12).
- Every input has a label (or `aria-label`), errors use `role="alert"`, and user data is printed with autoescaping on.
- UI text in Vietnamese, using `GLOSSARY.md` words.
- Check the page in a real browser at 375 px and 1280 px (render it through the test client when login is in the way).

Done when: the page works with keyboard only, and it reads correctly at 375 px and 1280 px wide.

---
name: page-design
description: MailTools page design — the look and UX rules for every page. Use before creating or restyling any page in app/templates.
---

# Page design

`DESIGN.md` at the repo root is the design source of truth: read it in full before touching a template, and follow it over anything below.

Until `DESIGN.md` exists:

- Build on `app/templates/base.html` and the styles already in neighbouring templates; reuse their classes (`card`, `muted`, `error`, `list`) instead of adding new ones.
- Server-rendered Jinja with plain HTML forms; a few lines of inline JS only where a form cannot do it.
- Every input has a label (or `aria-label`), errors use `role="alert"`, and user data is printed with autoescaping on.
- UI text in Vietnamese, using `GLOSSARY.md` words.
- Note in the issue's closing comment: "chưa áp DESIGN.md" so the page gets a design pass once it lands.

Done when: the page works with keyboard only, and it reads correctly at 375 px and 1280 px wide.

---
name: issue-loop
description: MailTools issue loop — implement the next GitHub issue, hunt edge cases, file issues for what breaks, then move on. Use when asked to work through the issues, continue the plan, or "làm tiếp".
---

# Issue loop

Work through the GitHub issues of `Hagno1310/CAAITE-Mail-Manager` one at a time, without waiting for the user between issues. Each turn of the loop is one issue, taken to **pushed and closed**.

Ground rules that hold on every turn:

- Mail goes only to the dev redirect (`DEV_MAIL_REDIRECT`); the repo is public, so `.env`, tokens and student data never get committed.
- Domain words come from `GLOSSARY.md`; behaviour comes from `SPEC.md`. When the issue and SPEC disagree, follow the issue, update SPEC in the same commit, and say so in the closing comment.
- Commit messages follow the existing `feat: step N — …  (#N)` style, with no Co-Authored-By or Claude attribution lines.

## 1. Pick the issue

Order: open issues labelled `bug` first (lowest number first), then the lowest-numbered open issue, honouring its "Làm sau" dependency. Skip issues labelled `question`: they wait for the user. State the issue's number and title before starting.

Done when: one issue is chosen and its dependencies are closed.

## 2. Build it

Run `/implement`-style: read the issue, SPEC section and code it touches; test-first at the seams the issue's "Test:" line names (the `tdd` skill); pages follow the `page-design` skill.

Done when: every checkbox in the issue's "Tiêu chí hoàn thành" has code and a test, and `docker compose run --rm app pytest -q` is fully green.

## 3. Hunt edge cases

Attack the feature as a hostile, careless user would, through the real routes (TestClient tests or the running app). Cover every class below that the feature touches:

- **Input**: empty, whitespace, huge (10.000 rows / 10 MB limits), Vietnamese with and without accents, mixed case, duplicates, HTML/script in names and values, CSV/Excel formula injection.
- **Flow**: going back a step and redoing it, re-upload after later steps, template or course changed mid-draft, two tabs saving at once, F5 after POST, a campaign that is no longer `draft`.
- **Data at rest**: what each later step will read from the DB — is it still true after the flows above?
- **Dev safety**: could any path send mail to an address other than the dev redirect?

Every probe that breaks becomes a red test first. Then:

- In scope of the current issue → fix it now, test goes green.
- Out of scope, or needs a decision → file an issue (section 5) and keep the test as `pytest.mark.xfail(reason="#<new issue>")`.

Done when: every class above was probed or ruled irrelevant in one line, and every break is either fixed or filed.

## 4. Review and ship

1. Run the `code-review` skill against the commit before the issue started; fix what is real, file what is out of scope.
2. Full suite green again.
3. Commit, `git push origin master`.
4. Close the issue with a comment: what was built, choices the issue left open, issues filed from it, test count.

Done when: the push succeeded and the issue is closed. Then return to step 1.

Stop the loop and report to the user when: an issue needs a decision only they can make (file it with `question` and stop if nothing else is unblocked), the suite cannot run (Docker down), or a step would touch prod or real recipients.

## 5. Filing an issue

Write it in Vietnamese, in the repo's ticket shape, so it can be picked up cold:

```
## Vấn đề
<what breaks, one paragraph, from the user's point of view>

## Tái hiện
1. ... (exact steps or the failing test name)

## Kỳ vọng / Thực tế
- Kỳ vọng: ...
- Thực tế: ...

## Tiêu chí hoàn thành
- [ ] ...
- [ ] Test: ...

## Tham chiếu
Phát hiện khi làm #<N> · SPEC.md mục ...
```

Title `[bug] <short symptom>`; label `bug`, or `question` when the fix needs the user's decision (then list the options with a recommendation). Put it in the milestone of the feature it breaks.

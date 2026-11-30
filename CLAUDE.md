@AGENTS.md

Keep PII, private project identifiers, secrets, and SSH key material out of the repository and Git history. Run `npm run prepare` in each new clone. Require `pre-commit` and `commit-msg` on every commit and `pre-push` on every push. Fix any hook failure before proceeding.

Use [the product roadmap](docs/ROADMAP.md) to pick up the next delivery item and record verified progress before handing work over.

Claude Code: never write to `.claude/` inside the repo tree beyond shared, reviewed settings. Keep personal memory and notes outside the repository.

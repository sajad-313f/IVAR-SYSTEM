# Rules for anyone (person or AI tool) changing this project

IVAR GAMING has exactly ONE version: the `main` branch. Every change goes there.

## Branches
- Work directly on `main`. Do NOT create new branches, forks, backup branches or pull-request branches, even for a small fix, a redesign or an experiment.
- Before starting: `git fetch origin && git checkout main && git reset --hard origin/main` (or `git pull --ff-only`), so you build on the latest code.
- Finish with a commit on `main` and `git push origin main`. If the push is rejected because `main` moved, fetch, rebase onto `origin/main`, and push again. Never force-push `main`.
- Do not delete or rewrite history on `main`.

## Before every push
1. `python3 -m pytest tests -q` must pass. It also checks that every JavaScript file in `ivar/static/` parses; one missing bracket there shows users a white screen.
2. If the interface changed, raise `UI_VER` in `ivar/static/ui.js` and `VER` in `ivar/static/sw.js` together.
3. Look at the real screen in a browser when the change is visual. Passing tests do not prove the page looks right.

## Safety
- The repository is public: never commit passwords, tokens, private keys, `instance/` or `vendor_data/`.
- No hidden accounts or backdoors. Never store or log plain-text passwords.
- Do not claim a feature works unless it was tested.

## Updating the Codespace after a push
Type in the Codespace terminal: `git fetch origin main && git reset --hard origin/main && bash .devcontainer/update.sh`
The data in `instance/` is never touched by an update.

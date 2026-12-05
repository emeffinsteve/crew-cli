# Contributing

Thanks for looking. This repository is source-available, personal-use software maintained by Steve Taylor. It is not an official Crew project. Read [LICENSE](LICENSE) before you send a patch. A contribution does not change that license unless the maintainer says so in writing.

## Local setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
python -m unittest discover -s tests -v
```

Python 3.11 or newer. The runtime is the standard library. Tests must stay offline: they replace the HTTP transport. Do not add a test that calls `api.trycrew.com`.

`bin/crew` runs the checkout without installing. After `pip install -e .`, the `crew` command on your PATH does the same.

## Privacy bar for anything you add

This tree is public. Do not commit:

- tokens, OTP codes, phone numbers, email addresses, postal addresses
- real names of account holders, family members, employers, or merchants from a real account
- real balances, bill names, pocket names, or object ids from a real account, including base64 Relay ids
- session files (`~/.crew-api`, `session.json`, `pending.json`)
- Crew's compiled web-app JavaScript or HTML

Examples in help text, docs, and tests stay fictional: pocket `Groceries`, bill `Electric Co`, amount `$123.45`, phone `+15551234567`, email `you@example.com`.

`scripts/privacy_sweep.py` checks generic patterns (emails other than example.com, phone numbers, bearer tokens, JWTs, non-fixture Relay ids, and absolute paths under a workspace checkout or a home directory). Account-specific words stay out of the repository. Put them in the gitignored file `.privacy-denylist`, or in the `PRIVACY_DENYLIST` environment variable (newline-separated). CI reads that variable from the repository secret of the same name when it is set. GitHub Actions also runs gitleaks against the git history. Both have to pass.

## Behavior bar

- A new read is fine.
- A new write is dry-run unless the user passes `--yes`, and `--help` shows that.
- Every new verb has a one-line purpose, the flags it needs, and 1–3 copy-pasteable examples.
- A failure tells the user the next command to run.
- `--json` works on the new verb.
- Exit codes stay: 0 ok, 1 error, 2 usage, 3 auth, 4 refused.
- If the call can run twice, the second run should no-op or refuse, not duplicate a payment or a transfer.
- Do not add a prompt. Flags cover every input.

If you are not sure a mutation matches the live API, say so in [docs/api-operations.md](docs/api-operations.md) and in the PR. Do not mark a call "verified live" unless you actually ran it and can describe the result without pasting account data.

## Issues

Use the bug template. Include `crew --version` and redacted `--json` output. See [SECURITY.md](SECURITY.md).

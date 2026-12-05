# Security

## Do not paste secrets into issues

Never put these in a GitHub issue, pull request, chat transcript, or commit:

- session tokens or `Authorization` headers
- SMS or email OTP codes
- the contents of `~/.crew-api/session.json` or `pending.json`
- full phone numbers, email addresses, or street addresses
- full account numbers

A bug report should include `crew --version` and a **redacted** `--json` body. Delete token fields if any command ever printed one (it should not). You can leave pocket names and rounded amounts if you are comfortable, or replace them. Replace transaction ids if you would rather not share them. The issue template asks for this.

If a token has already been pasted somewhere public, treat it as compromised: run `crew auth logout`, log in again, and if you can, ask Crew to revoke the old session. Logout in this CLI only deletes the local files. It does not call a documented revoke endpoint (Crew's docs mention a logout REST path and do not publish it).

## Where the session is stored

Default directory: `~/.crew-api`. Override with `CREW_HOME`.

| Path | What it is |
|---|---|
| `session.json` | Bearer token, plus flags for whether login finished and whether the last call 401'd |
| `pending.json` | Mid-login state: phone id, email id, stage. Not the OTP itself |
| `transfers.json` | Recent transfer attempts, so a duplicate can be refused. Pruned after 24 hours |
| `config.json` | Optional `phone` and `email` defaults. You create this yourself |

The directory is created mode `0700`. Each file is written mode `0600`, via a temp file in the same directory and `rename`. A crash should not leave a half-written token.

`crew auth status` prints the directory path, whether login is complete, the session age, and an 8-hex-character SHA-256 prefix of the token. It does not print the token. `--check` adds one live `currentUser` read.

Import a browser token with `crew auth token-import --stdin` or `--file`. Do not pass the token as an argument.

## What a token can do

A finished session can read the account and, with `--yes`, move money, edit bills, and change pocket plans. Keep the directory on a machine you control. Do not sync it into a dotfiles repo. Do not copy it into a container image or a CI secret unless you mean to.

## Network

The CLI talks only to `https://api.trycrew.com`. It does not follow redirects, so a redirect cannot carry the bearer token to another host. The User-Agent is `crew-cli/<version> (unofficial)`.

## Privacy sweep

`scripts/privacy_sweep.py` does not contain a list of real account words. Those words, if you have them, belong in a gitignored `.privacy-denylist` file or in the `PRIVACY_DENYLIST` environment variable, one per line. Do not commit that file. The sweep reports a file hit without printing the word.

## Reporting a vulnerability in this repository

Open a private security advisory on this GitHub repository if the issue is a flaw in the CLI (for example, a way it prints or stores a token). For a lost token or a problem with your Crew account, contact Crew. This project is not Crew and cannot freeze an account.

This document is not legal advice, and it is not Crew's security policy.

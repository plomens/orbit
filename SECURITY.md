# Security

Report a vulnerability in this software to **security@getyahrootback.com**
(see the site's about page for the policy). General questions and bug reports:
**support@getyahrootback.com**.

Please do not open a public issue for something exploitable before we have
answered. We aim to acknowledge within a few days.

## What the program does with your data

- Everything runs locally. The UI is served on 127.0.0.1 only.
- Nothing is uploaded. A crash writes a support bundle under
  `~/.local/share/unbolt-run/`, and only the Email action you press opens a draft.
- Updates verify a minisign-signed manifest and a SHA-256 before installing.

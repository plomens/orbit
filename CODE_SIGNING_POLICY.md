# Code signing policy

Orbit's Windows installer is code-signed. This policy describes who signs,
what is signed, and how a user can verify it.

## Publisher

- Software publisher: **Unbolt Inc** (https://www.getyahrootback.com)
- Project: **Orbit**, the Samsung firmware workbench

## What is signed

- `Orbit-setup.exe`, the Windows installer, built from the `orbit-web` tree by
  the NSIS script `orbit-setup.nsi`.
- The `Orbit.exe` application binary inside the installer carries the
  Unbolt Inc version resource.

The Linux `.deb` and the update manifest are covered separately: the manifest
is signed with the Unbolt minisign update key, and the deb is distributed with
SHA-256 checksums.

## Who signs

Signing is performed by automation on behalf of Unbolt Inc. Roles:

| Role | Who |
|---|---|
| Author | Build automation that produces the installer |
| Reviewer | Unbolt Inc maintainer |
| Approver | Unbolt Inc maintainer |

Each signing request is reviewed and approved by a maintainer before it is
submitted. No signing key is stored in the repository; it stays in the
maintainer's local signing directory.

## How a user verifies a download

Until a CA-issued certificate is available, the installer is signed with the
Unbolt self-signed certificate. Verify it with:

```sh
osslsigncode verify -CAfile orbit-codesign.crt -in Orbit-setup.exe
```

Or on Windows, after running `install-cert.ps1` once:

```powershell
Get-AuthenticodeSignature .\Orbit-setup.exe
```

The certificate SHA-256 fingerprint is published next to the download
(`ED:8C:25:C5:03:4F:72:04:67:75:78:BA:73:FA:F6:00:FD:AC:DC:AA:2B:A0:92:EB:37:A7:B4:5F:B2:6E:70:D2`).
Every release also ships its SHA-256 sums in `SHA256SUMS.txt`.

## Privacy

Orbit collects no telemetry. Crash reports are opt-in only and are assembled
locally into a bundle you can inspect before sending. The full policy is on
the Orbit download page at https://www.getyahrootback.com/tools/orbit/.

# Signing the Windows installer

The Orbit Windows installer (`Orbit-setup.exe`) is Authenticode-signed with the
Unbolt code-signing certificate and a DigiCert RFC 3161 timestamp. The
certificate is **self-signed**: the signature is cryptographically valid and
verifiable offline, but the chain is only trusted on machines that have
installed the public certificate. Everyone else sees "Unknown publisher" and a
SmartScreen warning on first launch.

## The certificate

| Field | Value |
|---|---|
| Subject | `CN=Unbolt Inc, O=Unbolt Inc, C=GB` |
| Type | Self-signed, RSA 4096, SHA-256, codeSigning EKU |
| Validity | 2026-12-21 to 2029-12-20 |
| SHA-256 fingerprint | `ED:8C:25:C5:03:4F:72:04:67:75:78:BA:73:FA:F6:00:FD:AC:DC:AA:2B:A0:92:EB:37:A7:B4:5F:B2:6E:70:D2` |

The private key lives outside every repository in
`~/.config/unbolt/codesign/` (desktop) and is never shipped or committed. The
public certificate is published next to the downloads as
`orbit-codesign.crt`.

## Verify a download

Linux / macOS:

```sh
osslsigncode verify -CAfile orbit-codesign.crt -in Orbit-setup.exe
```

Windows (after trusting the certificate):

```powershell
Get-AuthenticodeSignature .\Orbit-setup.exe
```

## Trust it on your own Windows machine

Run `install-cert.ps1` (next to the installer in the download folder). It
imports the certificate into the current user's Root and TrustedPublisher
stores; Windows may ask for confirmation. After that the installer shows
"Unbolt Inc" as a verified publisher on that machine.

## Signing a new build

Release builds are signed on the Windows build machine with the Unbolt
code-signing certificate. The signing tool timestamps the signature and
verifies it before printing the SHA-256. The private key and signing helper
scripts are not stored in this repository.

## A fully trusted signature (no warning for anyone)

That needs a CA-issued certificate. The policy it signs against is
`CODE_SIGNING_POLICY.md`. The routes, cheapest first:

1. **SignPath Foundation** - free code signing for open-source projects,
   using SignPath's own CA-backed certificate. Requires a public repository,
   an OSI licence (Orbit is GPL-3.0-or-later), and an application approved by
   SignPath; the signing runs in their CI. Apply at signpath.io/foundation with
   the Codeberg mirror URL and this document.
2. **Azure Trusted Signing** - Microsoft's managed signing, about 10 USD per
   month, short-lived certificates, needs identity verification of the
   publisher.
3. **A commercial code-signing certificate** - OV or EV from a CA (Certum
   sells a cheap open-source option; GlobalSign, Sectigo, DigiCert for the
   rest). EV certificates bypass SmartScreen reputation building fastest. The
   certificate is delivered on a hardware token or HSM, so signing moves to a
   Windows machine with `signtool`.

Until one of those exists, the self-signed certificate plus the published
fingerprint is the strongest option, and the timestamp keeps the signature
valid after the certificate expires.

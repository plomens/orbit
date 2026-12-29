#!/usr/bin/env python3
"""Signature verification scaffold for desktop updater manifests/artifacts.

Status: scaffold — no real signing keys are shipped. This module enforces
fail-closed behavior when signatures are present.

Policy:
- If no signature/sig_key_id is present, return (True, None) (caller still
  enforces sha256).
- If signature is present but no trusted key is configured, FAIL CLOSED with a
  clear error.
- If trusted key is configured, verify with a supported algorithm. Unsupported
  algorithms fail closed.

Trusted keys are loaded from:
- env UNBOLT_UPDATE_TRUSTED_KEYS=<path> (JSON file: {"keys":{"id":"..."}} or {"id":"..."})
- env UNBOLT_UPDATE_TRUSTED_KEYS_JSON=<json>

Supported scaffold algorithms: ed25519/raw-base64, ed25519/hex, minisign (requires
`minisign` binary). Unknown algorithms fail closed.
"""
from __future__ import annotations

import base64
import binascii
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


class UpdateSignatureError(RuntimeError):
    pass


DEFAULT_TRUSTED_KEYS_PATHS = [
    Path.home() / ".config/unbolt/signing/update-trusted-keys.json",
    Path("/etc/unbolt/update-trusted-keys.json"),
]


def _load_trusted_keys() -> dict[str, str]:
    raw = os.environ.get("UNBOLT_UPDATE_TRUSTED_KEYS_JSON", "").strip()
    if raw:
        data = json.loads(raw)
    else:
        path = os.environ.get("UNBOLT_UPDATE_TRUSTED_KEYS", "").strip()
        if path:
            p = Path(path).expanduser()
            data = json.loads(p.read_text(encoding="utf-8"))
        else:
            data = None
            for candidate in DEFAULT_TRUSTED_KEYS_PATHS:
                if candidate.exists():
                    data = json.loads(candidate.read_text(encoding="utf-8"))
                    break
            if data is None:
                return {}
    if not isinstance(data, dict):
        raise UpdateSignatureError("trusted keys must be a JSON object")
    keys = data.get("keys", data)
    if not isinstance(keys, dict):
        raise UpdateSignatureError("trusted keys 'keys' must be an object")
    out = {}
    for k, v in keys.items():
        if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip():
            out[k.strip()] = v.strip()
    return out


def _sig_fields(container: dict, prefix: str = "") -> tuple[str, str, str]:
    """Return (signature, sig_key_id, alg). prefix like 'deb', 'exe', 'apk', or '' for manifest."""
    if prefix:
        sig = container.get(f"{prefix}Signature") or container.get(f"{prefix}_signature") or ""
        kid = container.get(f"{prefix}SigKeyId") or container.get(f"{prefix}SigKeyId".replace("Id", "_key_id")) or container.get(f"{prefix}SigKeyId")
        kid = kid or container.get(f"{prefix}SigKeyId") or container.get(f"{prefix}sig_key_id") or container.get(f"{prefix}SigKeyId")
        # also handle common snake/camel forms
        kid = kid or container.get(f"{prefix}SigKeyId") or container.get(f"{prefix}_sig_key_id")
        alg = container.get(f"{prefix}SignatureAlg") or container.get(f"{prefix}_signature_alg") or ""
    else:
        sig = container.get("manifestSignature") or container.get("signature") or ""
        kid = container.get("manifestSigKeyId") or container.get("sigKeyId") or container.get("sig_key_id") or ""
        alg = container.get("manifestSignatureAlg") or container.get("signatureAlg") or container.get("signature_alg") or ""
    # normalize common aliases
    if not kid:
        for k in ("sigKeyId", "sig_key_id", "keyId", "key_id"):
            v = container.get(f"{prefix}{k[0].upper()}{k[1:]}" if prefix else k)
            if isinstance(v, str) and v.strip():
                kid = v
                break
    if not isinstance(sig, str):
        sig = ""
    if not isinstance(kid, str):
        kid = ""
    if not isinstance(alg, str):
        alg = ""
    return sig.strip(), kid.strip(), alg.strip().lower()


def _verify_ed25519(signature: str, key_material: str, message: bytes) -> None:
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except Exception as exc:  # noqa: BLE001
        raise UpdateSignatureError(
            "ed25519 signature present but cryptography ed25519 support unavailable"
        ) from exc
    # key_material may be base64 raw 32-byte key, hex, or PEM/SPKI base64; try raw first.
    key_bytes = None
    for decoder in (
        lambda s: base64.b64decode(s, validate=True),
        lambda s: binascii.unhexlify(s),
    ):
        try:
            b = decoder(key_material)
            if len(b) == 32:
                key_bytes = b
                break
        except Exception:
            pass
    if key_bytes is None:
        # try DER/SPKI
        try:
            from cryptography.hazmat.primitives import serialization
            pub = serialization.load_der_public_key(base64.b64decode(key_material))
            pub.verify(base64.b64decode(signature), message)
            return
        except Exception as exc:  # noqa: BLE001
            raise UpdateSignatureError(f"unsupported ed25519 key format: {exc}") from exc
    sig_bytes = None
    for decoder in (
        lambda s: base64.b64decode(s, validate=True),
        lambda s: binascii.unhexlify(s),
    ):
        try:
            b = decoder(signature)
            if len(b) == 64:
                sig_bytes = b
                break
        except Exception:
            pass
    if sig_bytes is None:
        raise UpdateSignatureError("ed25519 signature must be base64 or hex of 64 bytes")
    Ed25519PublicKey.from_public_bytes(key_bytes).verify(sig_bytes, message)


def _verify_minisign(signature: str, key_material: str, message: bytes) -> None:
    exe = shutil.which("minisign")
    if not exe:
        raise UpdateSignatureError(
            "minisign signature present but 'minisign' binary not found (fail closed)"
        )
    with tempfile.TemporaryDirectory(prefix="unbolt-minisig-") as td:
        msg = Path(td) / "msg"
        sig = Path(td) / "msg.minisig"
        pub = Path(td) / "trusted.pub"
        msg.write_bytes(message)
        sig.write_text(signature if signature.endswith("\n") else signature + "\n", encoding="utf-8")
        pub.write_text(key_material if key_material.endswith("\n") else key_material + "\n", encoding="utf-8")
        p = subprocess.run([exe, "-Vm", str(msg), "-p", str(pub)], capture_output=True, text=True)
        if p.returncode != 0:
            raise UpdateSignatureError(
                f"minisign verification failed: {(p.stderr or p.stdout).strip()[:200]}"
            )


def verify_signature_fields(container: dict, *, prefix: str = "", message: bytes = b"") -> tuple[bool, str | None]:
    """Verify optional signature/sig_key_id fields on a manifest or tool entry.

    Returns (ok, error). ok=True with error=None means no signature present or
    signature verified. ok=False means fail closed.
    """
    sig, kid, alg = _sig_fields(container, prefix)
    if not sig and not kid:
        return True, None
    if not sig or not kid:
        return False, f"{prefix or 'manifest'} signature metadata incomplete: signature and sig_key_id required together"

    try:
        trusted = _load_trusted_keys()
    except Exception as exc:  # noqa: BLE001
        return False, f"signature present but trusted key config invalid (fail closed): {exc}"

    if not trusted:
        return False, (
            f"{prefix or 'manifest'} signature present (sig_key_id={kid}) but no trusted update keys configured; "
            "set UNBOLT_UPDATE_TRUSTED_KEYS or UNBOLT_UPDATE_TRUSTED_KEYS_JSON (fail closed)"
        )
    if kid not in trusted:
        return False, f"signature key {kid!r} not in trusted update keys (fail closed)"

    if not alg:
        # infer conservatively
        alg = "ed25519" if len(sig) < 300 else "minisign"

    try:
        if alg in ("ed25519", "ed25519/raw", "ed25519-raw"):
            _verify_ed25519(sig, trusted[kid], message)
        elif alg in ("minisign",):
            _verify_minisign(sig, trusted[kid], message)
        else:
            return False, f"signature algorithm {alg!r} not supported by updater scaffold (fail closed)"
    except UpdateSignatureError as exc:
        return False, str(exc)
    except Exception as exc:  # noqa: BLE001
        return False, f"signature verification failed (fail closed): {exc}"
    return True, None

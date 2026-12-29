"""Orbit — anti-rollback (update-bit) safety checks.

Samsung firmware strings carry a single digit between the region code and the
build code:

    F956B XXU 4 EZIH
    │      │   │ └── build code
    │      │   └──── update bit (anti-rollback counter)
    │      └──────── region / operator code
    └─────────────── model

The update bit is the anti-rollback counter enforced by the bootloader. Flashing
a build whose bit is *lower* than the phone's is refused with
"SW REV CHECK FAIL!!!" and nothing is written. Flashing a build whose bit is
*higher* permanently raises the floor: afterwards the phone will refuse every
build with a lower or equal bit, including the one it is running today.

No other Samsung firmware tool warns about this, and it is the single most
expensive mistake in the flashing community, so Orbit checks it before every
download.

Pure functions only — no Tk, no network. Imported by gui.py and unit-tested in
tests/test_safety.py.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

#: model(3-8) + region(3 letters) + bit(1 digit) + code(4)
_BUILD_RE = re.compile(
    r"^(?P<model>[A-Z][A-Z0-9]{2,7})"
    r"(?P<region>[A-Z]{3})"
    r"(?P<bit>\d)"
    r"(?P<code>[A-Z0-9]{4})$"
)

LEVEL_OK = "ok"
LEVEL_INFO = "info"
LEVEL_WARN = "warn"
LEVEL_BLOCK = "block"


@dataclass(frozen=True)
class Build:
    """A parsed Samsung build string."""

    raw: str
    model: str
    region: str
    bit: int
    code: str

    @property
    def label(self) -> str:
        return f"{self.model}{self.region}{self.bit}{self.code}"


@dataclass(frozen=True)
class Assessment:
    """The verdict shown to the user before a download/flash."""

    level: str
    headline: str
    detail: str = ""
    target: Optional[Build] = None
    device: Optional[Build] = None

    @property
    def blocks(self) -> bool:
        return self.level == LEVEL_BLOCK

    @property
    def needs_confirmation(self) -> bool:
        return self.level in (LEVEL_WARN, LEVEL_BLOCK)


def parse_build(value: str) -> Optional[Build]:
    """Parse a Samsung build/version string.

    Accepts a bare build code (``F956BXXU4EZIH``), the ``SM-`` prefixed model
    form, a full FUS display string
    (``F956BXXS4DZI1/F956BOXM4DZI1/F956BXXS4DZI1``) or anything with one of
    those inside. Returns ``None`` when the string does not look like a build.
    """
    if not value:
        return None
    text = str(value).strip().upper()
    # FUS display strings are slash separated; the PDA is the first segment.
    text = text.split("/")[0].strip()
    # Accept "SM-F956B..." by dropping the marketing prefix.
    if text.startswith("SM-"):
        text = text[3:]
    text = text.replace("-", "").replace(" ", "")
    if not text:
        return None
    match = _BUILD_RE.match(text)
    if not match:
        return None
    return Build(
        raw=text,
        model=match.group("model"),
        region=match.group("region"),
        bit=int(match.group("bit")),
        code=match.group("code"),
    )


def assess(
    target: str,
    device: Optional[str] = None,
    target_model: Optional[str] = None,
    device_model: Optional[str] = None,
) -> Assessment:
    """Compare a firmware about to be downloaded with the phone's current build.

    ``target`` is the version Orbit resolved for the chosen model/region.
    ``device`` is the build the connected phone reports (``ro.build.id`` /
    ``ro.build.version.incremental``); ``None`` when no phone is connected.
    """
    want = parse_build(target)
    if want is None:
        return Assessment(
            LEVEL_INFO,
            "Update bit unknown",
            f"Orbit could not read an update bit from “{target}”. Check the "
            "build string before flashing.",
        )

    have = parse_build(device) if device else None
    if have is None:
        return Assessment(
            LEVEL_INFO,
            f"This build is on update bit {want.bit}",
            "No phone is connected, so Orbit cannot compare it with your "
            "current build. A lower bit than your phone's is refused by the "
            "bootloader (SW REV CHECK FAIL); a higher bit cannot be undone.",
            target=want,
        )

    t_model = (target_model or want.model).upper().replace("SM-", "")
    d_model = (device_model or have.model).upper().replace("SM-", "")
    if t_model and d_model and t_model != d_model:
        return Assessment(
            LEVEL_WARN,
            f"Different model: {t_model} firmware for a {d_model} phone",
            "Cross-model flashing usually fails, and when it does write it "
            "can leave the phone unbootable. Only continue if you know this "
            "combination is safe.",
            target=want,
            device=have,
        )

    if want.bit < have.bit:
        return Assessment(
            LEVEL_BLOCK,
            f"Refused by the bootloader — bit {want.bit} is below your phone's bit {have.bit}",
            f"Samsung will answer “SW REV CHECK FAIL!!!” and write nothing. "
            f"The phone is on {have.label} (bit {have.bit}); this download is "
            f"{want.label} (bit {want.bit}). Pick the newest build for your "
            f"region instead.",
            target=want,
            device=have,
        )

    if want.bit > have.bit:
        return Assessment(
            LEVEL_WARN,
            f"This raises your anti-rollback bit from {have.bit} to {want.bit}",
            f"After flashing {want.label} the phone will refuse every build "
            f"with bit {want.bit} or lower — including {have.label}, the build "
            f"it is running now. There is no way back without a newer build. "
            f"Continue only if you are sure.",
            target=want,
            device=have,
        )

    same_bit_older = want.code < have.code
    return Assessment(
        LEVEL_OK,
        f"Safe — same update bit ({want.bit}) as your phone",
        (f"{want.label} is an older build code than {have.label} on the same "
         f"update bit, so the bootloader will accept it. Your data is only "
         f"kept if you use HOME_CSC."
         if same_bit_older else
         f"{want.label} matches the anti-rollback bit of {have.label}, so it "
         f"can be flashed and rolled back normally."),
        target=want,
        device=have,
    )

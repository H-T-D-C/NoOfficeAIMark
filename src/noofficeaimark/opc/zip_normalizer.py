"""Layer 5 ZIP container normalization and atomic file writing."""

from __future__ import annotations

import io
import os
import shutil
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from noofficeaimark.models import CleanAction, Layer, Profile
from noofficeaimark.opc.package import OpcPackage

# Neutral non-epoch, non-template DOS timestamp used when normalizing ZIP entry dates.
DEFAULT_CLEAN_ZIP_DATETIME: tuple[int, int, int, int, int, int] = (2025, 1, 1, 0, 0, 0)


def _is_template_zip_datetime(dt: tuple[int, int, int, int, int, int]) -> bool:
    y, m, d = dt[0], dt[1], dt[2]
    if (y, m, d) == (1980, 1, 1):
        return True
    if (y, m, d) == (2013, 12, 23):
        return True
    if (y, m) == (2013, 1):
        return True
    return False


def parse_iso_to_zip_datetime(iso_str: str | None) -> tuple[int, int, int, int, int, int] | None:
    """Convert an ISO 8601 / W3CDTF string to a valid DOS ZIP 6-tuple."""
    if not iso_str:
        return None
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    except ValueError:
        return None
    year = max(1980, min(2107, dt.year))
    # DOS timestamps have 2-second granularity.
    sec = dt.second - (dt.second % 2)
    return (year, dt.month, dt.day, dt.hour, dt.minute, sec)


def build_clean_zip(
    pkg: OpcPackage,
    *,
    profile: Profile,
    target_datetime: tuple[int, int, int, int, int, int] | None = None,
) -> tuple[bytes, list[CleanAction]]:
    """Serialize an OpcPackage into a clean ZIP archive and record Layer 5 actions."""
    actions: list[CleanAction] = []
    norm_dt = target_datetime or DEFAULT_CLEAN_ZIP_DATETIME

    unix_fixed = 0
    extra_stripped = 0
    dt_fixed = 0
    comment_removed = False

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zout:
        if pkg.archive_comment:
            comment_removed = True
        zout.comment = b""

        for name in pkg.list_parts():
            data = pkg.read_bytes(name)
            orig_info = pkg.get_zip_info(name)

            new_dt = orig_info.date_time
            if profile == Profile.STRICT:
                if orig_info.date_time != norm_dt:
                    new_dt = norm_dt
                    dt_fixed += 1
            elif _is_template_zip_datetime(orig_info.date_time):
                new_dt = norm_dt
                dt_fixed += 1

            new_info = zipfile.ZipInfo(filename=name, date_time=new_dt)
            new_info.compress_type = (
                orig_info.compress_type
                if orig_info.compress_type in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
                else zipfile.ZIP_DEFLATED
            )

            if orig_info.create_system != 0:
                unix_fixed += 1
            new_info.create_system = 0  # Standard DOS/Windows Office convention
            new_info.create_version = 20

            if orig_info.extra:
                extra_stripped += 1
            new_info.extra = b""
            new_info.external_attr = 0
            new_info.comment = b""

            zout.writestr(new_info, data)

    if unix_fixed:
        actions.append(
            CleanAction(
                layer=Layer.LAYER5_ZIP_CONTAINER,
                location="(ZIP container)",
                field="create_system",
                action="normalized",
                before=f"non-DOS flag on {unix_fixed} entries",
                after="DOS/Windows (0)",
            )
        )
    if extra_stripped:
        actions.append(
            CleanAction(
                layer=Layer.LAYER5_ZIP_CONTAINER,
                location="(ZIP container)",
                field="extra_fields",
                action="removed",
                before=f"extra fields on {extra_stripped} entries",
                after="(empty)",
            )
        )
    if dt_fixed:
        dt_str = f"{norm_dt[0]:04d}-{norm_dt[1]:02d}-{norm_dt[2]:02d} {norm_dt[3]:02d}:{norm_dt[4]:02d}:{norm_dt[5]:02d}"
        actions.append(
            CleanAction(
                layer=Layer.LAYER5_ZIP_CONTAINER,
                location="(ZIP container)",
                field="entry date_time",
                action="normalized",
                before=f"template/unnormalized dates on {dt_fixed} entries",
                after=dt_str,
            )
        )
    if comment_removed:
        actions.append(
            CleanAction(
                layer=Layer.LAYER5_ZIP_CONTAINER,
                location="(ZIP container)",
                field="archive comment",
                action="removed",
                before=pkg.archive_comment.decode("utf-8", errors="ignore")[:80],
                after="(empty)",
            )
        )

    return buf.getvalue(), actions


def atomic_write_bytes(
    target: Path,
    data: bytes,
    *,
    backup: bool = False,
) -> Path | None:
    """Write bytes atomically via temp file + os.replace(), optionally creating a .bak backup."""
    target.parent.mkdir(parents=True, exist_ok=True)
    backup_path: Path | None = None

    if backup and target.exists():
        candidate = target.with_name(target.name + ".bak")
        idx = 1
        while candidate.exists():
            candidate = target.with_name(f"{target.name}.bak.{idx}")
            idx += 1
        shutil.copy2(target, candidate)
        backup_path = candidate

    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise

    return backup_path

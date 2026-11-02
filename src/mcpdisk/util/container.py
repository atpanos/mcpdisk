"""Archive helpers with conservative limits.

These guards exist because archives are attacker-controlled input: entry names
can escape the extraction root (zip slip), and compressed data can expand
massively (zip bombs). Only names are listed by default; reading an entry is
explicit and bounded.
"""

from __future__ import annotations

import stat
import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

MAX_LISTED_ENTRIES = 200
MAX_ENTRY_BYTES = 10 * 1024 * 1024
MAX_COMPRESSION_RATIO = 100


class ArchiveError(Exception):
    """The archive or one of its entries cannot be read safely."""


@dataclass(frozen=True, slots=True)
class ArchiveEntry:
    name: str
    size: int
    kind: str  # "file" | "dir" | "symlink" | "other"
    note: str | None = None


@dataclass(frozen=True, slots=True)
class ArchiveListing:
    entries: list[ArchiveEntry]
    total: int
    truncated: bool


def is_safe_name(name: str) -> bool:
    """Reject absolute paths, parent traversal and Windows drive prefixes."""
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    if path.is_absolute():
        return False
    parts = [part for part in path.parts if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        return False
    first = parts[0]
    return not (len(first) >= 2 and first[1] == ":")


def _zip_kind(info: zipfile.ZipInfo) -> str:
    mode = info.external_attr >> 16
    if stat.S_ISLNK(mode):
        return "symlink"
    if info.is_dir():
        return "dir"
    return "file"


def list_zip(path: Path) -> ArchiveListing:
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ArchiveError(f"not a valid ZIP archive: {exc}") from None

    with archive:
        infos = archive.infolist()
        entries: list[ArchiveEntry] = []
        for info in infos[:MAX_LISTED_ENTRIES]:
            kind = _zip_kind(info)
            note = _zip_note(info)
            entries.append(
                ArchiveEntry(name=info.filename, size=info.file_size, kind=kind, note=note)
            )
    return ArchiveListing(entries=entries, total=len(infos), truncated=len(infos) > len(entries))


def _zip_note(info: zipfile.ZipInfo) -> str | None:
    if not is_safe_name(info.filename):
        return "unsafe name (ignored for extraction)"
    if info.file_size > MAX_ENTRY_BYTES:
        return "too large"
    if info.compress_size and info.file_size / info.compress_size > MAX_COMPRESSION_RATIO:
        return "suspicious compression ratio"
    return None


def read_zip_entry(path: Path, name: str, *, max_bytes: int = MAX_ENTRY_BYTES) -> bytes:
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ArchiveError(f"not a valid ZIP archive: {exc}") from None

    with archive:
        try:
            info = archive.getinfo(name)
        except KeyError:
            raise ArchiveError(f"entry not found: {name}") from None
        if not is_safe_name(info.filename):
            raise ArchiveError(f"refusing unsafe entry name: {info.filename}")
        if info.file_size > max_bytes:
            raise ArchiveError(f"entry is too large ({info.file_size} bytes, limit {max_bytes})")
        if info.compress_size and info.file_size / info.compress_size > MAX_COMPRESSION_RATIO:
            raise ArchiveError("refusing entry with a suspicious compression ratio")
        with archive.open(info) as handle:
            data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ArchiveError(f"entry is too large (limit {max_bytes} bytes)")
    return data


def list_tar(path: Path) -> ArchiveListing:
    try:
        archive = tarfile.open(path, "r:*")
    except (tarfile.TarError, OSError) as exc:
        raise ArchiveError(f"not a valid TAR archive: {exc}") from None

    with archive:
        members = archive.getmembers()
        entries: list[ArchiveEntry] = []
        for member in members[:MAX_LISTED_ENTRIES]:
            if member.issym() or member.islnk():
                kind = "symlink"
            elif member.isdir():
                kind = "dir"
            elif member.isfile():
                kind = "file"
            else:
                kind = "other"
            note = None
            if not is_safe_name(member.name):
                note = "unsafe name (ignored for extraction)"
            elif member.size > MAX_ENTRY_BYTES:
                note = "too large"
            entries.append(ArchiveEntry(name=member.name, size=member.size, kind=kind, note=note))
    return ArchiveListing(
        entries=entries, total=len(members), truncated=len(members) > len(entries)
    )


def read_tar_entry(path: Path, name: str, *, max_bytes: int = MAX_ENTRY_BYTES) -> bytes:
    try:
        archive = tarfile.open(path, "r:*")
    except (tarfile.TarError, OSError) as exc:
        raise ArchiveError(f"not a valid TAR archive: {exc}") from None

    with archive:
        try:
            member = archive.getmember(name)
        except KeyError:
            raise ArchiveError(f"entry not found: {name}") from None
        if not is_safe_name(member.name):
            raise ArchiveError(f"refusing unsafe entry name: {member.name}")
        if member.issym() or member.islnk() or not member.isfile():
            raise ArchiveError(f"not a regular file entry: {name}")
        if member.size > max_bytes:
            raise ArchiveError(f"entry is too large ({member.size} bytes, limit {max_bytes})")
        handle = archive.extractfile(member)
        if handle is None:
            raise ArchiveError(f"cannot read entry: {name}")
        with handle:
            data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ArchiveError(f"entry is too large (limit {max_bytes} bytes)")
    return data

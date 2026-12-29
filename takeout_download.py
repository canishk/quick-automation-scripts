#!/usr/bin/env python3
"""Copy Google Photos Takeout media (and JSON sidecars) filtered by date."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Callable, Iterator, Optional
from zoneinfo import ZoneInfo

MEDIA_EXTENSIONS = {
    ".3gp",
    ".avif",
    ".avi",
    ".bmp",
    ".gif",
    ".heic",
    ".heif",
    ".jpeg",
    ".jpg",
    ".mkv",
    ".m4v",
    ".mov",
    ".mp4",
    ".png",
    ".tif",
    ".tiff",
    ".webp",
}

EDITED_MARKERS = ("-edited", "-bearbeitet", "-modifié", "-modifie")

TRASH_FOLDER_RE = re.compile(r"trash|papierkorb|corbeille|cestino", re.I)
YEAR_FOLDER_RES = (
    re.compile(r"^photos from (\d{4})$", re.I),
    re.compile(r"^fotos von (\d{4})$", re.I),
    re.compile(r"^photos de (\d{4})$", re.I),
    re.compile(r"^foto del (\d{4})$", re.I),
    re.compile(r"^fotografias de (\d{4})$", re.I),
)

GOOGLE_PHOTOS_ROOT_MARKERS = ("google photos", "google fotos", "google fotografie")


@dataclass(frozen=True)
class FileEntry:
    """One file in a Takeout export (filesystem or inside a zip)."""

    rel_path: str
    source_path: Path
    in_zip: bool
    size: int
    mtime: Optional[float] = None

    @property
    def posix(self) -> PurePosixPath:
        return PurePosixPath(self.rel_path)

    @property
    def name(self) -> str:
        return self.posix.name

    @property
    def parent_rel(self) -> str:
        parent = self.posix.parent
        return "" if str(parent) == "." else str(parent).replace("\\", "/")


@dataclass
class CopyReport:
    copied: int = 0
    skipped_album: int = 0
    skipped_filter: int = 0
    skipped_edited: int = 0
    undated: list[str] = field(default_factory=list)
    dry_run_listed: int = 0


def normalize_path(path: str) -> str:
    return path.replace("\\", "/")


def is_media_name(name: str) -> bool:
    return Path(name).suffix.lower() in MEDIA_EXTENSIONS


def is_album_metadata_json(entry: FileEntry) -> bool:
    return entry.name.lower() == "metadata.json"


def is_sidecar_json(entry: FileEntry) -> bool:
    if not entry.name.lower().endswith(".json"):
        return False
    if is_album_metadata_json(entry):
        return False
    return True


def should_skip_path(rel_path: str) -> bool:
    lower = rel_path.lower()
    if lower.endswith("archive_browser.html"):
        return True
    parts = PurePosixPath(rel_path).parts
    for part in parts:
        if TRASH_FOLDER_RE.search(part):
            return True
    return False


def is_edited_media_name(name: str) -> bool:
    stem = Path(name).stem.lower()
    for marker in EDITED_MARKERS:
        if marker in stem:
            return True
    return False


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def bracket_swap(filename: str) -> str:
    match = None
    for m in re.finditer(r"\(\d+\)\.", filename):
        match = m
    if match is None:
        return filename
    bracket = match.group(0).replace(".", "")
    without = filename[: match.start()] + filename[match.end() :]
    return f"{without}{bracket}"


def remove_edited_suffix(filename: str) -> str:
    name = nfc(filename)
    stem, suffix = Path(name).stem, Path(name).suffix
    lower = stem.lower()
    for marker in EDITED_MARKERS:
        idx = lower.find(marker)
        if idx != -1:
            stem = stem[:idx]
            return stem + suffix
    return name


def remove_edited_regex(filename: str) -> str:
    name = nfc(filename)
    pattern = re.compile(
        r"(?P<extra>-[A-Za-zÀ-ÖØ-öø-ÿ]+(?:\(\d+\))?)(?=\.\w+$)"
    )
    matches = list(pattern.finditer(name))
    if len(matches) != 1:
        return name
    return name.replace(matches[0].group("extra"), "", 1)


def remove_digit_before_ext(filename: str) -> str:
    return re.sub(r"\(\d+\)\.", ".", filename)


def strip_extension(filename: str) -> str:
    return Path(filename).stem


def fit_sidecar_base(base: str) -> str:
    full = f"{base}.json"
    if len(full) <= 51:
        return full
    return f"{base[: 51 - len('.json')]}.json"


def candidate_sidecar_names(media_basename: str) -> list[str]:
    """Sidecar filenames Google Takeout may use for a media basename."""
    names: list[str] = []

    def add_for_name(name: str) -> None:
        names.append(fit_sidecar_base(name))
        names.append(fit_sidecar_base(f"{name}.supplemental-metadata"))
        dup = re.match(r"^(.+)\((\d+)\)(\.[^.]+)$", name)
        if dup:
            bare = f"{dup.group(1)}{dup.group(3)}"
            num = dup.group(2)
            full_base = f"{bare}.supplemental-metadata"
            full_with_json = f"{full_base}.json"
            if len(full_with_json) <= 51:
                trunc_base = full_base
            else:
                trunc_base = full_base[: 51 - len(".json")]
            names.append(f"{trunc_base}({num}).json")
            names.append(f"{bare}({num}).json")

    add_for_name(media_basename)
    return names


NAME_TRANSFORMS: list[Callable[[str], str]] = [
    lambda s: s,
    bracket_swap,
    remove_edited_suffix,
    remove_edited_regex,
    strip_extension,
    remove_digit_before_ext,
    lambda s: remove_digit_before_ext(bracket_swap(s)),
    lambda s: remove_edited_suffix(bracket_swap(s)),
]


def google_photos_subpath(rel_path: str) -> Optional[PurePosixPath]:
    parts = PurePosixPath(rel_path).parts
    for idx, part in enumerate(parts):
        if part.lower() in GOOGLE_PHOTOS_ROOT_MARKERS:
            return PurePosixPath(*parts[idx + 1 :])
    return None


def classify_folder(folder_name: str) -> tuple[str, Optional[int]]:
    """Return ('year', year_int), ('album', None), or ('other', None)."""
    for pat in YEAR_FOLDER_RES:
        m = pat.match(folder_name)
        if m:
            return "year", int(m.group(1))
    return "album", None


def folder_context(rel_path: str) -> tuple[str, Optional[int]]:
    sub = google_photos_subpath(rel_path)
    if sub is None or not sub.parts:
        return "other", None
    folder = sub.parts[0]
    kind, year = classify_folder(folder)
    return kind, year


def discover_inputs(input_path: Path) -> tuple[list[Path], Optional[Path]]:
    """Return zip files to read and optional single extracted root."""
    if input_path.is_file() and input_path.suffix.lower() == ".zip":
        return [input_path.resolve()], None
    if input_path.is_dir():
        zips = sorted(input_path.glob("*.zip"))
        if zips:
            return [p.resolve() for p in zips], None
        return [], input_path.resolve()
    raise SystemExit(f"--input not found or unsupported: {input_path}")


def iter_zip_entries(zip_path: Path) -> Iterator[FileEntry]:
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = normalize_path(info.filename)
            yield FileEntry(
                rel_path=name,
                source_path=zip_path,
                in_zip=True,
                size=info.file_size,
                mtime=_zip_mtime(info),
            )


def _zip_mtime(info: zipfile.ZipInfo) -> Optional[float]:
    try:
        dt = datetime(*info.date_time, tzinfo=timezone.utc)
        return dt.timestamp()
    except (TypeError, ValueError):
        return None


def iter_folder_entries(root: Path) -> Iterator[FileEntry]:
    root = root.resolve()
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel = normalize_path(str(path.relative_to(root)))
        st = path.stat()
        yield FileEntry(
            rel_path=rel,
            source_path=path,
            in_zip=False,
            size=st.st_size,
            mtime=st.st_mtime,
        )


def build_index(
    zips: list[Path], folder_root: Optional[Path]
) -> dict[str, dict[str, FileEntry]]:
    """Map parent_rel -> {basename -> FileEntry}. Later sources override."""
    by_dir: dict[str, dict[str, FileEntry]] = {}
    for zip_path in zips:
        for entry in iter_zip_entries(zip_path):
            if should_skip_path(entry.rel_path):
                continue
            by_dir.setdefault(entry.parent_rel, {})[entry.name] = entry
    if folder_root is not None:
        for entry in iter_folder_entries(folder_root):
            if should_skip_path(entry.rel_path):
                continue
            by_dir.setdefault(entry.parent_rel, {})[entry.name] = entry
    return by_dir


def read_entry_bytes(entry: FileEntry) -> bytes:
    if entry.in_zip:
        with zipfile.ZipFile(entry.source_path, "r") as zf:
            return zf.read(entry.rel_path)
    return entry.source_path.read_bytes()


def find_sidecar(
    media: FileEntry, dir_index: dict[str, FileEntry]
) -> Optional[FileEntry]:
    media_base = media.name
    tried: set[str] = set()
    for transform in NAME_TRANSFORMS:
        transformed = transform(media_base)
        for candidate in candidate_sidecar_names(transformed):
            if candidate in tried:
                continue
            tried.add(candidate)
            if candidate in dir_index:
                cand = dir_index[candidate]
                if is_sidecar_json(cand):
                    return cand
    # Prefix match for aggressive truncation (json name starts with media prefix).
    base_stem = Path(media_base).stem
    matches = []
    for name, entry in dir_index.items():
        if not is_sidecar_json(entry):
            continue
        json_stem = name[:-5] if name.lower().endswith(".json") else name
        if name in tried:
            continue
        if json_stem.startswith(base_stem) or base_stem.startswith(json_stem):
            matches.append(entry)
        elif media_base.startswith(json_stem):
            matches.append(entry)
    if len(matches) == 1:
        return matches[0]
    return None


def find_live_partner_json(
    media: FileEntry,
    dir_index: dict[str, FileEntry],
    sidecar_cache: dict[str, Optional[FileEntry]],
) -> Optional[FileEntry]:
    """Motion/live video often has no JSON; reuse still image sidecar in same folder."""
    stem = Path(media.name).stem
    for name, other in dir_index.items():
        if not is_media_name(name) or name == media.name:
            continue
        if Path(name).stem != stem:
            continue
        other_sidecar = find_sidecar(other, dir_index)
        if other_sidecar is None and is_edited_media_name(other.name):
            orig = remove_edited_suffix(other.name)
            pseudo = FileEntry(
                rel_path=str(PurePosixPath(other.parent_rel) / orig),
                source_path=other.source_path,
                in_zip=other.in_zip,
                size=0,
            )
            other_sidecar = find_sidecar(pseudo, dir_index)
        if other_sidecar:
            return other_sidecar
    return None


def sidecar_for_media(
    media: FileEntry,
    dir_index: dict[str, FileEntry],
    sidecar_cache: dict[str, Optional[FileEntry]],
) -> Optional[FileEntry]:
    key = media.rel_path
    if key in sidecar_cache:
        return sidecar_cache[key]
    if is_edited_media_name(media.name):
        original_name = remove_edited_suffix(media.name)
        if original_name != media.name:
            pseudo = FileEntry(
                rel_path=str(PurePosixPath(media.parent_rel) / original_name),
                source_path=media.source_path,
                in_zip=media.in_zip,
                size=0,
            )
            sc = find_sidecar(pseudo, dir_index)
            sidecar_cache[key] = sc
            return sc
    sc = find_sidecar(media, dir_index)
    if sc is None:
        sc = find_live_partner_json(media, dir_index, sidecar_cache)
    sidecar_cache[key] = sc
    return sc


def parse_json_metadata(data: dict) -> tuple[Optional[int], Optional[str]]:
    title = data.get("title")
    if isinstance(title, str):
        title = title.strip() or None
    else:
        title = None
    ts: Optional[int] = None
    for key in ("photoTakenTime", "creationTime"):
        block = data.get(key)
        if isinstance(block, dict) and "timestamp" in block:
            try:
                ts = int(str(block["timestamp"]))
                break
            except (TypeError, ValueError):
                continue
    return ts, title


def capture_instant(
    entry: FileEntry,
    sidecar: Optional[FileEntry],
    folder_year: Optional[int],
    tz: ZoneInfo,
) -> tuple[Optional[datetime], str]:
    """Return local datetime for filtering and a reason tag for undated reporting."""
    if sidecar:
        try:
            raw = read_entry_bytes(sidecar)
            data = json.loads(raw.decode("utf-8"))
            ts, _ = parse_json_metadata(data)
            if ts is not None:
                return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(tz), "photoTakenTime"
            block = data.get("creationTime")
            if isinstance(block, dict) and "timestamp" in block:
                ts = int(str(block["timestamp"]))
                return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(tz), "creationTime"
        except (json.JSONDecodeError, UnicodeDecodeError, OSError, ValueError):
            pass
    if folder_year is not None:
        return datetime(folder_year, 1, 1, tzinfo=tz), "folder_year"
    if entry.mtime is not None:
        return datetime.fromtimestamp(entry.mtime, tz=tz), "mtime"
    return None, "none"


def matches_filter(
    when: Optional[datetime], filter_mode: Optional[str], filter_value
) -> bool:
    if filter_mode is None:
        return True
    if when is None:
        return False
    if filter_mode == "year":
        return when.year == filter_value
    if filter_mode == "month":
        year, month = filter_value
        return when.year == year and when.month == month
    if filter_mode == "date":
        return when.date() == filter_value
    return False


def output_basename(media: FileEntry, sidecar: Optional[FileEntry]) -> str:
    disk = media.name
    if is_edited_media_name(disk) or not sidecar:
        return disk
    try:
        data = json.loads(read_entry_bytes(sidecar).decode("utf-8"))
        _, title = parse_json_metadata(data)
        if not title or title == disk:
            return disk
        title_path = Path(title)
        disk_suffix = Path(disk).suffix.lower()
        if title_path.suffix.lower() != disk_suffix:
            return disk
        if len(disk) >= len(title):
            return disk
        safe = title.replace("/", "_").replace("\\", "_")
        return safe
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        pass
    return disk


def safe_output_path(output_dir: Path, when: Optional[datetime], basename: str) -> Path:
    if when is None:
        return output_dir / "undated" / basename
    return output_dir / f"{when.year:04d}" / f"{when.month:02d}" / basename


def unique_path(dest: Path) -> Path:
    if not dest.exists():
        return dest
    stem, suffix = dest.stem, dest.suffix
    for n in range(1, 10_000):
        candidate = dest.with_name(f"{stem}({n}){suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"too many collisions for {dest}")


def copy_entry(entry: FileEntry, dest: Path, dry_run: bool) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dry_run:
        return
    if entry.in_zip:
        with zipfile.ZipFile(entry.source_path, "r") as zf, zf.open(
            entry.rel_path, "r"
        ) as src, open(dest, "wb") as out:
            shutil.copyfileobj(src, out)
    else:
        shutil.copy2(entry.source_path, dest)


def sidecar_dest_name(sidecar: FileEntry) -> str:
    return sidecar.name


def parse_month(value: str) -> tuple[int, int]:
    m = re.fullmatch(r"(\d{4})-(\d{2})", value)
    if not m:
        raise argparse.ArgumentTypeError("month must be YYYY-MM")
    year, month = int(m.group(1)), int(m.group(2))
    if month < 1 or month > 12:
        raise argparse.ArgumentTypeError("month must be 01-12")
    return year, month


def parse_date(value: str):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise argparse.ArgumentTypeError("date must be YYYY-MM-DD") from exc


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Filter and copy Google Photos Takeout exports by date."
    )
    parser.add_argument(
        "--input",
        required=True,
        type=Path,
        help="Takeout zip, folder of zip parts, or extracted Takeout folder",
    )
    parser.add_argument("--output", type=Path, default=Path("downloaded_photos"))
    parser.add_argument("--year", type=int, help="Copy only this calendar year")
    parser.add_argument("--month", type=parse_month, help="Copy only YYYY-MM")
    parser.add_argument("--date", type=parse_date, help="Copy only YYYY-MM-DD")
    parser.add_argument(
        "--tz",
        default=None,
        help="IANA timezone for month/day filters (default: local)",
    )
    parser.add_argument(
        "--keep-albums",
        action="store_true",
        help="Also copy album folders (default: year folders only)",
    )
    parser.add_argument(
        "--include-edited",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Include Google-edited duplicates (default: on)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List matches without copying",
    )
    args = parser.parse_args(argv)
    filters = sum(1 for f in (args.year, args.month, args.date) if f is not None)
    if filters > 1:
        parser.error("use only one of --year, --month, or --date")
    if args.tz:
        try:
            args.tzinfo = ZoneInfo(args.tz)
        except Exception as exc:
            parser.error(f"invalid --tz: {exc}")
    else:
        args.tzinfo = datetime.now().astimezone().tzinfo or ZoneInfo("UTC")
    if args.year is not None:
        args.filter_mode = "year"
        args.filter_value = args.year
    elif args.month is not None:
        args.filter_mode = "month"
        args.filter_value = args.month
    elif args.date is not None:
        args.filter_mode = "date"
        args.filter_value = args.date
    else:
        args.filter_mode = None
        args.filter_value = None
    return args


def run(args: argparse.Namespace) -> CopyReport:
    zips, folder_root = discover_inputs(args.input)
    if not zips and folder_root is None:
        raise SystemExit(f"No zip files or folder tree under {args.input}")

    by_dir = build_index(zips, folder_root)
    report = CopyReport()
    sidecar_cache: dict[str, Optional[FileEntry]] = {}

    all_media: list[FileEntry] = []
    for parent, files in by_dir.items():
        for entry in files.values():
            if not is_media_name(entry.name):
                continue
            if not google_photos_subpath(entry.rel_path):
                continue
            kind, _ = folder_context(entry.rel_path)
            if kind == "album" and not args.keep_albums:
                report.skipped_album += 1
                continue
            if kind == "other":
                continue
            all_media.append(entry)

    for media in sorted(all_media, key=lambda e: e.rel_path):
        if not args.include_edited and is_edited_media_name(media.name):
            report.skipped_edited += 1
            continue

        parent = media.parent_rel
        dir_index = by_dir.get(parent, {})
        sidecar = sidecar_for_media(media, dir_index, sidecar_cache)
        _, folder_year = folder_context(media.rel_path)
        when, date_source = capture_instant(media, sidecar, folder_year, args.tzinfo)

        if args.filter_mode is not None and when is None:
            report.undated.append(f"{media.rel_path} (no date; filter active)")
            base = output_basename(media, sidecar)
            dest_media = unique_path(safe_output_path(args.output, None, base))
            if args.dry_run:
                print(f"[undated] {media.rel_path} -> {dest_media}")
                report.dry_run_listed += 1
            else:
                copy_entry(media, dest_media, dry_run=False)
                report.copied += 1
                if sidecar:
                    copy_entry(
                        sidecar,
                        unique_path(
                            dest_media.parent
                            / sidecar_dest_name(sidecar)
                        ),
                        dry_run=False,
                    )
            continue

        if not matches_filter(when, args.filter_mode, args.filter_value):
            report.skipped_filter += 1
            continue

        base = output_basename(media, sidecar)
        dest_media = unique_path(safe_output_path(args.output, when, base))
        label = when.strftime("%Y-%m-%d") if when else "undated"
        if args.dry_run:
            print(f"[{label}] {media.rel_path} -> {dest_media}")
            if sidecar:
                print(f"  sidecar: {sidecar.rel_path}")
            report.dry_run_listed += 1
            continue

        copy_entry(media, dest_media, dry_run=False)
        report.copied += 1
        if sidecar:
            sc_dest = dest_media.parent / sidecar_dest_name(sidecar)
            copy_entry(sidecar, unique_path(sc_dest), dry_run=False)

    return report


def main() -> None:
    args = parse_args()
    report = run(args)
    print(
        f"\nSummary: copied={report.copied} "
        f"skipped_filter={report.skipped_filter} "
        f"skipped_album={report.skipped_album} "
        f"skipped_edited={report.skipped_edited}"
        + (f" dry_run_listed={report.dry_run_listed}" if args.dry_run else ""),
        file=sys.stderr,
    )
    if report.undated:
        print("\nUndated (filter active):", file=sys.stderr)
        for line in report.undated:
            print(f"  {line}", file=sys.stderr)


if __name__ == "__main__":
    main()
"""Fixture tests for takeout_download.py (Takeout quirks, filters, verify)."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path
import sys
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import takeout_download as td  # noqa: E402

YEAR_DIR = "Takeout/Google Photos/Photos from 2024"
ALBUM_DIR = "Takeout/Google Photos/Summer Trip"


def _ts(year: int, month: int, day: int, hour: int = 12) -> int:
    return int(
        datetime(year, month, day, hour, 0, 0, tzinfo=timezone.utc).timestamp()
    )


def _sidecar_bytes(title: str, taken_ts: int) -> bytes:
    payload = {
        "title": title,
        "photoTakenTime": {"timestamp": str(taken_ts), "formatted": "unused"},
    }
    return json.dumps(payload).encode("utf-8")


def _write_folder(root: Path, rel_path: str, data: bytes) -> None:
    dest = root / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)


def _make_zip(zip_path: Path, members: dict[str, bytes]) -> None:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)


def _run_takeout(
    input_path: Path,
    output_path: Path,
    *,
    year: int | None = None,
    month: str | None = None,
    date: str | None = None,
    keep_albums: bool = False,
    dry_run: bool = False,
) -> td.CopyReport:
    argv = ["--input", str(input_path), "--output", str(output_path), "--tz", "UTC"]
    if year is not None:
        argv.extend(["--year", str(year)])
    if month is not None:
        argv.extend(["--month", month])
    if date is not None:
        argv.extend(["--date", date])
    if keep_albums:
        argv.append("--keep-albums")
    if dry_run:
        argv.append("--dry-run")
    args = td.parse_args(argv)
    return td.run(args)


class TakeoutFixtureTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.mkdtemp(prefix="takeout_test_")
        self.root = Path(self._tmp)

    def tearDown(self) -> None:
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_split_zip_pairs_json_from_second_part(self) -> None:
        """Media in zip part 1, sidecar in zip part 2 (same virtual folder)."""
        img = b"\xff\xd8\xff\xd8split-zip-image"
        meta = _sidecar_bytes("split.jpg", _ts(2024, 6, 15))
        zdir = self.root / "parts"
        zdir.mkdir()
        _make_zip(
            zdir / "takeout-001.zip",
            {f"{YEAR_DIR}/split.jpg": img},
        )
        _make_zip(
            zdir / "takeout-002.zip",
            {f"{YEAR_DIR}/split.jpg.json": meta},
        )
        out = self.root / "out"
        report = _run_takeout(zdir, out, date="2024-06-15")
        self.assertEqual(report.copied, 2)
        self.assertEqual(report.verify_failed, 0)
        self.assertTrue((out / "2024/06/split.jpg").is_file())
        manifest = (out / "manifest.csv").read_text(encoding="utf-8")
        self.assertIn("verified", manifest)
        media_lines = [
            line for line in manifest.splitlines() if line.endswith(",yes,verified")
        ]
        self.assertEqual(len(media_lines), 1)

    def test_truncated_51_char_supplemental_sidecar(self) -> None:
        """Long basename uses truncated supplemental-metadata JSON (51 chars)."""
        # Disk name shortened; sidecar is prefix-truncated supplemental file.
        media_name = "IMG_9012.JPG"
        long_base = f"{media_name}.supplemental-metadata"
        truncated = td.fit_sidecar_base(long_base)
        self.assertLessEqual(len(truncated), 51)
        taken = _ts(2024, 6, 15)
        folder = self.root / "extracted"
        _write_folder(folder, f"{YEAR_DIR}/{media_name}", b"\xff\xd8trunc51")
        _write_folder(folder, f"{YEAR_DIR}/{truncated}", _sidecar_bytes(media_name, taken))
        out = self.root / "out"
        report = _run_takeout(folder, out, date="2024-06-15")
        self.assertEqual(report.copied, 2)
        rows = [r for r in report.manifest_rows if r.is_media]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].sidecar_found, "yes")

    def test_duplicate_counter_sidecar_bracket_placement(self) -> None:
        """IMG_3479(1).JPG pairs with IMG_3479.JPG(1).json."""
        media = "IMG_3479(1).JPG"
        sidecar = "IMG_3479.JPG(1).json"
        taken = _ts(2024, 6, 15)
        folder = self.root / "extracted"
        _write_folder(folder, f"{YEAR_DIR}/{media}", b"\xff\xd8dup1")
        _write_folder(
            folder, f"{YEAR_DIR}/{sidecar}", _sidecar_bytes(media, taken)
        )
        out = self.root / "out"
        report = _run_takeout(folder, out, date="2024-06-15")
        self.assertEqual(report.copied, 2)
        media_rows = [r for r in report.manifest_rows if r.is_media]
        self.assertEqual(media_rows[0].sidecar_found, "yes")

    def test_edited_copy_inherits_original_sidecar(self) -> None:
        """Edited -edited file has no JSON; reuse original's sidecar."""
        taken = _ts(2024, 6, 15)
        folder = self.root / "extracted"
        _write_folder(folder, f"{YEAR_DIR}/portrait.jpg", b"\xff\xd8orig")
        _write_folder(
            folder,
            f"{YEAR_DIR}/portrait.jpg.json",
            _sidecar_bytes("portrait.jpg", taken),
        )
        _write_folder(folder, f"{YEAR_DIR}/portrait-edited.jpg", b"\xff\xd8edit")
        out = self.root / "out"
        report = _run_takeout(folder, out, date="2024-06-15")
        self.assertEqual(report.copied, 4)
        edited_rows = [
            r
            for r in report.manifest_rows
            if r.is_media and "edited" in r.local_path
        ]
        self.assertEqual(len(edited_rows), 1)
        self.assertEqual(edited_rows[0].sidecar_found, "yes")
        self.assertEqual(edited_rows[0].capture_date, "2024-06-15")

    def test_live_photo_video_reuses_still_sidecar(self) -> None:
        """Motion/live .mp4 without JSON pairs still in same folder."""
        taken = _ts(2024, 6, 15)
        folder = self.root / "extracted"
        _write_folder(folder, f"{YEAR_DIR}/LIVE_0001.jpg", b"\xff\xd8still")
        _write_folder(
            folder,
            f"{YEAR_DIR}/LIVE_0001.jpg.json",
            _sidecar_bytes("LIVE_0001.jpg", taken),
        )
        _write_folder(folder, f"{YEAR_DIR}/LIVE_0001.mp4", b"\x00\x00\x00\x18ftyp")
        out = self.root / "out"
        report = _run_takeout(folder, out, date="2024-06-15")
        video_rows = [
            r for r in report.manifest_rows if r.is_media and r.local_path.endswith(".mp4")
        ]
        self.assertEqual(len(video_rows), 1)
        self.assertEqual(video_rows[0].sidecar_found, "yes")
        self.assertEqual(report.copied, 4)

    def test_album_folder_skipped_by_default(self) -> None:
        """Duplicate in album folder skipped when --keep-albums is off."""
        taken = _ts(2024, 6, 15)
        folder = self.root / "extracted"
        _write_folder(folder, f"{YEAR_DIR}/albumdup.jpg", b"\xff\xd8year")
        _write_folder(
            folder,
            f"{YEAR_DIR}/albumdup.jpg.json",
            _sidecar_bytes("albumdup.jpg", taken),
        )
        _write_folder(folder, f"{ALBUM_DIR}/albumdup.jpg", b"\xff\xd8album")
        out = self.root / "out"
        report = _run_takeout(folder, out, year=2024)
        self.assertEqual(report.skipped_album, 1)
        self.assertEqual(report.copied, 2)
        manifest = (out / "manifest.csv").read_text(encoding="utf-8")
        self.assertNotIn("Summer Trip", manifest)
        media_verified = [
            r for r in report.manifest_rows if r.is_media and r.status == "verified"
        ]
        self.assertEqual(len(media_verified), 1)

    def test_year_month_date_filters(self) -> None:
        folder = self.root / "extracted"
        june15 = _ts(2024, 6, 15)
        march01 = _ts(2024, 3, 1)
        dec2023 = _ts(2023, 12, 31)
        fixtures = [
            ("june15.jpg", june15),
            ("march01.jpg", march01),
            ("dec2023.jpg", dec2023),
        ]
        for name, taken in fixtures:
            _write_folder(folder, f"{YEAR_DIR}/{name}", b"\xff\xd8" + name[:4].encode())
            _write_folder(
                folder,
                f"{YEAR_DIR}/{name}.json",
                _sidecar_bytes(name, taken),
            )

        out_year = self.root / "out_year"
        r_year = _run_takeout(folder, out_year, year=2024)
        year_media = [r for r in r_year.manifest_rows if r.is_media]
        self.assertEqual(len(year_media), 2)
        self.assertGreater(r_year.skipped_filter, 0)

        out_month = self.root / "out_month"
        r_month = _run_takeout(folder, out_month, month="2024-06")
        month_media = [r for r in r_month.manifest_rows if r.is_media]
        self.assertEqual(len(month_media), 1)
        self.assertIn("june15", month_media[0].local_path)

        out_date = self.root / "out_date"
        r_date = _run_takeout(folder, out_date, date="2024-06-15")
        date_media = [r for r in r_date.manifest_rows if r.is_media]
        self.assertEqual(len(date_media), 1)
        self.assertIn("june15", date_media[0].local_path)

    def test_checksum_failure_not_on_delete_checklist(self) -> None:
        """Wrong recorded size fails verification and excludes delete checklist."""
        folder = self.root / "extracted"
        data = b"\xff\xd8checksum-fail-payload"
        rel = f"{YEAR_DIR}/badsize.jpg"
        _write_folder(folder, rel, data)
        _write_folder(
            folder,
            f"{YEAR_DIR}/badsize.jpg.json",
            _sidecar_bytes("badsize.jpg", _ts(2024, 6, 15)),
        )
        real = folder / rel
        entry = td.FileEntry(
            rel_path=rel,
            source_path=real,
            in_zip=False,
            size=len(data) + 99,
            mtime=real.stat().st_mtime,
        )
        out_root = self.root / "out_unit"
        out_root.mkdir()
        dest = out_root / "2024/06/badsize.jpg"
        row = td.verified_copy(
            entry,
            dest,
            out_root,
            capture_date="2024-06-15",
            title="badsize.jpg",
            sidecar_found="yes",
            is_media=True,
            sort_date="2024-06-15",
        )
        self.assertEqual(row.status, "failed:source_size_mismatch")

        ok_row = td.ManifestRow(
            capture_date="2024-06-15",
            original_title="ok.jpg",
            local_path="2024/06/ok.jpg",
            byte_size=10,
            sha256="abc",
            sidecar_found="yes",
            status="verified",
            is_media=True,
            sort_date="2024-06-15",
        )
        checklist_path = out_root / "delete-checklist.txt"
        td.write_delete_checklist(checklist_path, [row, ok_row])
        text = checklist_path.read_text(encoding="utf-8")
        self.assertIn("ok.jpg", text)
        self.assertNotIn("badsize.jpg", text)

    def test_zip_crc_failure_status(self) -> None:
        """Zip CRC mismatch on read surfaces failed:zip_crc."""
        entry = td.FileEntry(
            rel_path=f"{YEAR_DIR}/crc.jpg",
            source_path=self.root / "any.zip",
            in_zip=True,
            size=10,
        )
        out_root = self.root / "out_crc"
        out_root.mkdir()
        with mock.patch.object(
            td, "read_source_bytes", side_effect=zipfile.BadZipFile()
        ):
            row = td.verified_copy(
                entry,
                out_root / "crc.jpg",
                out_root,
                capture_date="",
                title="crc.jpg",
                sidecar_found="no",
                is_media=True,
                sort_date="undated",
            )
        self.assertEqual(row.status, "failed:zip_crc")


if __name__ == "__main__":
    unittest.main()
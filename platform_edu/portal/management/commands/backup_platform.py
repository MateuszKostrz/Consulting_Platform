"""Backup consulting database (pg_dump) and/or local media directory."""

from __future__ import annotations

import os
import shutil
import subprocess
import tarfile
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


def _backup_dir() -> Path:
    return Path(settings.BASE_DIR) / "data" / "backups"


def _find_pg_dump() -> str:
    candidates = [
        "/opt/homebrew/opt/postgresql@15/bin/pg_dump",
        "/usr/local/opt/postgresql@15/bin/pg_dump",
        shutil.which("pg_dump") or "",
    ]
    for path in candidates:
        if path and Path(path).is_file():
            return path
    raise CommandError("pg_dump not found. Install PostgreSQL client (e.g. brew install postgresql@15).")


class Command(BaseCommand):
    help = "Write pg_dump and/or media tarball under platform_edu/data/backups/."

    def add_arguments(self, parser):
        parser.add_argument(
            "--db-only",
            action="store_true",
            help="Only dump the database.",
        )
        parser.add_argument(
            "--media-only",
            action="store_true",
            help="Only archive platform_edu/media/.",
        )

    def handle(self, *args, **options):
        if options["db_only"] and options["media_only"]:
            raise CommandError("Use at most one of --db-only or --media-only.")

        do_db = not options["media_only"]
        do_media = not options["db_only"]

        backup_dir = _backup_dir()
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        written: list[Path] = []

        if do_db:
            written.append(self._dump_db(backup_dir, stamp))
        if do_media:
            written.append(self._archive_media(backup_dir, stamp))

        for path in written:
            size = path.stat().st_size
            self.stdout.write(
                self.style.SUCCESS(f"{path} ({size:,} bytes, {size / (1024 * 1024):.2f} MiB)")
            )

    def _dump_db(self, backup_dir: Path, stamp: str) -> Path:
        db = settings.DATABASES["default"]
        if db["ENGINE"] != "django.db.backends.postgresql":
            raise CommandError("backup_platform --db-only supports PostgreSQL default database only.")

        host = db.get("HOST") or "localhost"
        user = db.get("USER") or ""
        password = db.get("PASSWORD") or ""
        name = db["NAME"]
        if not user or not name:
            raise CommandError("Database USER/NAME not configured.")

        out = backup_dir / f"consulting_{stamp}.dump"
        pg_dump = _find_pg_dump()
        env = {**os.environ, "PGPASSWORD": password}
        port = db.get("PORT") or ""
        cmd = [pg_dump, "-h", host, "-U", user, "-d", name, "-Fc", "-f", str(out)]
        if port:
            cmd[3:3] = ["-p", str(port)]

        result = subprocess.run(cmd, env=env, capture_output=True, text=True)
        if result.returncode != 0:
            raise CommandError(result.stderr.strip() or "pg_dump failed")
        return out

    def _archive_media(self, backup_dir: Path, stamp: str) -> Path:
        media_root = Path(settings.MEDIA_ROOT)
        if not media_root.is_dir():
            raise CommandError(f"MEDIA_ROOT does not exist: {media_root}")

        out = backup_dir / f"media_{stamp}.tar.gz"
        with tarfile.open(out, "w:gz") as tar:
            tar.add(media_root, arcname="media")
        return out
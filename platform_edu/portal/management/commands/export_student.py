from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from portal.student_snapshot import (
    StudentSnapshotError,
    default_export_path,
    export_student,
    resolve_student,
)


class Command(BaseCommand):
    help = 'Export one student (database rows + media files) to a .zip snapshot.'

    def add_arguments(self, parser):
        parser.add_argument(
            'student',
            help='Platform user id or student email.',
        )
        parser.add_argument(
            '-o',
            '--output',
            type=Path,
            default=None,
            help='Output .zip path (default: data/student_exports/<email>_<timestamp>.zip).',
        )

    def handle(self, *args, **options):
        try:
            student = resolve_student(options['student'])
        except StudentSnapshotError as exc:
            raise CommandError(str(exc)) from exc

        out = options['output'] or default_export_path(student)
        try:
            path = export_student(student, out)
        except StudentSnapshotError as exc:
            raise CommandError(str(exc)) from exc

        import json
        import zipfile

        size = path.stat().st_size
        self.stdout.write(
            self.style.SUCCESS(
                f'Exported {student.email} -> {path} ({size:,} bytes, {size / (1024 * 1024):.2f} MiB)'
            )
        )
        with zipfile.ZipFile(path, 'r') as zf:
            manifest = json.loads(zf.read('manifest.json').decode('utf-8'))
        packed = manifest.get('media_files_packed', 0)
        missing = manifest.get('media_files_missing_on_disk', 0)
        self.stdout.write(f'Media files packed: {packed}')
        if missing:
            self.stdout.write(
                self.style.WARNING(
                    f'{missing} file path(s) in the database were not found under MEDIA_ROOT '
                    f'({manifest.get("media_root", "")}). Run export on the server that holds the files, '
                    'or copy production media/ here first.'
                )
            )
            for rel in manifest.get('missing_media_paths', [])[:8]:
                self.stdout.write(f'  missing: {rel}')
            extra = missing - min(missing, 8)
            if extra > 0:
                self.stdout.write(f'  ... and {extra} more (see manifest.json in the zip)')
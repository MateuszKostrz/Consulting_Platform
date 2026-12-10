from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from portal.student_snapshot import StudentSnapshotError, import_student


class Command(BaseCommand):
    help = 'Import a student from an export_student .zip (optionally replacing same email).'

    def add_arguments(self, parser):
        parser.add_argument('zip_path', type=Path, help='Path to snapshot .zip.')
        parser.add_argument(
            '--replace',
            action='store_true',
            help='Delete existing student with the same email before import.',
        )

    def handle(self, *args, **options):
        zip_path: Path = options['zip_path']
        if not zip_path.is_file():
            raise CommandError(f'File not found: {zip_path}')

        try:
            student = import_student(zip_path, replace=options['replace'])
        except StudentSnapshotError as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(
            self.style.SUCCESS(
                f'Imported student id={student.pk} email={student.email} '
                f'({student.first_name} {student.last_name}).'
            )
        )
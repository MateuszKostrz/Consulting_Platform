"""Export / import one student (DB rows + media files) for restore on production."""

from __future__ import annotations

import json
import re
import shutil
import zipfile
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import UUID

from django.apps import apps
from django.conf import settings
from django.contrib.auth.models import User
from django.db import models, transaction
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from .models import (
    AcademicActivityEntry,
    AcademicProfile,
    ApplicationLogistics,
    ApplicationLogisticsPortal,
    Deadline,
    DiagnosticStage,
    DocumentTrackerCell,
    DocumentTrackerColumn,
    DocumentTrackerRow,
    InterviewPreparation,
    InterviewPrepSession,
    Offer,
    Offers,
    PersonalProfile,
    PlatformUser,
    PortfolioDesign,
    PortfolioDesignElement,
    ProfileNarrative,
    ReferenceContact,
    ResultDocument,
    Results,
    StrategicApplication,
    StudentDocument,
    StudentSectionAccess,
    StudentTodo,
    TaskTrackerCell,
    TaskTrackerColumn,
    TaskTrackerRow,
    UniversityChoice,
)

SNAPSHOT_VERSION = 1

_import_active = False


def snapshot_import_active() -> bool:
    return _import_active


class _SnapshotImportGuard:
    def __enter__(self):
        global _import_active
        _import_active = True

    def __exit__(self, exc_type, exc, tb):
        global _import_active
        _import_active = False
        return False

IMPORT_MODEL_ORDER = [
    'auth.user',
    'portal.platformuser',
    'portal.personalprofile',
    'portal.academicprofile',
    'portal.academicactivityentry',
    'portal.referencecontact',
    'portal.diagnosticstage',
    'portal.portfoliodesign',
    'portal.strategicapplication',
    'portal.profilenarrative',
    'portal.applicationlogistics',
    'portal.interviewpreparation',
    'portal.offers',
    'portal.results',
    'portal.universitychoice',
    'portal.portfoliodesignelement',
    'portal.applicationlogisticsportal',
    'portal.interviewprepsession',
    'portal.offer',
    'portal.resultdocument',
    'portal.studentsectionaccess',
    'portal.tasktrackerrow',
    'portal.tasktrackercell',
    'portal.documenttrackerrow',
    'portal.documenttrackercell',
    'portal.deadline',
    'portal.studenttodo',
    'portal.studentdocument',
]


class StudentSnapshotError(Exception):
    pass


def resolve_student(identifier: str) -> PlatformUser:
    ident = identifier.strip()
    if ident.isdigit():
        student = PlatformUser.objects.filter(pk=int(ident), role=PlatformUser.Role.STUDENT).first()
        if student:
            return student
    student = PlatformUser.objects.filter(email__iexact=ident, role=PlatformUser.Role.STUDENT).first()
    if student:
        return student
    raise StudentSnapshotError(f'Student not found for id/email: {identifier!r}')


def _safe_email_slug(email: str) -> str:
    slug = re.sub(r'[^a-zA-Z0-9._-]+', '_', email.strip().lower())
    return slug or 'student'


def default_export_path(student: PlatformUser) -> Path:
    root = Path(settings.BASE_DIR) / 'data' / 'student_exports'
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    return root / f'{_safe_email_slug(student.email)}_{stamp}.zip'


def _media_root() -> Path:
    return Path(settings.MEDIA_ROOT)


def _export_fk(instance: models.Model, field: models.ForeignKey) -> dict[str, Any] | None:
    related = getattr(instance, field.name)
    if related is None:
        return None
    related_model = field.related_model
    if related_model is TaskTrackerColumn:
        return {
            'type': 'task_tracker_column',
            'name': related.name,
            'sort_order': related.sort_order,
        }
    if related_model is DocumentTrackerColumn:
        return {
            'type': 'document_tracker_column',
            'name': related.name,
            'sort_order': related.sort_order,
        }
    if related_model is PlatformUser and field.name in {'created_by', 'uploaded_by'}:
        return {'type': 'platform_user_email', 'email': related.email}
    return {'type': 'model', 'model': related_model._meta.label_lower, 'pk': related.pk}


def _primitive_for_export(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        if isinstance(value, datetime) and timezone.is_aware(value):
            return value.isoformat()
        if isinstance(value, datetime):
            return value.isoformat()
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (dict, list, str, int, float, bool)):
        return value
    return str(value)


def _record_for_instance(instance: models.Model, media_paths: set[str]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for field in instance._meta.fields:
        if field.auto_created and not field.concrete:
            continue
        name = field.name
        if isinstance(field, models.ForeignKey):
            fields[name] = _export_fk(instance, field)
            continue
        raw = getattr(instance, name)
        if isinstance(field, (models.FileField, models.ImageField)):
            path = raw.name if raw else ''
            fields[name] = path or None
            if path:
                media_paths.add(path)
            continue
        fields[name] = _primitive_for_export(raw)

    return {
        'model': instance._meta.label_lower,
        'pk': instance.pk,
        'fields': fields,
    }


def _collect_instances(student: PlatformUser) -> list[models.Model]:
    profile = PersonalProfile.objects.filter(platform_user=student).first()
    academic = AcademicProfile.objects.filter(personal_profile=profile).first() if profile else None

    ordered: list[models.Model] = [student.user, student]
    if profile:
        ordered.append(profile)
    if academic:
        ordered.extend(academic.activity_entries.all())
        ordered.extend(academic.reference_contacts.all())
        ordered.append(academic)

    if profile:
        ordered.extend(profile.diagnostic_stages.all())
        for rel in (
            'portfolio_design',
            'strategic_application',
            'profile_narrative',
            'application_logistics',
            'interview_preparation',
            'offers_access',
            'results_access',
        ):
            obj = getattr(profile, rel, None)
            if obj is not None:
                ordered.append(obj)
        ordered.extend(profile.university_choices.all())
        ordered.extend(profile.portfolio_design_elements.all())
        ordered.extend(profile.application_logistics_portals.all())
        ordered.extend(profile.interview_prep_sessions.all())
        ordered.extend(profile.offers.all())
        ordered.extend(profile.result_documents.all())

    access = StudentSectionAccess.objects.filter(platform_user=student).first()
    if access:
        ordered.append(access)

    task_row = TaskTrackerRow.objects.filter(student=student).first()
    if task_row:
        ordered.append(task_row)
        ordered.extend(task_row.cells.select_related('column').all())

    doc_row = DocumentTrackerRow.objects.filter(student=student).first()
    if doc_row:
        ordered.append(doc_row)
        ordered.extend(doc_row.cells.select_related('column').all())

    ordered.extend(Deadline.objects.filter(student=student))
    ordered.extend(StudentTodo.objects.filter(student=student))
    ordered.extend(StudentDocument.objects.filter(student=student))

    # Re-order by IMPORT_MODEL_ORDER for stable import
    order_index = {label: i for i, label in enumerate(IMPORT_MODEL_ORDER)}
    ordered.sort(key=lambda obj: (order_index.get(obj._meta.label_lower, 999), obj.pk))
    return ordered


def export_student(student: PlatformUser, zip_path: Path) -> Path:
    media_paths: set[str] = set()
    instances = _collect_instances(student)
    records = [_record_for_instance(obj, media_paths) for obj in instances]
    manifest = {
        'version': SNAPSHOT_VERSION,
        'exported_at': timezone.now().isoformat(),
        'student_email': student.email,
        'student_name': f'{student.first_name} {student.last_name}'.strip(),
        'platform_user_id': student.pk,
        'record_count': len(records),
        'media_file_count': len(media_paths),
    }

    zip_path.parent.mkdir(parents=True, exist_ok=True)
    media_root = _media_root()
    packed: list[str] = []
    missing: list[str] = []
    for rel_path in sorted(media_paths):
        src = media_root / rel_path
        if src.is_file():
            packed.append(rel_path)
        else:
            missing.append(rel_path)

    manifest['media_files_packed'] = len(packed)
    manifest['media_files_missing_on_disk'] = len(missing)
    manifest['media_root'] = str(media_root.resolve())
    if missing:
        manifest['missing_media_paths'] = missing

    with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('manifest.json', json.dumps(manifest, indent=2, ensure_ascii=False))
        zf.writestr('records.json', json.dumps(records, indent=2, ensure_ascii=False))
        for rel_path in packed:
            zf.write(media_root / rel_path, f'media/{rel_path}')
    return zip_path


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = parse_datetime(value)
    if parsed and timezone.is_naive(parsed):
        return timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def _resolve_import_fk(
    ref: dict[str, Any] | None,
    id_map: dict[tuple[str, int], int],
) -> int | None:
    if not ref:
        return None
    ref_type = ref.get('type')
    if ref_type == 'task_tracker_column':
        column = TaskTrackerColumn.objects.filter(
            name=ref['name'],
            sort_order=ref['sort_order'],
        ).first()
        if not column:
            column = TaskTrackerColumn.objects.filter(name=ref['name']).order_by('sort_order', 'id').first()
        if not column:
            raise StudentSnapshotError(f'Task tracker column not found: {ref!r}')
        return column.pk
    if ref_type == 'document_tracker_column':
        column = DocumentTrackerColumn.objects.filter(
            name=ref['name'],
            sort_order=ref['sort_order'],
        ).first()
        if not column:
            column = DocumentTrackerColumn.objects.filter(name=ref['name']).order_by('sort_order', 'id').first()
        if not column:
            raise StudentSnapshotError(f'Document tracker column not found: {ref!r}')
        return column.pk
    if ref_type == 'platform_user_email':
        email = (ref.get('email') or '').strip()
        if not email:
            return None
        admin = PlatformUser.objects.filter(email__iexact=email).first()
        return admin.pk if admin else None
    if ref_type == 'model':
        key = (ref['model'], ref['pk'])
        if key not in id_map:
            raise StudentSnapshotError(f'Missing imported FK target: {key}')
        return id_map[key]
    raise StudentSnapshotError(f'Unknown FK reference: {ref!r}')


def _coerce_field_value(field: models.Field, value: Any) -> Any:
    if value is None:
        return None
    if isinstance(field, models.DateTimeField):
        return _parse_dt(value) if isinstance(value, str) else value
    if isinstance(field, models.DateField):
        if isinstance(value, str):
            return parse_date(value)
        return value
    if isinstance(field, models.JSONField):
        return value
    if isinstance(field, models.DecimalField):
        return Decimal(str(value))
    return value


def _write_media_file(rel_path: str, zf: zipfile.ZipFile) -> None:
    if not rel_path:
        return
    dest = _media_root() / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    arcname = f'media/{rel_path}'
    if arcname not in zf.namelist():
        return
    with zf.open(arcname) as src, dest.open('wb') as out:
        shutil.copyfileobj(src, out)


def _delete_student_by_email(email: str) -> None:
    student = PlatformUser.objects.filter(email__iexact=email, role=PlatformUser.Role.STUDENT).first()
    if not student:
        return
    user = student.user
    user.delete()


@transaction.atomic
def import_student(zip_path: Path, *, replace: bool = False) -> PlatformUser:
    with zipfile.ZipFile(zip_path, 'r') as zf:
        manifest = json.loads(zf.read('manifest.json').decode('utf-8'))
        if manifest.get('version') != SNAPSHOT_VERSION:
            raise StudentSnapshotError(
                f'Unsupported snapshot version {manifest.get("version")!r} (expected {SNAPSHOT_VERSION}).'
            )
        records = json.loads(zf.read('records.json').decode('utf-8'))
        email = (manifest.get('student_email') or '').strip()
        if not email:
            raise StudentSnapshotError('Snapshot manifest missing student_email.')

        if PlatformUser.objects.filter(email__iexact=email, role=PlatformUser.Role.STUDENT).exists():
            if not replace:
                raise StudentSnapshotError(
                    f'Student already exists ({email}). Re-run with --replace to remove them and import.'
                )
            _delete_student_by_email(email)

        id_map: dict[tuple[str, int], int] = {}
        label_to_order = {label: i for i, label in enumerate(IMPORT_MODEL_ORDER)}
        records.sort(key=lambda rec: (label_to_order.get(rec['model'], 999), rec['pk']))

        student: PlatformUser | None = None
        with _SnapshotImportGuard():
            for record in records:
                model_label = record['model']
                old_pk = record['pk']
                field_data = record['fields']
                model = apps.get_model(model_label)

                kwargs: dict[str, Any] = {}
                file_fields: dict[str, str] = {}
                for field in model._meta.fields:
                    if field.auto_created and not field.concrete:
                        continue
                    name = field.name
                    if name not in field_data:
                        continue
                    if isinstance(field, models.ForeignKey):
                        kwargs[f'{name}_id'] = _resolve_import_fk(field_data[name], id_map)
                        continue
                    if isinstance(field, (models.FileField, models.ImageField)):
                        path = field_data.get(name) or ''
                        if path:
                            file_fields[name] = path
                            kwargs[name] = path
                        else:
                            kwargs[name] = ''
                        continue
                    if field.primary_key:
                        continue
                    kwargs[name] = _coerce_field_value(field, field_data[name])

                obj = model.objects.create(**kwargs)
                id_map[(model_label, old_pk)] = obj.pk
                for rel_path in file_fields.values():
                    _write_media_file(rel_path, zf)
                if model_label == 'portal.platformuser':
                    student = obj

        if not student:
            raise StudentSnapshotError('Import finished without creating a PlatformUser.')

    return student
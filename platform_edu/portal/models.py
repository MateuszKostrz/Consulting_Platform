import os
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import models
from django.utils import timezone

from .constants import (
    DEADLINE_TIMEZONE_CHOICES,
    DOCUMENT_TRACKER_STATUS_CHOICES,
    HOME_DOCUMENT_TYPE_CHOICES,
    MAX_PLATFORM_URL_LENGTH,
    RESULT_DOCUMENT_TYPE_CHOICES,
    TASK_TRACKER_STATUS_CHOICES,
)


class PlatformUser(models.Model):
    class Role(models.TextChoices):
        STUDENT = 'student', 'Student'
        PARENT = 'parent', 'Parent'
        ADMIN = 'admin', 'Admin'

    class ApplicationType(models.TextChoices):
        BACHELOR = 'bachelor', 'Bachelor'
        MASTERS = 'masters', 'Masters'
        PHD = 'phd', 'PhD'

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='platform_account',
    )
    first_name = models.CharField(max_length=150, blank=True, default='')
    last_name = models.CharField(max_length=150, blank=True, default='')
    email = models.EmailField(max_length=254, blank=True, default='')
    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.STUDENT,
    )
    application_type = models.CharField(
        max_length=20,
        choices=ApplicationType.choices,
        blank=True,
        default='',
    )
    account_created_at = models.DateTimeField(null=True, blank=True)
    visible_password = models.CharField(
        max_length=128,
        blank=True,
        default='',
        help_text='Last known password, stored for admin reference when the account is created.',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Platform User'
        verbose_name_plural = 'Platform Users'

    def sync_from_user(self):
        if not self.user_id:
            return
        self.first_name = self.user.first_name
        self.last_name = self.user.last_name
        self.email = self.user.email
        if self.account_created_at is None:
            self.account_created_at = self.user.date_joined

    def save(self, *args, **kwargs):
        self.sync_from_user()
        super().save(*args, **kwargs)

    def __str__(self):
        name = f'{self.first_name} {self.last_name}'.strip()
        label = name or self.email or str(self.user_id)
        return f'{label} ({self.get_role_display()})'

    @property
    def is_admin(self):
        return self.role == self.Role.ADMIN

    @property
    def is_student(self):
        return self.role == self.Role.STUDENT

    @property
    def is_parent(self):
        return self.role == self.Role.PARENT

    def get_personal_profile(self):
        if not self.is_student:
            return None
        try:
            return self.personal_profile
        except PersonalProfile.DoesNotExist:
            return None


class PersonalProfile(models.Model):
    """Student personal information. Owned by a student account or a guest session."""

    platform_user = models.OneToOneField(
        PlatformUser,
        on_delete=models.CASCADE,
        related_name='personal_profile',
        null=True,
        blank=True,
        limit_choices_to={'role': PlatformUser.Role.STUDENT},
    )
    session_key = models.CharField(
        max_length=64,
        unique=True,
        null=True,
        blank=True,
        db_index=True,
    )
    address = models.TextField(blank=True, default='')
    personal_email = models.EmailField(max_length=200, blank=True, default='')
    edunade_email = models.EmailField(max_length=200, blank=True, default='')
    phone_number = models.CharField(max_length=30, blank=True, default='')
    parent_first_name = models.CharField(max_length=100, blank=True, default='')
    parent_last_name = models.CharField(max_length=100, blank=True, default='')
    parent_email = models.EmailField(max_length=254, blank=True, default='')
    parent_phone = models.CharField(max_length=30, blank=True, default='')
    parent2_first_name = models.CharField(max_length=100, blank=True, default='')
    parent2_last_name = models.CharField(max_length=100, blank=True, default='')
    parent2_email = models.EmailField(max_length=254, blank=True, default='')
    parent2_phone = models.CharField(max_length=30, blank=True, default='')
    nationality = models.CharField(max_length=100, blank=True, default='')
    passport_number = models.CharField(max_length=50, blank=True, default='')
    school_name = models.CharField(max_length=200, blank=True, default='')
    school_address = models.TextField(blank=True, default='')
    profile_photo = models.ImageField(upload_to='personal/profile_photos/', blank=True, null=True)
    curriculum = models.CharField(max_length=50, blank=True, default='')
    curriculum_other = models.CharField(max_length=200, blank=True, default='')
    graduation_year = models.CharField(max_length=20, blank=True, default='')
    subjects = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Personal Profile'
        verbose_name_plural = 'Personal Profiles'

    def __str__(self):
        if self.platform_user:
            return f'Personal profile ({self.platform_user.email})'
        label = self.personal_email or self.edunade_email or (self.session_key or '')[:8]
        return f'Personal profile ({label})'

    def is_complete(self):
        required = (
            self.address,
            self.personal_email,
            self.edunade_email,
            self.phone_number,
            self.nationality,
            self.passport_number,
            self.school_name,
            self.curriculum,
            self.graduation_year,
            self.subjects,
        )
        return all(value.strip() for value in required)


class AcademicProfile(models.Model):
    personal_profile = models.OneToOneField(
        PersonalProfile,
        on_delete=models.CASCADE,
        related_name='academic_profile',
    )
    predicted_grades = models.TextField(blank=True, default='')
    standardized_tests = models.TextField(blank=True, default='')
    extracurricular_activities = models.TextField(blank=True, default='')
    awards_competitions = models.TextField(blank=True, default='')
    transcripts = models.FileField(upload_to='academic/transcripts/', blank=True, null=True)
    cv_upload = models.FileField(upload_to='academic/cv/', blank=True, null=True)
    personal_statement_upload = models.FileField(
        upload_to='academic/personal_statements/',
        blank=True,
        null=True,
    )
    intended_course_interests = models.TextField(blank=True, default='')
    country_preferences = models.TextField(blank=True, default='')
    primary_course_preference = models.CharField(max_length=200, blank=True, default='')
    secondary_course_preference = models.CharField(max_length=200, blank=True, default='')
    excluded_countries_cities = models.TextField(blank=True, default='')
    budget_expectations = models.CharField(max_length=50, blank=True, default='')
    budget_currency = models.CharField(max_length=3, blank=True, default='USD')
    parent_input = models.TextField(blank=True, default='')
    career_goals = models.TextField(blank=True, default='')
    personal_statement_assessment = models.JSONField(blank=True, default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Academic Profile'
        verbose_name_plural = 'Academic Profiles'

    def __str__(self):
        return f'Academic profile ({self.personal_profile})'


class AcademicActivityEntry(models.Model):
    class Category(models.TextChoices):
        TEST = 'test', 'Standardised Test'
        EXTRACURRICULAR = 'extracurricular', 'Extracurricular Activity'
        AWARD = 'award', 'Award / Competition'

    academic_profile = models.ForeignKey(
        AcademicProfile,
        on_delete=models.CASCADE,
        related_name='activity_entries',
    )
    category = models.CharField(max_length=20, choices=Category.choices)
    sort_order = models.PositiveSmallIntegerField(default=1)
    name = models.CharField(max_length=200, blank=True, default='')
    date = models.CharField(max_length=100, blank=True, default='')
    location = models.CharField(max_length=200, blank=True, default='')
    description = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Academic Activity Entry'
        verbose_name_plural = 'Academic Activity Entries'
        ordering = ['category', 'sort_order']

    def __str__(self):
        label = self.name or self.description or f'Entry {self.sort_order}'
        return f'{self.get_category_display()}: {label}'


class ReferenceContact(models.Model):
    academic_profile = models.ForeignKey(
        AcademicProfile,
        on_delete=models.CASCADE,
        related_name='reference_contacts',
    )
    sort_order = models.PositiveSmallIntegerField(default=1)
    name = models.CharField(max_length=150, blank=True, default='')
    position = models.CharField(max_length=150, blank=True, default='')
    email = models.EmailField(max_length=254, blank=True, default='')
    institution = models.CharField(max_length=200, blank=True, default='')
    phone = models.CharField(max_length=30, blank=True, default='')
    relation_to_student = models.CharField(max_length=150, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Reference Contact'
        verbose_name_plural = 'Reference Contacts'
        ordering = ['sort_order']
        constraints = [
            models.UniqueConstraint(
                fields=['academic_profile', 'sort_order'],
                name='unique_reference_contact_order_per_profile',
            ),
        ]

    def __str__(self):
        label = self.name or self.email or self.institution or f'Contact {self.sort_order}'
        return f'{label} ({self.academic_profile})'


class DiagnosticStage(models.Model):
    class StageKey(models.TextChoices):
        READINESS = 'readiness', 'Readiness & Profile Assessment'
        HOMEWORK = 'homework', 'Profile Self-Assessment (Homework)'
        TEST = 'test', 'Diagnostic Test'
        REPORT = 'report', 'Diagnostics Report'

    personal_profile = models.ForeignKey(
        PersonalProfile,
        on_delete=models.CASCADE,
        related_name='diagnostic_stages',
    )
    stage_key = models.CharField(max_length=32, choices=StageKey.choices)
    sort_order = models.PositiveSmallIntegerField(default=1)
    template_file = models.FileField(
        upload_to='diagnostics/templates/',
        blank=True,
        null=True,
    )
    student_submission = models.FileField(
        upload_to='diagnostics/student/',
        blank=True,
        null=True,
    )
    admin_document = models.FileField(
        upload_to='diagnostics/admin/',
        blank=True,
        null=True,
    )
    student_submitted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Diagnostic Stage'
        verbose_name_plural = 'Diagnostic Stages'
        ordering = ['sort_order', 'stage_key']
        constraints = [
            models.UniqueConstraint(
                fields=['personal_profile', 'stage_key'],
                name='unique_diagnostic_stage_per_profile',
            ),
        ]

    def __str__(self):
        owner = self.personal_profile
        if owner.platform_user:
            label = owner.platform_user.email
        else:
            label = owner.personal_email or owner.edunade_email or owner.pk
        return f'{self.get_stage_key_display()} ({label})'

    @property
    def has_student_submission(self):
        return bool(self.student_submission)

    @property
    def has_report(self):
        return self.stage_key == self.StageKey.REPORT and bool(self.admin_document)


class Deadline(models.Model):
    class Urgency(models.TextChoices):
        URGENT = 'urgent', 'Urgent'
        STANDARD = 'standard', 'Standard'
        RELAXED = 'relaxed', 'Relaxed'

    name = models.CharField(max_length=200)
    due_at = models.DateTimeField()
    timezone = models.CharField(
        max_length=64,
        choices=DEADLINE_TIMEZONE_CHOICES,
        default='Europe/Warsaw',
    )
    urgency = models.CharField(
        max_length=20,
        choices=Urgency.choices,
        default=Urgency.STANDARD,
    )
    student = models.ForeignKey(
        PlatformUser,
        on_delete=models.CASCADE,
        related_name='deadlines',
        limit_choices_to={'role': PlatformUser.Role.STUDENT},
        null=True,
        blank=True,
    )
    created_by = models.ForeignKey(
        PlatformUser,
        on_delete=models.SET_NULL,
        related_name='created_deadlines',
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Deadline'
        verbose_name_plural = 'Deadlines'
        ordering = ['due_at']

    def __str__(self):
        if self.student_id:
            return f'{self.name} ({self.student})'
        return f'{self.name} (Everyone)'

    @property
    def is_for_all_students(self):
        return self.student_id is None

    @property
    def audience_display(self):
        if self.student_id:
            name = f'{self.student.first_name} {self.student.last_name}'.strip()
            return name or self.student.email
        return 'Everyone'

    @property
    def filter_student_key(self):
        if self.student_id:
            return str(self.student_id)
        return 'all'

    @property
    def is_approaching(self):
        return self.due_at <= timezone.now() + timedelta(days=3)

    @property
    def due_at_local(self):
        return self.due_at.astimezone(ZoneInfo(self.timezone))

    @property
    def due_at_local_input(self):
        return self.due_at_local.strftime('%Y-%m-%dT%H:%M')

    @property
    def timezone_display(self):
        return dict(DEADLINE_TIMEZONE_CHOICES).get(self.timezone, self.timezone)


class TaskTrackerColumn(models.Model):
    name = models.CharField(max_length=120)
    sort_order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['sort_order', 'id']
        verbose_name = 'Task tracker column'
        verbose_name_plural = 'Task tracker columns'

    def __str__(self):
        return self.name


class TaskTrackerRow(models.Model):
    student = models.OneToOneField(
        PlatformUser,
        on_delete=models.CASCADE,
        related_name='task_tracker_row',
        limit_choices_to={'role': PlatformUser.Role.STUDENT},
    )
    assignee = models.CharField(max_length=200, blank=True, default='')
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['sort_order', 'id']
        verbose_name = 'Task tracker row'
        verbose_name_plural = 'Task tracker rows'

    def __str__(self):
        return self.student_display

    @property
    def student_display(self):
        name = f'{self.student.first_name} {self.student.last_name}'.strip()
        return name or self.student.email


class TaskTrackerCell(models.Model):
    row = models.ForeignKey(TaskTrackerRow, on_delete=models.CASCADE, related_name='cells')
    column = models.ForeignKey(TaskTrackerColumn, on_delete=models.CASCADE, related_name='cells')
    status = models.CharField(
        max_length=20,
        choices=TASK_TRACKER_STATUS_CHOICES,
        default='not_started',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['row', 'column'], name='unique_task_tracker_cell'),
        ]
        verbose_name = 'Task tracker cell'
        verbose_name_plural = 'Task tracker cells'

    def __str__(self):
        return f'{self.row} · {self.column}: {self.status}'


class DocumentTrackerColumn(models.Model):
    name = models.CharField(max_length=120)
    sort_order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['sort_order', 'id']
        verbose_name = 'Document tracker column'
        verbose_name_plural = 'Document tracker columns'

    def __str__(self):
        return self.name


class DocumentTrackerRow(models.Model):
    student = models.OneToOneField(
        PlatformUser,
        on_delete=models.CASCADE,
        related_name='document_tracker_row',
        limit_choices_to={'role': PlatformUser.Role.STUDENT},
    )
    assignee = models.CharField(max_length=200, blank=True, default='')
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['sort_order', 'id']
        verbose_name = 'Document tracker row'
        verbose_name_plural = 'Document tracker rows'

    def __str__(self):
        return self.student_display

    @property
    def student_display(self):
        name = f'{self.student.first_name} {self.student.last_name}'.strip()
        return name or self.student.email


class DocumentTrackerCell(models.Model):
    row = models.ForeignKey(DocumentTrackerRow, on_delete=models.CASCADE, related_name='cells')
    column = models.ForeignKey(DocumentTrackerColumn, on_delete=models.CASCADE, related_name='cells')
    status = models.CharField(
        max_length=20,
        choices=DOCUMENT_TRACKER_STATUS_CHOICES,
        default='not_sent',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['row', 'column'], name='unique_document_tracker_cell'),
        ]
        verbose_name = 'Document tracker cell'
        verbose_name_plural = 'Document tracker cells'

    def __str__(self):
        return f'{self.row} · {self.column}: {self.status}'


class StudentTodo(models.Model):
    name = models.CharField(max_length=200)
    due_date = models.DateField()
    link = models.URLField(max_length=MAX_PLATFORM_URL_LENGTH, blank=True, default='')
    student = models.ForeignKey(
        PlatformUser,
        on_delete=models.CASCADE,
        related_name='todos',
        limit_choices_to={'role': PlatformUser.Role.STUDENT},
    )
    created_by = models.ForeignKey(
        PlatformUser,
        on_delete=models.SET_NULL,
        related_name='created_todos',
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Student to-do'
        verbose_name_plural = 'Student to-dos'
        ordering = ['due_date', 'name']

    def __str__(self):
        return f'{self.name} ({self.student})'


class StudentDocument(models.Model):
    name = models.CharField(max_length=255, blank=True, default='')
    document_type = models.CharField(max_length=40, choices=HOME_DOCUMENT_TYPE_CHOICES)
    document_file = models.FileField(upload_to='home/documents/', max_length=255)
    student = models.ForeignKey(
        PlatformUser,
        on_delete=models.CASCADE,
        related_name='home_documents',
        limit_choices_to={'role': PlatformUser.Role.STUDENT},
    )
    uploaded_by = models.ForeignKey(
        PlatformUser,
        on_delete=models.SET_NULL,
        related_name='uploaded_home_documents',
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Student document'
        verbose_name_plural = 'Student documents'
        ordering = ['-created_at', 'document_type']

    def __str__(self):
        return f'{self.get_document_type_display()} ({self.student})'

    def display_name(self):
        if self.name:
            return self.name
        if self.document_file:
            from .upload_utils import upload_display_name

            return upload_display_name(self.document_file)
        return ''

    def file_is_available(self):
        if not self.document_file:
            return False
        try:
            return self.document_file.storage.exists(self.document_file.name)
        except Exception:
            return False


class PortfolioDesign(models.Model):
    personal_profile = models.OneToOneField(
        PersonalProfile,
        on_delete=models.CASCADE,
        related_name='portfolio_design',
    )
    google_doc_url = models.URLField(max_length=MAX_PLATFORM_URL_LENGTH, blank=True, default='')
    student_comments = models.TextField(blank=True, default='')
    is_unlocked = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Portfolio Design'
        verbose_name_plural = 'Portfolio Designs'

    def __str__(self):
        owner = self.personal_profile
        if owner.platform_user:
            label = owner.platform_user.email
        else:
            label = owner.personal_email or owner.edunade_email or owner.pk
        status = 'unlocked' if self.is_unlocked else 'locked'
        return f'Portfolio Design ({label}, {status})'


class StrategicApplication(models.Model):
    personal_profile = models.OneToOneField(
        PersonalProfile,
        on_delete=models.CASCADE,
        related_name='strategic_application',
    )
    is_unlocked = models.BooleanField(default=False)
    choices_approved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Strategic Application'
        verbose_name_plural = 'Strategic Applications'

    def __str__(self):
        owner = self.personal_profile
        if owner.platform_user:
            label = owner.platform_user.email
        else:
            label = owner.personal_email or owner.edunade_email or owner.pk
        status = 'unlocked' if self.is_unlocked else 'locked'
        return f'Strategic Application ({label}, {status})'


class UniversityChoice(models.Model):
    class Riskiness(models.TextChoices):
        VERY_RISKY = 'very_risky', 'Very risky'
        RISKY = 'risky', 'Risky'
        REALISTIC = 'realistic', 'Realistic'
        SAFE = 'safe', 'Safe'
        VERY_SAFE = 'very_safe', 'Very safe'

    personal_profile = models.ForeignKey(
        PersonalProfile,
        on_delete=models.CASCADE,
        related_name='university_choices',
    )
    university_name = models.CharField(max_length=200)
    country = models.CharField(max_length=100, blank=True, default='')
    degree = models.CharField(max_length=200)
    comments = models.TextField(blank=True, default='')
    comments_preview_rows = models.PositiveSmallIntegerField(default=4)
    due_date = models.DateField(null=True, blank=True)
    due_time = models.TimeField(null=True, blank=True)
    due_timezone = models.CharField(max_length=64, blank=True, default='')
    riskiness = models.CharField(
        max_length=20,
        choices=Riskiness.choices,
        default=Riskiness.REALISTIC,
    )
    sort_order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'University Choice'
        verbose_name_plural = 'University Choices'
        ordering = ['sort_order', 'id']

    def __str__(self):
        return f'{self.university_name} — {self.degree} ({self.get_riskiness_display()})'


class PortfolioDesignElement(models.Model):
    class RowType(models.TextChoices):
        UNIVERSITY = 'university', 'University'
        ADDITIONAL = 'additional', 'Additional element'

    class StatusColor(models.TextChoices):
        NONE = '', 'None'
        RED = 'red', 'Red'
        YELLOW = 'yellow', 'Yellow'
        GREEN = 'green', 'Green'

    personal_profile = models.ForeignKey(
        PersonalProfile,
        on_delete=models.CASCADE,
        related_name='portfolio_design_elements',
    )
    row_type = models.CharField(
        max_length=20,
        choices=RowType.choices,
        default=RowType.UNIVERSITY,
    )
    title = models.CharField(max_length=200)
    country = models.CharField(max_length=100, blank=True, default='')
    detail = models.CharField(max_length=200, blank=True, default='')
    status_color = models.CharField(
        max_length=10,
        choices=StatusColor.choices,
        blank=True,
        default='',
    )
    comment = models.TextField(blank=True, default='')
    sort_order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Portfolio Design Element'
        verbose_name_plural = 'Portfolio Design Elements'
        ordering = ['sort_order', 'id']

    def __str__(self):
        return f'{self.get_row_type_display()}: {self.title}'


class ProfileNarrative(models.Model):
    personal_profile = models.OneToOneField(
        PersonalProfile,
        on_delete=models.CASCADE,
        related_name='profile_narrative',
    )
    is_unlocked = models.BooleanField(default=False)
    personal_statement_google_doc_url = models.URLField(
        max_length=MAX_PLATFORM_URL_LENGTH, blank=True, default='',
    )
    cv_google_doc_url = models.URLField(max_length=MAX_PLATFORM_URL_LENGTH, blank=True, default='')
    application_essays_google_doc_url = models.URLField(
        max_length=MAX_PLATFORM_URL_LENGTH, blank=True, default='',
    )
    document_links = models.JSONField(blank=True, default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Profile Narrative'
        verbose_name_plural = 'Profile Narratives'

    def __str__(self):
        owner = self.personal_profile
        if owner.platform_user:
            label = owner.platform_user.email
        else:
            label = owner.personal_email or owner.edunade_email or owner.pk
        status = 'unlocked' if self.is_unlocked else 'locked'
        return f'Profile Narrative ({label}, {status})'


class ApplicationLogistics(models.Model):
    personal_profile = models.OneToOneField(
        PersonalProfile,
        on_delete=models.CASCADE,
        related_name='application_logistics',
    )
    is_unlocked = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Application Logistics'
        verbose_name_plural = 'Application Logistics'

    def __str__(self):
        owner = self.personal_profile
        if owner.platform_user:
            label = owner.platform_user.email
        else:
            label = owner.personal_email or owner.edunade_email or owner.pk
        status = 'unlocked' if self.is_unlocked else 'locked'
        return f'Application Logistics ({label}, {status})'


class ApplicationLogisticsPortal(models.Model):
    personal_profile = models.ForeignKey(
        PersonalProfile,
        on_delete=models.CASCADE,
        related_name='application_logistics_portals',
    )
    portal_name = models.CharField(max_length=200)
    portal_link = models.URLField(max_length=MAX_PLATFORM_URL_LENGTH, blank=True, default='')
    username = models.CharField(max_length=200, blank=True, default='')
    password = models.CharField(max_length=200, blank=True, default='')
    comments = models.TextField(blank=True, default='')
    sort_order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Application Logistics Portal'
        verbose_name_plural = 'Application Logistics Portals'
        ordering = ['sort_order', 'id']

    def __str__(self):
        return self.portal_name


class InterviewPreparation(models.Model):
    personal_profile = models.OneToOneField(
        PersonalProfile,
        on_delete=models.CASCADE,
        related_name='interview_preparation',
    )
    is_unlocked = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Interview Preparation'
        verbose_name_plural = 'Interview Preparations'

    def __str__(self):
        owner = self.personal_profile
        if owner.platform_user:
            label = owner.platform_user.email
        else:
            label = owner.personal_email or owner.edunade_email or owner.pk
        status = 'unlocked' if self.is_unlocked else 'locked'
        return f'Interview Preparation ({label}, {status})'


class InterviewPrepSession(models.Model):
    personal_profile = models.ForeignKey(
        PersonalProfile,
        on_delete=models.CASCADE,
        related_name='interview_prep_sessions',
    )
    slot = models.PositiveSmallIntegerField()
    meeting_link = models.URLField(max_length=MAX_PLATFORM_URL_LENGTH, blank=True, default='')
    feedback_file = models.FileField(
        upload_to='interview_prep/feedback/',
        blank=True,
        null=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Interview Prep Session'
        verbose_name_plural = 'Interview Prep Sessions'
        ordering = ['slot']
        constraints = [
            models.UniqueConstraint(
                fields=['personal_profile', 'slot'],
                name='unique_interview_prep_session_per_profile',
            ),
        ]

    def __str__(self):
        return f'Interview prep session {self.slot} ({self.personal_profile})'

    @property
    def has_meeting_link(self):
        return bool(self.meeting_link.strip())

    @property
    def has_feedback(self):
        return bool(self.feedback_file)

    @property
    def feedback_is_pdf(self):
        if not self.feedback_file:
            return False
        return self.feedback_file.name.lower().endswith('.pdf')


class Offers(models.Model):
    personal_profile = models.OneToOneField(
        PersonalProfile,
        on_delete=models.CASCADE,
        related_name='offers_access',
    )
    is_unlocked = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Offers'
        verbose_name_plural = 'Offers'

    def __str__(self):
        owner = self.personal_profile
        if owner.platform_user:
            label = owner.platform_user.email
        else:
            label = owner.personal_email or owner.edunade_email or owner.pk
        status = 'unlocked' if self.is_unlocked else 'locked'
        return f'Offers ({label}, {status})'


class Offer(models.Model):
    personal_profile = models.ForeignKey(
        PersonalProfile,
        on_delete=models.CASCADE,
        related_name='offers',
    )
    university_name = models.CharField(max_length=200)
    degree_name = models.CharField(max_length=200)
    offer_requirements = models.TextField()
    attachment_file = models.FileField(
        upload_to='offers/attachments/',
        blank=True,
        null=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Offer'
        verbose_name_plural = 'Offers'
        ordering = ['university_name', 'degree_name', 'id']

    def __str__(self):
        return f'{self.university_name} — {self.degree_name}'

    @property
    def has_attachment(self):
        return bool(self.attachment_file)

    @property
    def attachment_is_pdf(self):
        if not self.attachment_file:
            return False
        return os.path.splitext(self.attachment_file.name)[1].lower() == '.pdf'


class Results(models.Model):
    personal_profile = models.OneToOneField(
        PersonalProfile,
        on_delete=models.CASCADE,
        related_name='results_access',
    )
    is_unlocked = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Results'
        verbose_name_plural = 'Results'

    def __str__(self):
        owner = self.personal_profile
        if owner.platform_user:
            label = owner.platform_user.email
        else:
            label = owner.personal_email or owner.edunade_email or owner.pk
        status = 'unlocked' if self.is_unlocked else 'locked'
        return f'Results ({label}, {status})'


class ResultDocument(models.Model):
    personal_profile = models.ForeignKey(
        PersonalProfile,
        on_delete=models.CASCADE,
        related_name='result_documents',
    )
    document_type = models.CharField(max_length=50, choices=RESULT_DOCUMENT_TYPE_CHOICES)
    document_file = models.FileField(upload_to='results/documents/', max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Result Document'
        verbose_name_plural = 'Result Documents'
        ordering = ['-created_at', 'id']

    def __str__(self):
        return f'{self.get_document_type_display()} ({self.personal_profile})'


class StudentSectionAccess(models.Model):
    platform_user = models.OneToOneField(
        PlatformUser,
        on_delete=models.CASCADE,
        related_name='section_access',
        limit_choices_to={'role': PlatformUser.Role.STUDENT},
    )
    personal_information = models.BooleanField(null=True, blank=True)
    academic_profile = models.BooleanField(null=True, blank=True)
    self_assessment = models.BooleanField(null=True, blank=True)
    diagnostics = models.BooleanField(null=True, blank=True)
    portfolio_design = models.BooleanField(null=True, blank=True)
    strategic_application = models.BooleanField(null=True, blank=True)
    profile_narrative = models.BooleanField(null=True, blank=True)
    application_logistics = models.BooleanField(null=True, blank=True)
    interview_preparation = models.BooleanField(null=True, blank=True)
    offers = models.BooleanField(null=True, blank=True)
    results = models.BooleanField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Student Section Access'
        verbose_name_plural = 'Student Section Access'

    def __str__(self):
        return f'Section access ({self.platform_user})'


class WhatsAppDonnaContact(models.Model):
    wa_id = models.CharField(max_length=32, unique=True, db_index=True)
    profile_name = models.CharField(max_length=255, blank=True, default='')
    last_message_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Donna WhatsApp contact'
        verbose_name_plural = 'Donna WhatsApp contacts'
        ordering = ['-last_message_at', '-updated_at']

    def __str__(self):
        label = self.profile_name or self.wa_id
        return f'{label} ({self.wa_id})'


class WhatsAppDonnaMessage(models.Model):
    class Direction(models.TextChoices):
        INBOUND = 'in', 'Inbound'
        OUTBOUND = 'out', 'Outbound'

    contact = models.ForeignKey(
        WhatsAppDonnaContact,
        on_delete=models.CASCADE,
        related_name='messages',
    )
    wamid = models.CharField(max_length=255, unique=True, db_index=True)
    direction = models.CharField(max_length=8, choices=Direction.choices)
    message_type = models.CharField(max_length=32, blank=True, default='')
    body_text = models.TextField(blank=True, default='')
    status = models.CharField(max_length=32, blank=True, default='')
    raw_payload = models.JSONField(default=dict, blank=True)
    wa_timestamp = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Donna WhatsApp message'
        verbose_name_plural = 'Donna WhatsApp messages'
        ordering = ['-wa_timestamp', '-created_at']

    def __str__(self):
        preview = (self.body_text or self.message_type or '')[:40]
        return f'{self.direction} {self.contact.wa_id}: {preview}'

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("portal", "0056_studentdocument_file_max_length"),
    ]

    operations = [
        migrations.AlterField(
            model_name="applicationlogisticsportal",
            name="portal_link",
            field=models.URLField(blank=True, default="", max_length=2048),
        ),
        migrations.AlterField(
            model_name="interviewprepsession",
            name="meeting_link",
            field=models.URLField(blank=True, default="", max_length=2048),
        ),
        migrations.AlterField(
            model_name="portfoliodesign",
            name="google_doc_url",
            field=models.URLField(blank=True, default="", max_length=2048),
        ),
        migrations.AlterField(
            model_name="profilenarrative",
            name="application_essays_google_doc_url",
            field=models.URLField(blank=True, default="", max_length=2048),
        ),
        migrations.AlterField(
            model_name="profilenarrative",
            name="cv_google_doc_url",
            field=models.URLField(blank=True, default="", max_length=2048),
        ),
        migrations.AlterField(
            model_name="profilenarrative",
            name="personal_statement_google_doc_url",
            field=models.URLField(blank=True, default="", max_length=2048),
        ),
        migrations.AlterField(
            model_name="studenttodo",
            name="link",
            field=models.URLField(blank=True, default="", max_length=2048),
        ),
    ]
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("portal", "0055_notion_document_tracker_statuses"),
    ]

    operations = [
        migrations.AlterField(
            model_name="studentdocument",
            name="document_file",
            field=models.FileField(max_length=255, upload_to="home/documents/"),
        ),
        migrations.AlterField(
            model_name="resultdocument",
            name="document_file",
            field=models.FileField(max_length=255, upload_to="results/documents/"),
        ),
    ]
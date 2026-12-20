import uuid

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("blogs", "0011_alter_blog_image_provider"),
    ]

    operations = [
        migrations.AddField(
            model_name="generationprogress",
            name="session_key",
            field=models.CharField(
                blank=True,
                db_index=True,
                default="",
                max_length=40,
            ),
        ),
        migrations.CreateModel(
            name="Notification",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("session_key", models.CharField(db_index=True, max_length=40)),
                (
                    "notification_type",
                    models.CharField(
                        choices=[
                            ("generation_success", "Generation completed"),
                            ("generation_failure", "Generation failed"),
                        ],
                        max_length=32,
                    ),
                ),
                ("title", models.CharField(max_length=120)),
                ("message", models.CharField(max_length=255)),
                ("url", models.CharField(max_length=500)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("read_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={"ordering": ["-created_at"]},
        ),
    ]

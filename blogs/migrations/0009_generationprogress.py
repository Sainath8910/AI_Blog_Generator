import uuid

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("blogs", "0008_remove_blog_blogs_blog_user_id_d2c8b1_idx_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="GenerationProgress",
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
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("running", "Running"),
                            ("completed", "Completed"),
                            ("failed", "Failed"),
                        ],
                        default="running",
                        max_length=20,
                    ),
                ),
                (
                    "stage",
                    models.CharField(
                        choices=[
                            ("starting", "Starting"),
                            ("writing", "Writing"),
                            ("images", "Generating images"),
                            ("saving", "Saving images"),
                            ("completed", "Completed"),
                            ("failed", "Failed"),
                        ],
                        default="starting",
                        max_length=20,
                    ),
                ),
                ("percent", models.PositiveSmallIntegerField(default=5)),
                (
                    "message",
                    models.CharField(
                        default="Preparing your brief...",
                        max_length=255,
                    ),
                ),
                ("llm_model", models.CharField(blank=True, max_length=120)),
                ("image_model", models.CharField(blank=True, max_length=120)),
                ("paragraphs_generated", models.PositiveIntegerField(default=0)),
                ("images_generated", models.PositiveIntegerField(default=0)),
                ("images_total", models.PositiveIntegerField(default=0)),
                ("images_saved", models.PositiveIntegerField(default=0)),
                ("redirect_url", models.CharField(blank=True, max_length=500)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
        ),
    ]

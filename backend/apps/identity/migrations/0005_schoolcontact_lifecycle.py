from __future__ import annotations

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0004_invitation_reservation_lifecycle"),
    ]

    operations = [
        migrations.AddField(
            model_name="schoolcontact",
            name="archive_reason",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="schoolcontact",
            name="archived_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name="schoolcontact",
            constraint=models.UniqueConstraint(
                condition=models.Q(
                    ("archived_at__isnull", True),
                    ("is_primary", True),
                ),
                fields=("school",),
                name="uq_school_contact_primary_active",
            ),
        ),
        migrations.AddIndex(
            model_name="schoolcontact",
            index=models.Index(
                fields=["school", "archived_at"],
                name="idx_contact_school_archived",
            ),
        ),
    ]

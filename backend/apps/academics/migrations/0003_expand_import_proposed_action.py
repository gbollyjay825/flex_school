from __future__ import annotations

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("academics", "0002_postgres_tenant_security"),
    ]

    operations = [
        migrations.AlterField(
            model_name="studentimportrow",
            name="proposed_action",
            field=models.CharField(blank=True, max_length=128),
        ),
    ]

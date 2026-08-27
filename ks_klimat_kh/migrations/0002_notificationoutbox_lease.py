from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("ks_klimat_kh", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="notificationoutbox",
            name="lease_expires_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="notificationoutbox",
            name="lease_token",
            field=models.UUIDField(blank=True, editable=False, null=True),
        ),
        migrations.AddIndex(
            model_name="notificationoutbox",
            index=models.Index(
                fields=["status", "lease_expires_at"],
                name="ks_klimat_k_status_80d696_idx",
            ),
        ),
    ]

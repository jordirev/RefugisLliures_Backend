from django.db import migrations, models

from apps.core.migration_utils import PostgresRunSQL

CLOSE_PAST = ("UPDATE activity.renovations SET finished_at = now() "
              "WHERE fin_date < (now() AT TIME ZONE 'Europe/Madrid')::date")


class Migration(migrations.Migration):

    dependencies = [
        ("renovations", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="renovation",
            name="finished_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        PostgresRunSQL(sql=CLOSE_PAST, reverse_sql=migrations.RunSQL.noop),
    ]

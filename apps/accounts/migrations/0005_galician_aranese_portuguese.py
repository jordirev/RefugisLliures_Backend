from django.db import migrations

from apps.core.migration_utils import PostgresRunSQL


class Migration(migrations.Migration):

    dependencies = [('accounts', '0004_basque_language')]

    operations = [PostgresRunSQL("INSERT INTO users.languages (code) VALUES ('gl'), ('oc'), ('pt') ON CONFLICT DO NOTHING",
                                 migrations.RunSQL.noop)]

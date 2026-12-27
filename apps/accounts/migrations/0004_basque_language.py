from django.db import migrations

from apps.core.migration_utils import PostgresRunSQL


class Migration(migrations.Migration):

    dependencies = [('accounts', '0003_visited_on')]

    operations = [PostgresRunSQL("INSERT INTO users.languages (code) VALUES ('eu') ON CONFLICT DO NOTHING",
                                 migrations.RunSQL.noop)]

from django.db import migrations

from apps.core.migration_utils import PostgresRunSQL, create_policy_sql, drop_policy_sql

TABLE = 'proposals.refuge_proposals'


class Migration(migrations.Migration):

    dependencies = [('proposals', '0001_initial')]

    operations = [
        PostgresRunSQL(
            sql=[
                create_policy_sql('proposals_delete', TABLE, 'DELETE',
                                  using="creator_uid = {U} AND status NOT IN ('approved', 'rejected')"),
                f'GRANT DELETE ON {TABLE} TO app',
            ],
            reverse_sql=[
                f'REVOKE DELETE ON {TABLE} FROM app',
                drop_policy_sql('proposals_delete', TABLE),
            ],
        ),
    ]

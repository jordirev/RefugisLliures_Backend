from django.contrib.postgres.fields import ArrayField
from django.db import migrations, models

from apps.core.migration_utils import PostgresRunSQL, drop_policy_sql
from apps.core.rls import create_policy_sql

TABLE = 'proposals.refuge_proposals'
REVIEWED = ("OR (status = 'approved' AND reviewed_at IS NOT NULL AND rejection_reason IS NULL) "
            "OR (status = 'rejected' AND reviewed_at IS NOT NULL)")
UNREVIEWED = 'AND reviewer_uid IS NULL AND reviewed_at IS NULL AND rejection_reason IS NULL)'


def _rules(review, insert):
    return [
        f'ALTER TABLE {TABLE} DROP CONSTRAINT refuge_proposals_review_ck',
        f'ALTER TABLE {TABLE} ADD CONSTRAINT refuge_proposals_review_ck CHECK ({review} {UNREVIEWED} {REVIEWED})',
        drop_policy_sql('proposals_insert', TABLE),
        create_policy_sql('proposals_insert', TABLE, 'INSERT',
                          with_check=f'(creator_uid = {{U}} AND {insert}) OR {{SYS}}'),
    ]


class Migration(migrations.Migration):

    dependencies = [('proposals', '0002_creator_delete')]

    operations = [
        migrations.AddField(
            model_name='refugeproposal', name='fields_to_check',
            field=ArrayField(base_field=models.TextField(), blank=True, null=True)),
        migrations.RemoveConstraint(model_name='refugeproposal', name='refuge_proposals_status_ck'),
        migrations.AlterField(
            model_name='refugeproposal', name='status',
            field=models.CharField(
                choices=[('to_check', 'To Check'), ('pending', 'Pending'), ('approved', 'Approved'),
                         ('rejected', 'Rejected')], db_default='pending', max_length=8)),
        migrations.AddConstraint(
            model_name='refugeproposal',
            constraint=models.CheckConstraint(
                condition=models.Q(('status__in', ['to_check', 'pending', 'approved', 'rejected'])),
                name='refuge_proposals_status_ck')),
        PostgresRunSQL(
            sql=_rules("(status IN ('pending', 'to_check') AND (status = 'pending' OR action = 'create')",
                       "status IN ('pending', 'to_check')"),
            reverse_sql=_rules("(status = 'pending'", "status = 'pending'")),
        PostgresRunSQL(sql=migrations.RunSQL.noop,
                       reverse_sql=f"UPDATE {TABLE} SET status = 'pending' WHERE status = 'to_check'"),
    ]

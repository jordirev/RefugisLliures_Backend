import django.contrib.gis.db.models.fields
import django.contrib.postgres.indexes
import django.db.models.constraints
import django.db.models.deletion
import django.db.models.expressions
import django.db.models.functions.datetime
import django.db.models.functions.text
import django.db.models.lookups
from django.db import migrations, models

from apps.core.migration_utils import (
    DropDjangoLikeIndexes, PostgresRunSQL, disable_rls_sql, drop_policy_sql, enable_rls_sql)
from apps.core.rls import create_policy_sql


REFUGE_TYPES = ('non gardé', 'fermée', 'cabane ouverte mais ocupee par le berger l ete', 'orri', 'emergence',
                'key_needed')

FOREIGN_KEYS = [
    ('refuges.refuge_amenities', 'refuge_id', 'refuges.refuges', 'id'),
    ('refuges.refuge_links', 'refuge_id', 'refuges.refuges', 'id'),
    ('refuges.refuge_media', 'refuge_id', 'refuges.refuges', 'id'),
    ('refuges.refuge_media', 'creator_uid', 'users.users', 'uid'),
]


def _fk_name(table, column):
    return f"{table.split('.')[1]}_{column}_fk"


FOREIGN_KEY_SQL = [
    f'ALTER TABLE {t} ADD CONSTRAINT {_fk_name(t, c)} FOREIGN KEY ({c}) REFERENCES {rt} ({rc}) '
    f'ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED'
    for t, c, rt, rc in FOREIGN_KEYS
]

WRITERS = '{ADM} OR {SYS}'

READ_ONLY_POLICIES = {
    'refuges.refuge_types': 'refuge_types',
    'refuges.refuges': 'refuges',
    'refuges.refuge_amenities': 'amen',
    'refuges.refuge_links': 'links',
}

MEDIA_POLICIES = [
    create_policy_sql('media_select', 'refuges.refuge_media', 'SELECT',
                      using="status = 'visible' OR creator_uid = {U} OR {ADM} OR {SYS}"),
    create_policy_sql('media_insert', 'refuges.refuge_media', 'INSERT',
                      with_check="(creator_uid = {U} AND status = 'visible') OR {ADM} OR {SYS}"),
    create_policy_sql('media_update', 'refuges.refuge_media', 'UPDATE', using=WRITERS, with_check=WRITERS),
    create_policy_sql('media_delete', 'refuges.refuge_media', 'DELETE',
                      using='creator_uid = {U} OR {ADM} OR {SYS}'),
]

TABLES = ['refuges.refuge_types', 'refuges.refuges', 'refuges.refuge_amenities', 'refuges.refuge_links',
          'refuges.refuge_media']

FORWARD_SQL = [
    'INSERT INTO refuges.refuge_types (code) VALUES ' + ', '.join(f"('{t}')" for t in REFUGE_TYPES),
    'ALTER TABLE refuges.refuges ADD CONSTRAINT refuges_type_fk '
    'FOREIGN KEY (type) REFERENCES refuges.refuge_types (code) ON DELETE RESTRICT',
    *FOREIGN_KEY_SQL,
    'ALTER TABLE refuges.refuges ADD CONSTRAINT refuges_coord_ck '
    'CHECK (NOT (ST_X(coord::geometry) = 0 AND ST_Y(coord::geometry) = 0))',
    *[enable_rls_sql(t) for t in TABLES],
    *[create_policy_sql(f'{prefix}_select', table, 'SELECT', using='true')
      for table, prefix in READ_ONLY_POLICIES.items()],
    *MEDIA_POLICIES,
    *[f'GRANT SELECT ON {t} TO app' for t in READ_ONLY_POLICIES],
    'GRANT SELECT, INSERT, UPDATE, DELETE ON refuges.refuge_media TO app',
]

REVERSE_SQL = [
    *[f'REVOKE ALL ON {t} FROM app' for t in reversed(TABLES)],
    *[drop_policy_sql(n, 'refuges.refuge_media') for n in ('media_delete', 'media_update', 'media_insert', 'media_select')],
    *[drop_policy_sql(f'{prefix}_select', table) for table, prefix in reversed(list(READ_ONLY_POLICIES.items()))],
    *[disable_rls_sql(t) for t in reversed(TABLES)],
    'ALTER TABLE refuges.refuges DROP CONSTRAINT refuges_coord_ck',
    *[f'ALTER TABLE {t} DROP CONSTRAINT {_fk_name(t, c)}' for t, c, _, _ in reversed(FOREIGN_KEYS)],
    'ALTER TABLE refuges.refuges DROP CONSTRAINT refuges_type_fk',
    'DELETE FROM refuges.refuge_types',
]


class Migration(migrations.Migration):

    initial = True

    dependencies = [('core', '0001_initial'), ('accounts', '0001_initial')]

    operations = [
        migrations.CreateModel(
            name='Refuge',
            fields=[
                ('id', models.UUIDField(db_default=models.Func(function='uuidv7', output_field=models.UUIDField()), editable=False, primary_key=True, serialize=False)),
                ('name', models.CharField(max_length=255)),
                ('surname', models.CharField(blank=True, max_length=255, null=True)),
                ('coord', django.contrib.gis.db.models.fields.PointField(geography=True, spatial_index=False, srid=4326)),
                ('altitude', models.IntegerField(blank=True, null=True)),
                ('places', models.IntegerField(blank=True, null=True)),
                ('description', models.TextField(blank=True, db_default='')),
                ('region', models.CharField(blank=True, max_length=255, null=True)),
                ('departement', models.CharField(blank=True, max_length=255, null=True)),
                ('modified_at', models.DateField(blank=True, null=True)),
                ('condition', models.FloatField(blank=True, null=True)),
                ('num_contributed_conditions', models.IntegerField(db_default=0)),
                ('condition_reset_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
            ],
            options={
                'db_table': 'refuges"."refuges',
            },
        ),
        migrations.CreateModel(
            name='RefugeAmenities',
            fields=[
                ('refuge', models.OneToOneField(db_column='refuge_id', db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING, primary_key=True, related_name='amenities', serialize=False, to='refuges.refuge')),
                ('manque_un_mur', models.BooleanField(db_default=False)),
                ('cheminee', models.BooleanField(db_default=False)),
                ('poele', models.BooleanField(db_default=False)),
                ('couvertures', models.BooleanField(db_default=False)),
                ('latrines', models.BooleanField(db_default=False)),
                ('bois', models.BooleanField(db_default=False)),
                ('eau', models.BooleanField(db_default=False)),
                ('matelas', models.BooleanField(db_default=False)),
                ('couchage', models.BooleanField(db_default=False)),
                ('bas_flancs', models.BooleanField(db_default=False)),
                ('lits', models.BooleanField(db_default=False)),
                ('mezzanine_etage', models.BooleanField(db_default=False)),
            ],
            options={
                'db_table': 'refuges"."refuge_amenities',
            },
        ),
        migrations.CreateModel(
            name='RefugeType',
            fields=[
                ('code', models.CharField(max_length=64, primary_key=True, serialize=False)),
            ],
            options={
                'db_table': 'refuges"."refuge_types',
                'constraints': [models.CheckConstraint(condition=django.db.models.lookups.GreaterThan(django.db.models.functions.text.Length(django.db.models.functions.text.Trim('code')), 0), name='refuge_types_code_ck')],
            },
        ),
        migrations.AddField(
            model_name='refuge',
            name='type',
            field=models.ForeignKey(db_column='type', db_constraint=False, db_default='non gardé', db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='refuges.refugetype'),
        ),
        migrations.CreateModel(
            name='RefugeLink',
            fields=[
                ('url', models.TextField(primary_key=True, serialize=False)),
                ('position', models.SmallIntegerField()),
                ('refuge', models.ForeignKey(db_column='refuge_id', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='links', to='refuges.refuge')),
            ],
            options={
                'db_table': 'refuges"."refuge_links',
                'constraints': [models.CheckConstraint(condition=models.Q(('position__gte', 0)), name='refuge_links_position_ck'), models.CheckConstraint(condition=models.Q(('url__iregex', '^https?://'), django.db.models.lookups.LessThanOrEqual(django.db.models.functions.text.Length('url'), 2048)), name='refuge_links_url_ck'), models.UniqueConstraint(deferrable=django.db.models.constraints.Deferrable['DEFERRED'], fields=('refuge', 'position'), name='refuge_links_refuge_position_uq')],
            },
        ),
        migrations.CreateModel(
            name='RefugeMedia',
            fields=[
                ('key', models.TextField(primary_key=True, serialize=False)),
                ('media_type', models.CharField(choices=[('image', 'Image'), ('video', 'Video')], max_length=5)),
                ('content_type', models.CharField(max_length=100)),
                ('status', models.CharField(choices=[('visible', 'Visible'), ('hidden_pending_review', 'Hidden Pending Review'), ('removed', 'Removed')], db_default='visible', max_length=24)),
                ('uploaded_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('taken_at', models.DateTimeField(blank=True, null=True)),
                ('width', models.IntegerField(blank=True, null=True)),
                ('height', models.IntegerField(blank=True, null=True)),
                ('size_bytes', models.BigIntegerField(blank=True, null=True)),
                ('thumb_key', models.TextField(blank=True, null=True)),
                ('blurhash', models.CharField(blank=True, max_length=100, null=True)),
                ('rights_confirmed_at', models.DateTimeField()),
                ('creator', models.ForeignKey(db_column='creator_uid', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='+', to='accounts.useraccount')),
                ('refuge', models.ForeignKey(db_column='refuge_id', db_constraint=False, db_index=False, on_delete=django.db.models.deletion.DO_NOTHING, related_name='media', to='refuges.refuge')),
            ],
            options={
                'db_table': 'refuges"."refuge_media',
                'indexes': [models.Index(fields=['refuge', 'uploaded_at', 'key'], name='refuge_media_refuge_idx'), models.Index(fields=['creator', 'uploaded_at'], name='refuge_media_creator_idx')],
                'constraints': [models.CheckConstraint(condition=models.Q(('status__in', ['visible', 'hidden_pending_review', 'removed'])), name='refuge_media_status_ck'), models.CheckConstraint(condition=models.Q(('media_type__in', ['image', 'video'])), name='refuge_media_type_ck'), models.CheckConstraint(condition=django.db.models.expressions.NegatedExpression(django.db.models.lookups.Exact(django.db.models.functions.text.Trim('key'), models.Value(''))), name='refuge_media_key_ck'), models.CheckConstraint(condition=models.Q(('thumb_key__isnull', True), models.Q(('thumb_key', models.F('key')), _negated=True), _connector='OR'), name='refuge_media_thumb_ck'), models.CheckConstraint(condition=models.Q(models.Q(('width__isnull', True), ('width__gt', 0), _connector='OR'), models.Q(('height__isnull', True), ('height__gt', 0), _connector='OR'), models.Q(('size_bytes__isnull', True), ('size_bytes__gt', 0), _connector='OR')), name='refuge_media_dims_ck'), models.UniqueConstraint(condition=models.Q(('thumb_key__isnull', False)), fields=('thumb_key',), name='refuge_media_thumb_key_uq')],
            },
        ),
        migrations.AddIndex(
            model_name='refuge',
            index=django.contrib.postgres.indexes.GistIndex(fields=['coord'], name='refuges_coord_gist'),
        ),
        migrations.AddIndex(
            model_name='refuge',
            index=django.contrib.postgres.indexes.GinIndex(django.contrib.postgres.indexes.OpClass(models.Func(models.F('name'), function='core.norm_name', output_field=models.TextField()), name='gin_trgm_ops'), name='refuges_name_trgm_gin'),
        ),
        migrations.AddIndex(
            model_name='refuge',
            index=django.contrib.postgres.indexes.GinIndex(django.contrib.postgres.indexes.OpClass(models.Func(models.F('surname'), function='core.norm_name', output_field=models.TextField()), name='gin_trgm_ops'), condition=models.Q(('surname__isnull', False)), name='refuges_surname_trgm_gin'),
        ),
        migrations.AddIndex(
            model_name='refuge',
            index=models.Index(fields=['type'], name='refuges_type_idx'),
        ),
        migrations.AddIndex(
            model_name='refuge',
            index=models.Index(condition=models.Q(('places__isnull', False)), fields=['places'], name='refuges_places_idx'),
        ),
        migrations.AddIndex(
            model_name='refuge',
            index=models.Index(condition=models.Q(('altitude__isnull', False)), fields=['altitude'], name='refuges_altitude_idx'),
        ),
        migrations.AddConstraint(
            model_name='refuge',
            constraint=models.CheckConstraint(condition=models.Q(('condition__isnull', True), models.Q(('condition__gte', 0), ('condition__lte', 3)), _connector='OR'), name='refuges_condition_ck'),
        ),
        migrations.AddConstraint(
            model_name='refuge',
            constraint=models.CheckConstraint(condition=models.Q(('num_contributed_conditions__gte', 0), models.Q(('num_contributed_conditions', 0), ('condition__isnull', False), _connector='OR')), name='refuges_condition_n_ck'),
        ),
        migrations.AddConstraint(
            model_name='refuge',
            constraint=models.CheckConstraint(condition=django.db.models.lookups.GreaterThan(django.db.models.functions.text.Length(django.db.models.functions.text.Trim('name')), 0), name='refuges_name_ck'),
        ),
        migrations.AddConstraint(
            model_name='refuge',
            constraint=models.CheckConstraint(condition=models.Q(('surname__isnull', True), django.db.models.lookups.GreaterThan(django.db.models.functions.text.Length(django.db.models.functions.text.Trim('surname')), 0), _connector='OR'), name='refuges_surname_ck'),
        ),
        migrations.AddConstraint(
            model_name='refuge',
            constraint=models.CheckConstraint(condition=models.Q(('altitude__isnull', True), models.Q(('altitude__gte', 0), ('altitude__lte', 8848)), _connector='OR'), name='refuges_altitude_ck'),
        ),
        migrations.AddConstraint(
            model_name='refuge',
            constraint=models.CheckConstraint(condition=models.Q(('places__isnull', True), ('places__gte', 0), _connector='OR'), name='refuges_places_ck'),
        ),
        PostgresRunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
        DropDjangoLikeIndexes([
            ('refuges', 'refuge_types_code_0fbbac37_like', 'refuge_types', 'code', 'varchar_pattern_ops'),
            ('refuges', 'refuge_links_url_899a0e7a_like', 'refuge_links', 'url', 'text_pattern_ops'),
            ('refuges', 'refuge_media_key_e184c11f_like', 'refuge_media', 'key', 'text_pattern_ops'),
        ]),
    ]

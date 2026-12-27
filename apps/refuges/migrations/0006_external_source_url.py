import django.db.models.functions.text
import django.db.models.lookups
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0003_visited_on'),
        ('experiences', '0003_visited_on'),
        ('refuges', '0005_basque_descriptions'),
    ]

    operations = [
        migrations.AddField(
            model_name='refugemedia',
            name='external_source_url',
            field=models.TextField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name='refugemedia',
            constraint=models.CheckConstraint(condition=models.Q(('external_source_url__isnull', True), models.Q(('external_source_url__startswith', 'https://'), django.db.models.lookups.LessThanOrEqual(django.db.models.functions.text.Length('external_source_url'), 2048)), _connector='OR'), name='refuge_media_external_source_url_ck'),
        ),
    ]

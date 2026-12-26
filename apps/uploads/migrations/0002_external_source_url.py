import django.db.models.functions.text
import django.db.models.lookups
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0003_visited_on'),
        ('experiences', '0003_visited_on'),
        ('refuges', '0006_external_source_url'),
        ('uploads', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='uploadintent',
            name='external_source_url',
            field=models.TextField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name='uploadintent',
            constraint=models.CheckConstraint(condition=models.Q(('external_source_url__isnull', True), models.Q(('external_source_url__startswith', 'https://'), django.db.models.lookups.LessThanOrEqual(django.db.models.functions.text.Length('external_source_url'), 2048)), _connector='OR'), name='upload_intents_external_source_url_ck'),
        ),
    ]

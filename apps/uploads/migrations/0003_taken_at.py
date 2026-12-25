from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('uploads', '0002_external_source_url'),
    ]

    operations = [
        migrations.AddField(
            model_name='uploadintent',
            name='taken_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]

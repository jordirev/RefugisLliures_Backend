from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('refuges', '0007_emergency_refuges'),
    ]

    operations = [
        migrations.AddField(
            model_name='refuge',
            name='condition_seed',
            field=models.FloatField(blank=True, null=True),
        ),
    ]

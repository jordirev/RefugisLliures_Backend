from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('experiences', '0002_condition_trigger_lock'),
    ]

    operations = [
        migrations.AddField(
            model_name='experience',
            name='visited_on',
            field=models.DateField(blank=True, null=True),
        ),
    ]

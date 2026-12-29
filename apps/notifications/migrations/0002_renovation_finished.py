from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_galician_aranese_portuguese"),
        ("notifications", "0001_initial"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="notificationmute",
            name="notification_mutes_kind_ck",
        ),
        migrations.AlterField(
            model_name="notificationmute",
            name="kind",
            field=models.CharField(
                choices=[
                    ("renovation_changes", "Renovation Changes"),
                    ("renovation_on_visit", "Renovation On Visit"),
                    ("renovation_joined", "Renovation Joined"),
                    ("renovation_finished", "Renovation Finished"),
                    ("doubt_answers", "Doubt Answers"),
                    ("proposals", "Proposals"),
                    ("moderation", "Moderation"),
                ],
                max_length=32,
            ),
        ),
        migrations.AddConstraint(
            model_name="notificationmute",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "kind__in",
                        [
                            "renovation_changes",
                            "renovation_on_visit",
                            "renovation_joined",
                            "renovation_finished",
                            "doubt_answers",
                            "proposals",
                            "moderation",
                        ],
                    )
                ),
                name="notification_mutes_kind_ck",
            ),
        ),
    ]

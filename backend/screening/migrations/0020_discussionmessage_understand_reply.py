from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("screening", "0019_humanjudgment_initial_comments")]

    operations = [
        migrations.AddField(
            model_name="discussionmessage",
            name="understand_reply",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]

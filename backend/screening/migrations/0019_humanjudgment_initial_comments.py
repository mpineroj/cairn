from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("screening", "0018_discussionmessage_criterion_ids")]

    operations = [migrations.AddField(
        model_name="humanjudgment", name="initial_comments", field=models.JSONField(default=list),
    )]

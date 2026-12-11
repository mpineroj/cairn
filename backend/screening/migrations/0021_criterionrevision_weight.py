from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("screening", "0020_discussionmessage_understand_reply")]

    operations = [
        migrations.AddField(
            model_name="criterionrevision",
            name="weight",
            field=models.CharField(
                choices=[("low", "Low"), ("medium", "Medium"), ("high", "High")],
                default="medium", max_length=6,
            ),
        ),
    ]

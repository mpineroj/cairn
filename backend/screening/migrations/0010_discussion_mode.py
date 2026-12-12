import django.db.models.deletion
from django.db import migrations, models


def label_modes(apps, schema_editor):
    # Margin debates were the only ones answered with prompts v4 and v5; earlier prompts were the chat.
    Discussion = apps.get_model("screening", "Discussion")
    Discussion.objects.filter(messages__prompt_version__in=["judgment-defense-v4", "judgment-defense-v5"]).update(mode="margin")


class Migration(migrations.Migration):
    dependencies = [("screening", "0009_discussionmessage_points")]

    operations = [
        migrations.AddField("discussion", "mode", models.CharField(choices=[("conversation", "Conversation"), ("margin", "Margin")], default="conversation", max_length=20)),
        migrations.RunPython(label_modes, migrations.RunPython.noop),
        migrations.AlterField("discussion", "run_paper", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="discussions", to="screening.runpaper")),
        migrations.AddConstraint("discussion", models.UniqueConstraint(fields=("run_paper", "mode"), name="unique_discussion_mode")),
    ]

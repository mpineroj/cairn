from django.db import migrations, models


def reopen_without_outcome(apps, schema_editor):
    # Discussions resolved before outcomes existed reopen so an outcome can be recorded.
    apps.get_model("screening", "Discussion").objects.filter(outcome="").update(finished_at=None)


class Migration(migrations.Migration):
    dependencies = [("screening", "0004_discussion")]

    operations = [
        migrations.RenameField("discussion", "resolved_at", "finished_at"),
        migrations.AddField("discussion", "outcome", models.CharField(blank=True, max_length=30, choices=[
            ("researcher_changed", "I changed my mind"), ("model_conceded", "The model conceded"), ("dissent", "Dissent on record")])),
        migrations.RemoveField("discussionmessage", "kept"),
        migrations.RunPython(reopen_without_outcome, migrations.RunPython.noop),
    ]

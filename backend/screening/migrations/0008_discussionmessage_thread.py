from django.db import migrations, models


def number_threads(apps, schema_editor):
    # Before threads, each researcher message opened a new exchange with the model's reply.
    Message = apps.get_model("screening", "DiscussionMessage")
    for discussion_id in Message.objects.values_list("discussion_id", flat=True).distinct():
        thread = 0
        for message in Message.objects.filter(discussion_id=discussion_id).order_by("position"):
            if message.role == "researcher" or thread == 0:
                thread += 1
            message.thread = thread
            message.save(update_fields=["thread"])


class Migration(migrations.Migration):
    dependencies = [("screening", "0007_discussionmessage_quotes")]

    operations = [
        migrations.AddField("discussionmessage", "thread", models.PositiveIntegerField(default=1)),
        migrations.RunPython(number_threads, migrations.RunPython.noop),
    ]

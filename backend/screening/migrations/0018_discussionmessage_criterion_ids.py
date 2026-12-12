from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('screening', '0017_resume_resume_html'),
    ]

    operations = [
        migrations.AddField(
            model_name='discussionmessage',
            name='criterion_ids',
            field=models.JSONField(default=list),
        ),
    ]

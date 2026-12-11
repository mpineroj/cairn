import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def assign_existing_resumes(apps, schema_editor):
    # Before workspace kinds, every imported resume belonged to the single workspace.
    Workspace = apps.get_model("screening", "Workspace")
    Resume = apps.get_model("screening", "Resume")
    workspace = Workspace.objects.filter(kind="resume").order_by("created_at").first()
    if workspace:
        Resume.objects.filter(workspace__isnull=True).update(workspace=workspace)


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("screening", "0022_rubrictest_rubrictestattempt_and_more"),
    ]

    operations = [
        migrations.AlterField(
            model_name="workspace", name="owner",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="workspaces", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="workspace", name="kind",
            field=models.CharField(choices=[("resume", "Resume screening"), ("evidence", "Evidence screening")], default="resume", max_length=20),
        ),
        migrations.AddConstraint(
            model_name="workspace",
            constraint=models.UniqueConstraint(fields=("owner", "kind"), name="unique_owner_workspace_kind"),
        ),
        migrations.AddField(
            model_name="resume", name="workspace",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="resumes", to="screening.workspace"),
        ),
        migrations.AddField(
            model_name="resume", name="metadata",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.RunPython(assign_existing_resumes, migrations.RunPython.noop),
    ]

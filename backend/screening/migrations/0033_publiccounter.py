from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [("screening", "0032_criteriadraft_criteria_baseline")]
    operations = [migrations.CreateModel(name="PublicCounter", fields=[
        ("key", models.CharField(max_length=100, primary_key=True, serialize=False)),
        ("count", models.PositiveIntegerField(default=0)),
    ])]

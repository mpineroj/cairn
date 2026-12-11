from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('screening', '0013_screeningrun_adjustment')]

    operations = [
        migrations.RemoveConstraint('runpaper', 'unique_run_paper'),
        migrations.RemoveConstraint('modelattempt', 'unique_model_attempt'),
        migrations.RemoveConstraint('discussion', 'unique_discussion_mode'),
        migrations.RenameModel('Paper', 'Resume'),
        migrations.RenameModel('RunPaper', 'RunResume'),
        migrations.RenameField('sourcerecord', 'paper', 'resume'),
        migrations.RenameField('runresume', 'paper', 'resume'),
        migrations.RenameField('modelattempt', 'run_paper', 'run_resume'),
        migrations.RenameField('humanjudgment', 'run_paper', 'run_resume'),
        migrations.RenameField('discussion', 'run_paper', 'run_resume'),
        migrations.RemoveField('resume', 'title'),
        migrations.RemoveField('resume', 'abstract'),
        migrations.RemoveField('resume', 'authors'),
        migrations.RemoveField('resume', 'doi'),
        migrations.RemoveField('resume', 'venue'),
        migrations.RemoveField('resume', 'year'),
        migrations.RemoveField('resume', 'citation_count'),
        migrations.AddField('resume', 'name', models.TextField(default=''), preserve_default=False),
        migrations.AddField('resume', 'resume_text', models.TextField(default=''), preserve_default=False),
        migrations.AddField('resume', 'filename', models.TextField(default=''), preserve_default=False),
        migrations.AddConstraint('runresume', models.UniqueConstraint(fields=('run', 'resume'), name='unique_run_resume')),
        migrations.AddConstraint('modelattempt', models.UniqueConstraint(fields=('run_resume', 'number'), name='unique_model_attempt')),
        migrations.AddConstraint('discussion', models.UniqueConstraint(fields=('run_resume', 'mode'), name='unique_discussion_mode')),
        migrations.AlterField('workspace', 'name', models.CharField(default='Resume screening', max_length=200)),
        migrations.AlterField('discussion', 'outcome', models.CharField(blank=True, choices=[('reviewer_changed', 'I changed my mind'), ('model_conceded', 'The model conceded'), ('reconciled', 'Reconciled'), ('dissent', 'Dissent on record')], max_length=30)),
        migrations.AlterField('discussionmessage', 'role', models.CharField(choices=[('reviewer', 'Reviewer'), ('model', 'Model')], max_length=20)),
    ]

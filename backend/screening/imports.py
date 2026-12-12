"""Import PDF and DOCX resumes, or Elicit study records, retaining original files and provenance."""
import csv
import hashlib
import html
import io
import json
import os
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.db import transaction
from docx import Document
from pypdf import PdfReader

from .models import WORKSPACE_KINDS, Resume, SourceImport, SourceRecord, Workspace
from .trajectories import load_rows, normalize

SUPPORTED = {'.pdf', '.docx'}
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_TEXT_CHARS = 200_000
CSV_FIELD_LIMIT = 4 * MAX_TEXT_CHARS


def extract_resume(path, content):
    try:
        if path.suffix.lower() == '.pdf':
            text = '\n\n'.join(page.extract_text() or '' for page in PdfReader(BytesIO(content)).pages)
        else:
            doc = Document(BytesIO(content))
            text = '\n'.join([p.text for p in doc.paragraphs] +
                             [cell.text for table in doc.tables for row in table.rows for cell in row.cells])
    except Exception as exc:
        raise ValueError(f'{path.name}: could not read resume file ({type(exc).__name__}).') from exc
    text = text.replace('\x00', '').strip()
    if not text:
        raise ValueError(f'{path.name}: no extractable text; scanned PDFs need OCR before import.')
    if len(text) > MAX_TEXT_CHARS:
        raise ValueError(f'{path.name}: extracted text exceeds {MAX_TEXT_CHARS:,} characters.')
    return text


def owner_workspace(kind):
    """The single local owner's workspace of this kind, for command-line imports."""
    owners = list(Workspace.objects.filter(owner__participant__isnull=True).values_list("owner", flat=True).distinct())
    if len(owners) != 1:
        raise ValueError("Imports need exactly one workspace owner. Run make owner first.")
    workspace, _ = Workspace.objects.get_or_create(owner_id=owners[0], kind=kind, demo_session="live",
                                                    defaults={"name": dict(WORKSPACE_KINDS)[kind]})
    return workspace


def import_resumes(path):
    path = Path(path)
    files = sorted(p for p in path.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED) if path.is_dir() else [path]
    return import_resume_files(((file.name, file.read_bytes()) for file in files), owner_workspace("resume"))


@transaction.atomic
def import_resume_files(files, workspace):
    """Import named file bytes from either the CLI or an authenticated upload."""
    files = [(Path(name).name, content) for name, content in files]
    if not files or any(Path(name).suffix.lower() not in SUPPORTED for name, _ in files):
        raise ValueError('Provide a PDF, DOCX, or directory containing PDF/DOCX resumes.')
    prepared = []
    seen = set()
    for name, content in files:
        file = Path(name)
        if len(content) > MAX_FILE_BYTES:
            raise ValueError(f'{file.name}: file exceeds the 20 MB limit.')
        digest = hashlib.sha256(content).hexdigest()
        if digest in seen or SourceImport.objects.filter(sha256=digest).exists():
            prepared.append((file, content, digest, None))
            continue
        seen.add(digest)
        prepared.append((file, content, digest, extract_resume(file, content)))
    created = reused = 0
    for file, content, digest, resume_text in prepared:
        if resume_text is None:
            reused += 1
            continue
        source = SourceImport.objects.create(sha256=digest, filename=file.name, original_file=content, row_count=1)
        resume = Resume.objects.create(workspace=workspace, source_key=f'sha256:{digest}', name=file.stem.replace('_', ' '),
                                       filename=file.name, resume_text=resume_text, extracted_text=resume_text)
        SourceRecord.objects.create(source=source, resume=resume, row_number=1,
                                    raw={'filename': file.name, 'sha256': digest, 'extraction': file.suffix.lower()})
        created += 1
    return {'files': len(files), 'created': created, 'reused': reused}


def study_key(row):
    doi = row.get("DOI", "").strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        doi = doi.removeprefix(prefix)
    if doi:
        return "doi:" + doi.strip()
    # No title-only deduplication: different authors/abstracts can describe distinct works.
    identity = [row.get(k, "").strip() for k in ("Title", "Authors", "Year", "Abstract")]
    return "metadata:" + hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()


@transaction.atomic
def import_elicit(path, workspace=None):
    """Import an Elicit CSV as study records. Elicit's own screening columns stay in the source record only."""
    workspace = workspace or owner_workspace("evidence")
    if workspace.kind != "evidence":
        raise ValueError("Import Elicit study records into the evidence workspace.")
    path = Path(path)
    content = path.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    existing = SourceImport.objects.filter(sha256=digest).first()
    if existing:
        return {"rows": existing.row_count, "created": 0, "reused": existing.row_count, "already_imported": True}
    records = elicit_records(content)
    source = SourceImport.objects.create(sha256=digest, filename=path.name, original_file=content, row_count=len(records))
    created = 0
    for number, record in enumerate(records, 1):
        row, title, abstract, metadata = record["raw"], record["title"], record["abstract"], record["metadata"]
        # The abstract is the citable text; the title and metadata are shown and sent as context.
        study, added = Resume.objects.get_or_create(source_key=study_key(row), defaults={
            "workspace": workspace, "name": title, "resume_text": abstract, "extracted_text": abstract,
            "filename": "", "metadata": metadata})
        if not added and (study.workspace_id != workspace.pk or study.name != title or study.resume_text != abstract):
            raise ValueError(f"Row {number} conflicts with an existing record's title or abstract. Existing evidence was not changed.")
        SourceRecord.objects.create(source=source, resume=study, row_number=number, raw=row)
        created += added
    return {"rows": len(records), "created": created, "reused": len(records) - created, "already_imported": False}


def elicit_records(content, require_abstract=True):
    """Validate an Elicit CSV and return each row's readable title, abstract, metadata, and original columns."""
    # Python's default 131,072-character field limit is below a full paper's MAX_TEXT_CHARS; raise it so a long
    # Full Text cell reaches the explicit length checks instead of crashing the reader.
    if csv.field_size_limit() < CSV_FIELD_LIMIT:
        csv.field_size_limit(CSV_FIELD_LIMIT)
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""))
    required = {"Title", "Abstract"} if require_abstract else {"Title"}
    if not reader.fieldnames or not required.issubset(reader.fieldnames):
        raise ValueError("CSV must contain Title and Abstract columns." if require_abstract else "CSV must contain a Title column.")
    if len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError("CSV contains duplicate column names.")
    try:
        rows = list(reader)
    except csv.Error as error:
        raise ValueError(f"CSV could not be read: {error}.") from None
    if not rows:
        raise ValueError("CSV contains no study rows.")
    records = []
    for number, row in enumerate(rows, 1):
        if None in row or any(v is None for v in row.values()):
            raise ValueError(f"Row {number} has the wrong number of columns.")
        # Elicit exports keep some HTML entities (for example "&amp;"); store the readable text.
        title, abstract = html.unescape(row["Title"]).strip(), html.unescape(row.get("Abstract", "")).strip()
        if not title or (require_abstract and not abstract):
            raise ValueError(f"Row {number} needs a title and abstract." if require_abstract else f"Row {number} needs a title.")
        metadata = {field: html.unescape(row.get(column, "")).strip() for field, column in {
            "authors": "Authors", "year": "Year", "venue": "Venue", "doi": "DOI", "citation_count": "Citation count"}.items()}
        records.append({"raw": row, "title": title, "abstract": abstract, "metadata": metadata})
    return records


@transaction.atomic
def import_trajectories(path, workspace=None):
    """Import selected ordered trajectories; labels stay only in source provenance."""
    workspace = workspace or owner_workspace("trajectory")
    if workspace.kind != "trajectory":
        raise ValueError("Import trajectories into a trajectory workspace.")
    rows, _, content = load_rows(path)
    return _save_trajectories(rows, content, Path(path).name, workspace)


@transaction.atomic
def _save_trajectories(rows, content, filename, workspace):
    digest = hashlib.sha256(content).hexdigest()
    if SourceImport.objects.filter(sha256=digest).exists():
        return {"rows": len(rows), "created": 0, "already_imported": True}
    source = SourceImport.objects.create(sha256=digest, filename=filename,
                                         original_file=content, row_count=len(rows))
    for number, (item, raw) in enumerate(rows, 1):
        resume = Resume.objects.create(workspace=workspace, source_key=f"trajectory:{digest}:{number}",
            name=item["name"], filename=filename, resume_text=item["text"],
            extracted_text=item["text"], metadata=item["metadata"])
        SourceRecord.objects.create(source=source, resume=resume, row_number=number, raw=raw)
    return {"rows": len(rows), "created": len(rows), "already_imported": False}


def import_malt_rows(workspace, *, config="default", split="public", offset=0, count=1, token=""):
    """Fetch a bounded MALT slice; retain each valid row's provenance separately."""
    if workspace.kind != "trajectory":
        raise ValueError("Select the trajectory workspace before importing MALT rows.")
    if not all(isinstance(value, str) and value and len(value) <= 100 and
               all(char.isalnum() or char in "_-./" for char in value) for value in (config, split)):
        raise ValueError("Config and split must be short Hugging Face names.")
    if type(offset) is not int or type(count) is not int or offset < 0 or not 1 <= count <= 100:
        raise ValueError("Choose a nonnegative row offset and 1–100 rows.")
    if not token:
        token = os.environ.get("HF_TOKEN", "")
    if not token:
        cached_token = Path(os.environ.get("HF_HOME", Path.home() / ".cache/huggingface")) / "token"
        if cached_token.is_file():
            token = cached_token.read_text(encoding="utf-8").strip()
    if not token:
        raise ValueError("MALT is gated. Accept its terms on Hugging Face, then sign in with `hf auth login` or enter a read token.")
    query = urlencode({"dataset": "metr-evals/malt-public", "config": config,
                       "split": split, "offset": offset, "length": count})
    request = Request(f"https://datasets-server.huggingface.co/rows?{query}",
                      headers={"Authorization": f"Bearer {token}"})
    try:
        with urlopen(request, timeout=30) as response:
            payload = response.read(MAX_FILE_BYTES + 1)
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise ValueError("Hugging Face denied access. Accept MALT's terms and use an authorized read token.") from exc
        raise ValueError(f"Hugging Face could not return these rows (HTTP {exc.code}). Check config, split, and offset.") from exc
    except (URLError, TimeoutError) as exc:
        raise ValueError("Could not reach Hugging Face. Check the connection and try again.") from exc
    if len(payload) > MAX_FILE_BYTES:
        raise ValueError("This slice exceeds 20 MB. Import fewer rows or use a local JSONL export.")
    try:
        result = json.loads(payload)
        entries = result["rows"]
        if not isinstance(entries, list):
            raise TypeError
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError("Hugging Face returned an unexpected dataset response.") from exc
    if len(entries) != count or any(not isinstance(entry, dict) or not isinstance(entry.get("row"), dict)
                                    or entry.get("truncated_cells") for entry in entries):
        raise ValueError("The requested full rows are unavailable from the dataset viewer. Try another offset or a local export.")
    prepared, skipped = [], []
    for entry in entries:
        row = entry["row"]
        index = entry.get("row_idx")
        if type(index) is not int:
            raise ValueError("Hugging Face returned a row without an index.")
        source_metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        titled = {**row, "title": row.get("title") or source_metadata.get("task_id") or f"MALT row {index}",
                  "model": source_metadata.get("model"), "run_source": source_metadata.get("run_source")}
        try:
            item = normalize(titled)
        except ValueError as exc:
            skipped.append({"row": index, "error": str(exc)})
            continue
        item["metadata"].update({"hub_dataset": "metr-evals/malt-public", "hub_config": config,
                                 "hub_split": split, "hub_row": index})
        prepared.append((index, item, row))
    created, reused = _save_malt_rows(workspace, config, split, prepared)
    return {"rows": len(entries), "created": created, "reused": reused, "skipped": skipped,
            "already_imported": created == 0 and not skipped}


@transaction.atomic
def _save_malt_rows(workspace, config, split, prepared):
    created = reused = 0
    for index, item, row in prepared:
        identity = {"hub_dataset": "metr-evals/malt-public", "hub_config": config,
                    "hub_split": split, "hub_row": index}
        if Resume.objects.filter(workspace=workspace, **{f"metadata__{key}": value for key, value in identity.items()}).exists():
            reused += 1
            continue
        snapshot = json.dumps({"workspace": str(workspace.pk), "dataset": "metr-evals/malt-public",
                               "config": config, "split": split, "row_idx": index, "row": row}, ensure_ascii=False).encode()
        if len(snapshot) > MAX_FILE_BYTES:
            raise ValueError(f"MALT row {index} exceeds 20 MB; import a smaller row.")
        digest = hashlib.sha256(snapshot).hexdigest()
        filename = f"malt-public-{config.replace('/', '_')}-{split.replace('/', '_')}-{index}.json"
        source = SourceImport.objects.create(sha256=digest, filename=filename,
                                             original_file=snapshot, row_count=1)
        resume = Resume.objects.create(workspace=workspace,
            source_key=f"malt:{workspace.pk}:{config}:{split}:{index}", name=item["name"],
            filename=filename, resume_text=item["text"], extracted_text=item["text"], metadata=item["metadata"])
        SourceRecord.objects.create(source=source, resume=resume, row_number=1,
                                    raw={"row_idx": index, "row": row})
        created += 1
    return created, reused

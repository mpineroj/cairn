"""Seed packs: the same starting rubric and sources copied into each study participant's own workspaces.

A pack is a directory with a `seed.json` manifest:

    {"version": "pilot-v1",
     "workspaces": [
        {"kind": "resume", "name": "Resume screening", "sources": "resumes",
         "criteria": [{"name": "...", "instruction": "...", "weight": "medium"}]},
        {"kind": "evidence", "name": "Evidence screening", "sources": "studies.csv",
         "criteria": [...], "ai_formatting": false}]}

Resume sources are a directory of .txt, .md, .pdf, or .docx files, copied in file-name order. Evidence
sources are an Elicit CSV with Title and Abstract columns, copied in row order. An evidence workspace can
set `"text_scope": "full_text"` and supply Title and Full Text columns for every row. Every participant receives
identical text. The pack's version and content fingerprint are saved on each workspace and frozen into
every pilot. AI formatting is off unless a workspace sets `"ai_formatting": true`, so participants are not
shown differently formatted layouts of the same resume. Pilots show the first N sources in pack order; a workspace
can set `"order": "routed"` to use the app's routing instead (random first source, then the participant chooses).
"""
import hashlib
import json
import re
from pathlib import Path

from django.db import transaction

from .imports import MAX_FILE_BYTES, MAX_TEXT_CHARS, elicit_records, extract_resume
from .models import WORKSPACE_KINDS, Criterion, CriterionRevision, Participant, Resume, Workspace
from .trajectories import load_rows
from .services import validate_revision

VERSION = re.compile(r"[A-Za-z0-9._-]{1,40}")
RESUME_SUFFIXES = {".txt", ".md", ".pdf", ".docx"}


def _inside(root, relative):
    path = (root / relative).resolve()
    if root != path and root not in path.parents:
        raise ValueError(f"{relative}: seed sources must stay inside the seed pack.")
    return path


def _resume_sources(path):
    if not path.is_dir():
        raise ValueError(f"{path.name}: resume sources must be a directory.")
    files = sorted(p for p in path.iterdir() if p.is_file() and p.suffix.lower() in RESUME_SUFFIXES)
    if not files:
        raise ValueError(f"{path.name}: no .txt, .md, .pdf, or .docx resumes found.")
    sources, digest = [], hashlib.sha256()
    for file in files:
        content = file.read_bytes()
        if len(content) > MAX_FILE_BYTES:
            raise ValueError(f"{file.name}: file exceeds the 20 MB limit.")
        digest.update(file.name.encode() + b"\0" + hashlib.sha256(content).digest())
        if file.suffix.lower() in {".txt", ".md"}:
            text = content.decode("utf-8-sig").replace("\x00", "").strip()
            if not text or len(text) > MAX_TEXT_CHARS:
                raise ValueError(f"{file.name}: text must contain 1–{MAX_TEXT_CHARS:,} characters.")
        else:
            text = extract_resume(file, content)
        # A leading ordering prefix such as "01-" sets the order but is not part of the display name.
        name = re.sub(r"^\d+[-_ ]+", "", file.stem).replace("_", " ").strip() or file.stem
        sources.append({"slug": file.stem, "name": name, "filename": file.name,
                        "text": text, "metadata": {}})
    return sources, digest.hexdigest()


def _evidence_sources(path, text_scope="abstract"):
    if not path.is_file():
        raise ValueError(f"{path.name}: evidence sources must be an Elicit CSV file.")
    content = path.read_bytes()
    sources = []
    for number, record in enumerate(elicit_records(content, require_abstract=text_scope == "abstract"), 1):
        text = record["abstract"]
        metadata = record["metadata"]
        if text_scope == "full_text":
            text = record["raw"].get("Full Text", "").strip()
            if not text or len(text) > MAX_TEXT_CHARS:
                raise ValueError(f"Row {number} needs 1–{MAX_TEXT_CHARS:,} full-text characters in the Full Text column.")
            metadata = {**metadata, "text_scope": "full_text"}
        sources.append({"slug": hashlib.sha256(json.dumps([record["title"], text], ensure_ascii=False).encode()).hexdigest()[:16],
                        "name": record["title"], "filename": "", "text": text, "metadata": metadata})
    return sources, hashlib.sha256(content).hexdigest()


def _trajectory_sources(path):
    rows, digest, _ = load_rows(path)
    return [{"slug": f"{index:04d}-{digest[:12]}", "name": item["name"], "filename": path.name,
             "text": item["text"], "metadata": item["metadata"]}
            for index, (item, _) in enumerate(rows, 1)], digest


def load_pack(path, *, allow_empty_criteria=False):
    """Read and validate a whole pack before anything is written."""
    root = Path(path).resolve()
    manifest_path = root / "seed.json"
    try:
        manifest_bytes = manifest_path.read_bytes()
        manifest = json.loads(manifest_bytes)
    except FileNotFoundError:
        raise ValueError(f"{root}: a seed pack needs a seed.json manifest.") from None
    except ValueError:
        raise ValueError("seed.json is not valid JSON.") from None
    version = manifest.get("version") if isinstance(manifest, dict) else None
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise ValueError("seed.json needs a version of 1–40 letters, digits, dots, dashes, or underscores.")
    specs = manifest.get("workspaces")
    if not isinstance(specs, list) or not specs:
        raise ValueError("seed.json needs at least one workspace.")
    kinds = [spec.get("kind") if isinstance(spec, dict) else None for spec in specs]
    if any(kind not in dict(WORKSPACE_KINDS) for kind in kinds) or len(set(kinds)) != len(kinds):
        raise ValueError("Each seed workspace needs a distinct kind: resume, evidence, or trajectory.")
    fingerprint = hashlib.sha256(manifest_bytes)
    workspaces = []
    for spec in specs:
        kind = spec["kind"]
        criteria = spec.get("criteria")
        if not isinstance(criteria, list) or (not criteria and not allow_empty_criteria) or not all(isinstance(c, dict) for c in criteria):
            raise ValueError(f"The {kind} seed workspace needs at least one criterion.")
        criteria = [validate_revision({**c, "strict": True}) for c in criteria]
        relative = spec.get("sources")
        if not isinstance(relative, str) or not relative:
            raise ValueError(f"The {kind} seed workspace needs a sources path.")
        text_scope = spec.get("text_scope", "abstract")
        if text_scope not in ("abstract", "full_text") or (kind != "evidence" and text_scope != "abstract"):
            raise ValueError("text_scope must be abstract or full_text, and full_text requires an evidence workspace.")
        source_path = _inside(root, relative)
        sources, digest = (_evidence_sources(source_path, text_scope) if kind == "evidence" else
                           {"resume": _resume_sources, "trajectory": _trajectory_sources}[kind](source_path))
        fingerprint.update(digest.encode())
        name = spec.get("name", dict(WORKSPACE_KINDS)[kind])
        if not isinstance(name, str) or not name.strip() or len(name) > 200:
            raise ValueError(f"The {kind} seed workspace name must contain 1–200 characters.")
        ai_formatting = spec.get("ai_formatting", False)
        if type(ai_formatting) is not bool:
            raise ValueError("ai_formatting must be true or false.")
        order = spec.get("order", "fixed")
        if order not in ("fixed", "routed"):
            raise ValueError("order must be fixed or routed.")
        workspaces.append({"kind": kind, "name": name.strip(), "criteria": criteria, "sources": sources,
                           "ai_formatting": ai_formatting, "order": order, "text_scope": text_scope})
    return {"version": version, "fingerprint": fingerprint.hexdigest(), "workspaces": workspaces}


@transaction.atomic
def seed_participant(user, pack):
    """Mark the account as a participant and copy every pack workspace into it, in manifest order."""
    if Workspace.objects.filter(owner=user).exists():
        raise ValueError(f"{user.username} already has workspaces; seed packs are copied only into new accounts.")
    Participant.objects.create(user=user, seed_version=pack["version"], seed_fingerprint=pack["fingerprint"])
    for spec in pack["workspaces"]:
        workspace = Workspace.objects.create(owner=user, kind=spec["kind"], name=spec["name"], seed={
            "version": pack["version"], "fingerprint": pack["fingerprint"], "ai_formatting": spec["ai_formatting"],
            "order": spec["order"], **({"text_scope": "full_text"} if spec["text_scope"] == "full_text" else {})})
        for values in spec["criteria"]:
            CriterionRevision.objects.create(criterion=Criterion.objects.create(workspace=workspace), version=1, **values)
        for position, source in enumerate(spec["sources"]):
            # The zero-padded position keeps pilots in pack order; the username keeps copies distinct.
            Resume.objects.create(
                workspace=workspace, source_key=f"seed:{user.username}:{spec['kind']}:{position:04d}:{source['slug']}"[:512],
                name=source["name"], filename=source["filename"], resume_text=source["text"],
                extracted_text=source["text"], metadata=source["metadata"])
    return [w for w in Workspace.objects.filter(owner=user).order_by("created_at")]

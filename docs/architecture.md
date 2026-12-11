# Cairn architecture

A React interface calls a Django JSON API. Django and one sequential queue worker share SQLite. Local state lives under `.local/`; the hosted container mounts its database and runtime files at `/var/data`.

| Module | Responsibility |
| --- | --- |
| `screening/models.py` | Workspaces, source records, criterion revisions, frozen pilots, judgments, discussions, and model attempts. |
| `screening/views.py` | Session handling and workspace-scoped API access. |
| `screening/public_demo.py` | Guest provisioning, isolated CSV imports, and durable request budgets. |
| `screening/runs.py` | Freeze rubric and source inputs; reveal model results only after independent judgment. |
| `screening/prompts.py` | Versioned screening and discussion instructions, structured schemas, and citation resolution. |
| `screening/providers/openai.py` | A single outbound API boundary with bounded requests and sanitized errors. |
| `screening/worker.py` | Claim queued attempts, perform provider calls outside database transactions, and save results. |
| `screening/question_views.py` | Versioned review questions and inspectable criterion drafts. |
| `screening/signal_refinement.py` | Propose a revised rubric from the pilot's recorded evidence and discussion. |
| `frontend/src/features/` | Reading, annotation, judgment, discussion, and rubric review interfaces. |
| `deploy/serve.py` | Supervise the web server and worker together on the single persistent disk. |

## Judgment and evidence boundaries

A pilot freezes the active rubric revisions, source text, prompt version, and model settings. Later library or rubric edits do not change those inputs. The API does not serialize model assessments or model discussion replies until the reviewer submits an independent judgment. Original judgments remain distinct from subsequent overrides.

Citations are resolved against frozen source text. Exact quotation matching checks textual provenance, not the validity of an interpretation. Numbered passage references are used for supported screening prompts; discussion quotations retain their own validation path.

## Visitor isolation and hosted operation

Each guest receives a separate user and copied paper workspace. API lookups are scoped to the authenticated user's active workspace. CSV deduplication includes the workspace identifier, so one visitor's import cannot suppress another visitor's copy.

All model requests pass through one budget check before network dispatch. Reservations are atomic across the web and worker processes and are retained after failed or uncertain provider attempts. There are per-account, daily, and total request limits as well as payload and output-token bounds. These are not dollar-denominated billing caps.

Production disables local automatic sign-in, credential editing, simulated providers, scripted presentation launches, and research-event logging. Authentication and saved work still require server-side persistence. See [deployment](DEPLOYMENT.md) for configuration and [local workflow](LOCAL-WORKFLOW.md) for development and study-account operation.

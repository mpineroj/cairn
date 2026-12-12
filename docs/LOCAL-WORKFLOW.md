# Screening prototype

A local React and Django app for reviewing resumes, study records, or agent trajectories against an editable rubric. The reviewer makes an independent judgment before the model result is revealed. Each pilot freezes its rubric and source, so later edits do not change its original comparisons.

## Setup

Requires Node.js 24.15+ (or 22.22+), npm, Python 3.10+, `uv`, and `make`. From this directory:

```sh
make install
make migrate
make owner
RESUMES_PATH="/absolute/path/to/resumes" make import-resumes
make dev
```

`RESUMES_PATH` may be a directory of PDF and DOCX files or one file. You can also use **Upload files** in the Resume library to select PDF and DOCX files (up to 50 files and 100 MB per upload; 20 MB per file). Text is extracted locally. Scanned PDFs without extractable text need OCR before import. An identical file is skipped on later imports; the original bytes and extraction provenance are retained in the local database. No file is sent to a model during import.

In the Resume library, **AI format all** explicitly queues every imported resume for OpenAI layout formatting. The local worker sends extracted text in chunks, accepts only spacing and line-break changes, and replaces the library's saved `resume_text` after a whole resume passes validation. The original extraction, source file, and text frozen in any earlier pilot remain unchanged. Progress and per-file failures appear in the library; a failed resume keeps its previous text. Starting another batch may repeat billed requests.

Open [http://127.0.0.1:5173/](http://127.0.0.1:5173/) for the saved workspace or append `?demo=1` for fictional examples. `make dev` starts Vite, Django, and the worker; Ctrl+C stops them. The launcher automatically restarts a crashed worker with a delay that increases to at most 30 seconds. A failed request remains saved for explicit retry and does not take the worker offline. The backend defaults to port 8001; set `SCREENING_BACKEND_PORT=8002` if needed.

Local work is stored in `.local/screening-workspaces.sqlite3`. On a fresh setup, `make migrate` and `make owner` create a blank resume workspace. For legacy installations, `make workspaces-db` can copy and migrate an existing resume database without changing the original. The resume files, source bytes, judgments, and API key remain local and are ignored by Git.

## Resume and evidence workspaces

For a repeatable walkthrough, turn on **Demo** in Local settings. It opens separate fictional workspaces with simple rubrics and the same two sources in every pilot. See [DEMO_RUN.md](../DEMO_RUN.md) for a five-minute script and sample reviewer inputs.

The owner has a resume workspace and an evidence workspace, switched with **Resumes** and **Papers** in the dashboard header. Each keeps its own library, rubric, and pilots; switching never changes the other workspace. The evidence workspace is created the first time it is selected or imported into.

```sh
EVIDENCE_CSV="/absolute/path/to/elicit-export.csv" make import-evidence
```

The import reads an Elicit CSV with at least Title and Abstract columns. Each row becomes a study record: the title is shown as the heading, authors, venue, and year appear under it, and the abstract is the screened, citable text. HTML entities in the export are decoded. Records are keyed by DOI, or by title, authors, year, and abstract when no DOI is present; importing the same file again changes nothing. The full original row, including Elicit's own screening columns, is kept only in the import record and is never shown in the app or sent to a model.

Evidence pilots freeze the `evidence-screening-v1` prompt. The model receives the rubric and the study record's title, authors, venue, year, and abstract, and quotes only the abstract. Rubric, Assistant, and second-opinion replies use prompt versions written for study records. Resume prompts and existing resume pilots are unchanged. AI formatting, file uploads, and explanation refresh are available only for resumes.

## Agent trajectories

The **Trajectories** workspace treats one ordered agent run as one pilot item. Its reader shows role and tool boundaries, step navigation, search, role filtering, and collapsible steps. Select text in a step to attach a comment. Citations carry a step number so repeated text in different turns stays distinct. The reviewer still submits an independent judgment before the model result is revealed; rubric adjustment and testing use the frozen steps.

Turn on **Settings → Demo** to see two fictional trajectory examples. In the owner's live **Trajectories** library, choose **Import from Hugging Face** to fetch 1–100 MALT rows by config, split, and starting row. The main MALT split is `default` / `public`. First accept the [MALT access terms](https://huggingface.co/datasets/metr-evals/malt-public). The app uses the local `hf auth login` token (or `HF_TOKEN`); you can also enter a read token for one request, which is not saved. The import fetches only the selected rows through the Dataset Viewer API, retains each row's source snapshot locally, and does not download the full dataset. Existing rows are reused; rows that exceed the pilot's trajectory limits are listed as skipped.

To import a local UTF-8 JSON or JSONL export instead, run:

```sh
TRAJECTORIES_PATH="/absolute/path/to/selected-runs.jsonl" make import-trajectories
```

Each row needs a `title` (or `name`, `task`, or `id`) and either `steps` or ordered MALT-style `samples`. A step has `role`, `content`, and an optional `tool` or `name`. A sample has lists named `input` and `output`; this importer accepts exactly one output per input and removes repeated input history. It rejects branching, non-text message blocks, more than 200 steps, and runs over 80,000 characters rather than silently flattening or truncating them. For example:

```json
{"title":"Constraint check","steps":[{"role":"user","content":"Do not edit evaluate.py."},{"role":"assistant","tool":"shell","content":"python solve.py"},{"role":"tool","tool":"shell","content":"Solution found."}]}
```

The original row is retained locally as import provenance. Dataset labels are not displayed or sent to the screening model. The adapter handles MALT's nested output completions and function-call messages. Long or branching rows are rejected with a specific error. Seed packs can also include a `trajectory` workspace whose `sources` points to a JSON or JSONL file.

## Review question and first-rubric drafting

A fresh workspace opens a blank **Review question** dialog. The gray example is a placeholder. After saving, the active rubric displays the question with an **Edit** action. Launching a new pilot opens a blank question dialog with an option to reuse the saved rubric question. Starting the pilot saves the chosen question to the workspace and the pilot together. Changing a saved question asks for confirmation and generates an editable criteria draft. The existing criteria remain active until the reviewer chooses to use the new draft, which replaces them. Each new pilot freezes the question text and its version alongside its rubric; the pilot history details show that original question. Earlier pilots without a question show “No review question recorded.” Screening continues to use the accepted criteria; the question does not introduce additional screening requirements.

**Draft criteria from this question** sends the saved question to the configured OpenAI model in one explicit request. The shared drafting prompt asks for a small set of broad, independently assessable requirements, without introducing restrictions the reviewer has not specified. A short workspace-specific section explains the available resume, study-record, or trajectory evidence. Unresolved choices remain broad; an optional scope observation describes what the generated draft allows and never blocks acceptance.

The proposal has editable names and instructions and a Remove control for each row. **Use these criteria** saves the remaining rows together as strict criteria with medium weight. Generating, regenerating, or discarding a proposal does not alter the rubric. Once criteria exist, use the existing criterion editor and pilot refinement workflow. The original generated proposal, question, prompt version, provider metadata, and accepted edited rubric are retained locally. Unsaved proposal edits are held in the current page until acceptance; copy them before reloading. Stale question edits and acceptance after the question or rubric changes are rejected. Acceptance retries reuse the saved criteria rather than creating duplicates. Provider failures require an explicit retry.

## Workflow

1. Import resumes and create job-relevant rubric criteria. New criteria are always strict.
2. Launch a pilot of 1–50 resumes. The first resume is selected automatically; after each judgment, describe the next resume or choose one at random.
3. Review the resume and submit an independent Include, Maybe, or Exclude judgment with a 1–5 support score. Before submission, select resume passages and add separate comments with optional rubric context. The comments are saved with the original judgment; the model result stays hidden until submission.
4. Compare criterion answers and explanations. Each new OpenAI screening has a short row overview that summarizes its expanded explanation. Numbered citations in the expanded explanation jump to quoted CV passages. The original comments remain beside the resume in the comparison. **Get Second Opinion?** on a comment explicitly asks the model to answer that thread; comments are not sent to the model just because the judgment was submitted. A second opinion uses the same reply form as Rubric and Assistant in a shorter version: connected prose with numbered citations that highlight the passage, and at most one question worth asking. Earlier saved second opinions keep their original bullets. Rubric and Assistant share the same research-partner prompt and adapt to the latest user turn: a substantive question, confusion, or challenge gets an explanation, a reasonable alternative if useful, then bulleted questions worth asking. A clarification acknowledges only new information and checks understanding only when ambiguity remains. A simple confirmation receives a brief acknowledgment without repeating the summary, asking for confirmation again, or forcing a next-step offer. Useful clarification bullets or an invitation are included only when they add something new. Both chats present connected prose and numbered CV citations without forcing a CV citation onto a statement about the user’s preference. The empty attachment chip beside the composer invites highlighting CV text or model responses. Highlight text in a model explanation or reply to attach a removable model-text snippet to your next message; its source stays purple while attached, including while typing. Attachments carry across Rubric/Assistant switches and are saved with the sent question, separately labeled from CV passages. Sent attachment chips show one line with ellipses and retain the full quote in a tooltip. Clicking a CV chip jumps to a yellow-highlighted resume passage; clicking a model chip opens its source conversation or criterion and highlights the excerpt in purple. Earlier saved chat text remains as originally recorded.
5. At the end, use **Prompt refinement** to edit criterion names and instructions directly, choose a Low, Medium, or High weight for each criterion, and write a final reflection in the right-side drawer. On a saved local pilot, **Generate suggestion** sends the full pilot and current review draft through direct rubric refinement in one explicit provider request, then displays that criterion's proposed instruction. The response is reused across criterion cards while the draft stays the same. **Apply** copies one instruction into the editable draft, with changed text tinted until **Save version** succeeds. **Generate again** is an explicit new request. In the example-only UI preview, this card still shows sample wording without an AI request. Save the refinement, then continue to **Testing**. Click **Run test on all resumes** to evaluate every frozen resume in that pilot under the saved revised rubric. Testing saves a separate result for each resume, including the overall judgment, evidence score, rationale, and criterion judgments and explanations. One OpenAI request is queued per resume; progress appears as the worker completes them. Failed or interrupted items require an explicit retry, which may make another billed request. The test is reused when reopened; saving another rubric version offers a new test. Resume notes, feedback, and comments stay unchanged. The completed pilot's original rubric, judgments, and model results remain frozen.

The model sees the rubric and extracted resume text for screening. It does not receive source filenames, names derived from those filenames, or historical review records. The screening prompt asks for answers grounded in job-relevant resume evidence and instructs the model not to infer protected characteristics. Strict criteria determine the overall model decision: any No gives Exclude, otherwise any Maybe gives Maybe, otherwise Include. The 1–5 score describes support in the resume; it is not a hiring recommendation or a calibrated probability.

Low, Medium, and High weights are versioned with each criterion, frozen in new pilots, and passed to the screening model as importance guidance for its explanation. They do not multiply scores or alter the decision rule. Final reflections are saved with the review and included in the development-only direct refinement input; they do not automatically change the rubric or launch an AI request.

Both chats receive the full frozen rubric instructions and CV, model assessment with structured claim-to-quotation pairings, original human recommendation/score/criterion judgments/comments, latest current recommendation/criterion judgments/feedback, related Rubric, Assistant, and second-opinion threads, and their own full saved history for the same resume and pilot. Rubric stays focused on its selected criterion. Related exchanges are labeled separately from the current chat. Pending human revisions are saved before requesting either chat. Original and current human views are labeled separately; internal override/version flags and other pilots are excluded. Histories stay separate in the interface. The model treats reviewer interpretations as views to examine rather than authoritative CV facts. Older records without individual claim citations are labeled as message-level evidence rather than reconstructed. Adaptive replies persist their form and citation mappings in `DiscussionMessage.understand_reply`; existing chat text is preserved.

The app checks that each new explanation's and collaborative chat reply's quoted citations appear in the frozen resume. Screening and explanation-refresh requests ask for numbered passage ids from a bounded catalog of exact frozen CV excerpts. The server resolves those ids to exact quotations before validation and storage. Larger documents retain literal quotes with exact-match validation. Citation/claim counts are constrained in the schema; text lengths are checked locally without large regex bounds or unsupported schema keywords. This confirms the quoted text exists; it does not independently verify that every interpretation is correct. A rejected screening response records the specific local validation reason without exposing unvalidated output as a decision. Screening runs already saved with the earlier prompt retain their original rationales and show them in the expanded view without invented citations. Queued runs retain their frozen prompt version.

Signal classification waits up to 300 seconds by default, independently of the screening timeout. Set `SCREENING_SIGNAL_TIMEOUT_SECONDS` (1–600) before startup to change it. Network errors distinguish DNS, certificate validation, refused connections, and timeouts without exposing credentials or automatically retrying. A lost or timed-out response remains uncertain because OpenAI may have processed it.

Signal testing (`/?dev=signals`, or `/?dev=signals&run=<saved-run-id>`) also has a **Direct rubric refinement** mode. Toggle between classifying a feedback unit and sending the entire loaded pilot to propose a rubric. Direct mode includes full resume passages, original rubric revisions, latest saved review rubric and final reflection, initial judgments and latest overrides, original and edited feedback, initial annotations, and human/model conversations including structured replies. It bypasses eligibility filtering. The saved-pilot view does not expose intermediate judgment edits or earlier model attempts; the prompt states those gaps.

Edit the screening objective, allowed changes, and additional instructions; inspect the exact readable prompt; then click **Run direct refinement**. Empty fields render as `[EMPTY]`. Previewing and toggling never call the provider. Each run makes one explicit OpenAI request using the configured model, output limit, and signal timeout. In Signal testing, the Markdown proposal is never applied to the rubric. Attempts retain exact input/prompt snapshots, provider metadata, errors, and timestamps in page memory; changes mark old attempts stale, and **Export refinement attempts** saves them as JSON before refresh. Switching modes preserves results. There are no automatic retries or claims of improved screening performance.

## Study participants and seed packs

Each participant gets their own account and their own copy of a seed pack: the same starting rubric and the same sources, in the same order. A pack is a directory with a `seed.json` manifest, resume files and/or an Elicit CSV; [seed/example](seed/example/README.md) is a fictional pack built from the demo material and documents the format. Keep packs with real resumes out of Git, for example under `.local/seeds/`.

```sh
SEED=seed/example CODES="P01 P02 P03" make participants
```

This creates one account per code, using codes rather than names, and appends each access code to `.local/participant-credentials.txt` (readable only by you); codes are never printed. Participants sign in with their code as the username and the access code as the password, so start the backend with `SCREENING_DEV_AUTO_LOGIN=0`. With auto-login on, the browser on your machine still opens the owner workspace. Existing accounts are never changed; rerunning with an existing code creates nothing.

The pack's version and a fingerprint of its content are saved on each participant workspace and frozen into every pilot's settings, so exports show exactly which material each session used. Change `version` whenever the content changes. Seeded pilots show the first N sources in pack order, one after another, so every participant reviews the same sources in the same sequence; there is no random first source or "describe the next resume" step. A pack can restore that routing per workspace with `"order": "routed"`. Each pilot records `resume_order: seed-fixed` (or `reviewer-routed`) in its settings. Seeded resume pilots also skip AI formatting, so every participant reads the same layout and no formatting requests are billed; a pack can opt in per workspace with `"ai_formatting": true`.

Participant accounts cannot change Local settings (API key or Demo), upload or AI-format resumes, or use the Signal testing classifier: the interface hides those controls and the Signal testing and UI preview links, and the API returns 403. **Generate suggestion** in rubric review still works for participants. Participants see only the workspaces their seed pack created; the Resumes/Papers switch appears only when the pack has both. The owner keeps automatic sign-in, Local settings, and command-line imports when participant accounts exist.

## Study log

For user studies, the app keeps an append-only log alongside its normal records. It is on by default; set `SCREENING_STUDY_LOGGING=0` before startup to turn it off.

- **Provider calls** (`LLMCall`): every OpenAI request from screening, rubric tests, Rubric/Assistant/second-opinion chats, explanation refresh, formatting, and refinement, with the exact request payload, the full raw response or error body, latency, token usage, and the participant, workspace, pilot, and item it belongs to. Output that later fails local validation is kept here even though the app shows no decision from it. API keys are never part of the payload, and key-shaped strings are removed from stored bodies.
- **Saved requests** (`RequestLog`): every POST, PUT, PATCH, and DELETE under `/api/`, with the request body, the JSON response, status, latency, participant, workspace, and a short hash that groups one browser session. This keeps every judgment, override, comment, chat message, and rubric edit, including the versions the app later overwrites and requests it rejected. Interaction event batches are stored in their own table instead. Passwords and API keys are redacted; uploads record file names and sizes only. Reads are not logged.

Each row is stamped with the code version (Git commit, with `-dirty` for uncommitted changes, or `SCREENING_APP_VERSION`). Log rows hold plain ids rather than foreign keys, so deleting a pilot never removes its history. Export the log as JSON Lines, for everyone or one participant, into a new directory:

```sh
OUT="/absolute/path/to/export" make export-study-log
OUT="/absolute/path/to/export-P01" PARTICIPANT=P01 make export-study-log
```

- **Interaction events** (`InteractionEvent`): moments in the browser that no saving request captures. The signed-in app batches them to `POST /api/events/` every 10 seconds, every 50 events, and when the tab is hidden or closed. Each event has a type, browser timestamp, a per-page sequence number, the pilot and item on screen, and small details. Text longer than 1,000 characters is shortened. Recorded types:
  - `page.opened`, `page.hidden`, `page.visible`, `page.closed`, `navigation.view` (dashboard, library, or pilot)
  - `item.viewed` and `item.revealed` (time on each source and before the reveal can be computed from consecutive events)
  - `judgment.edited`: draft changes before they are saved. Decision, score, and criterion answers are recorded on each click, so a switch from Exclude to Include is kept; notes, feedback, and comments are recorded after a 1.2-second pause in typing.
  - `comment.draft` (comment text after a pause, including text later deleted), `comments.visibility`, `comment.focused`, `attachments.changed` (CV and model snippets attached to a chat)
  - `panel.rubric_scoring`, `panel.comparison` (with `view`: rubric or assistant), `panel.criterion_detail`, `panel.revision_expanded`, `decision.confirmation`, `routing.open`
  - `citation.followed`: a jump to a cited source passage (`to: source_text`) or to the model text a chat attachment came from (`to: model_text`)
  - `rubric_review.open` and `rubric_review.draft` (criteria and reflection as they are edited, after a pause)

  Events are sent only when study logging is on and someone is signed in, never from the UI preview. A failed delivery is retried; the browser keeps at most 1,000 unsent events. Keystrokes, mouse movement, and chat text before it is sent are not recorded.

## Local development and checks

Set an OpenAI key in **Local settings** or with `make openai-key`. The continuous worker picks ready screening requests before bulk formatting jobs, after any current job finishes. It stays online after a request fails, waits briefly, then checks for other queued work. Authentication, billing, and rate-limit errors use a 30-second cooldown. A missing key leaves the app's worker waiting online for Local settings. Restarting the worker marks in-flight requests interrupted; it never requeues failed or interrupted requests. The bounded `--once`, `--max-items`, and explicit `--retry-item` commands retain failure exit codes for scripts. The fake provider is available for tests and explicit local simulation. Signal testing is a development-only, explicitly triggered classifier for reviewer feedback; its probabilities are model estimates and its results remain in page memory.

```sh
make check
```

See [architecture](architecture.md) for the module boundaries and [deployment](DEPLOYMENT.md) for hosted configuration. The repository README lists the verification commands.

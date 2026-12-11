# LLM participant pilot experiment

Scripts for preparing review datasets, drafting screening rubrics, and evaluating model judgments against held-out inclusion labels. These tools support the computational investigation described in the companion paper. Datasets and local run outputs must be obtained or generated separately.

Most experiment scripts use only the Python standard library. The PDF recovery command uses the backend's `pypdf` dependency to check that downloaded files contain the expected study. Generated data goes under `.local/`, which git ignores.

## Seed pack from a SYNERGY review

`synergy_to_seed.py` turns one review from [SYNERGY](https://github.com/asreview/synergy-dataset) (tag `synergy_plus_v3.0`) into a seed pack for the app. The gold labels and the held-out studies are written separately, outside the pack.

```sh
make experiment-seed REVIEW=Brons_2024            # seed 0, 30% held out, title/abstract labels
make experiment-seed REVIEW=Brons_2024 SPLIT=1    # another split (seed)
python3 experiment/synergy_to_seed.py --help      # all options
```

Output in `.local/experiments/<review>-s<seed>/`:

| Path | Contents |
|---|---|
| `pack/seed.json`, `pack/studies.csv` | The workspace to load with `make participants`. It has no labels. |
| `gold/dev.csv` | Label for each pack study, by position in `studies.csv` |
| `gold/heldout.csv` | Held-out studies with their text and labels, for evaluation only |
| `manifest.json` | Source, label column, seed, pool counts, abstract sources and dropped records |

Notes:

- **Gold label:** SYNERGY's title/abstract-stage column (`label_abstract_included`) by default, because the participant screens titles and abstracts. `--label final` uses the decision after full-text review.
- **Missing abstracts:** they are looked up by DOI in Semantic Scholar, then Europe PMC, then Crossref. Every answer is cached in `.local/synergy-cache/<ref>/<review>/backfill.json`, so reruns make no network requests and give byte-identical output. Records that still have no abstract are dropped and counted in the manifest. `--no-backfill` skips the lookup.
- **Split:** stratified by label, and it depends only on `--seed`.
- **Starting criteria:** without `--criteria`, the pack starts from the published eligibility criteria as a single criterion, which is the upper-bound condition. For the main conditions, pass a JSON list of `{name, instruction, weight}`.
- **Existing output:** the converter refuses to overwrite a folder that already has a manifest.

## Contamination recall check

`recall_check.py` gives each model only the review's title and asks whether it recognizes the review, what its eligibility criteria were, and which studies it included. The listed studies are matched by title against every labeled record in the review. Hits spread over included and excluded records like the pool suggest knowledge of the topic. Hits concentrated on included records suggest the review itself was memorized.

```sh
make experiment-recall REVIEW=Brons_2024                          # Opus 5.5 and gpt-6-sol, 3 samples each
make experiment-recall REVIEW=Brons_2024 ARGS="--models claude-opus-5-5 --samples 1"
```

Keys: `ANTHROPIC_API_KEY` or `.local/anthropic-api-key`, and `OPENAI_API_KEY` or `.local/openai-api-key` (`make openai-key`). Results go to `.local/experiments/recall/<review>/`, one JSON file per sample plus `summary.json`. No refusal fallback is enabled, so every answer comes from the model named.

## Starting rubrics

`draft_rubric.py` builds the frozen starting rubrics. It splits the published criteria into named criteria, then for each subset size draws distinct subsets of names, seeded by review and size. The participant model (Opus 5.5 by default) sees only the review title and the sampled names and writes a definition for each. Each rubric gets its own seed pack, with the same studies and order as the base pack.

```sh
make experiment-rubric REVIEW=Brons_2024                     # sizes 2 3 4, 3 subsets each
make experiment-rubric REVIEW=Brons_2024 ARGS="--sizes 5 --reps 1"
SEED=.local/experiments/Brons_2024-s0/rubrics/k2-r0/pack CODES="A02" make participants
```

When the published criteria aren't a numbered list paired by number, put a hand mapping in `experiment/criteria/<review>.json` (`{"criteria": [{name, include, exclude}]}`); the drafter uses it in place of parsing. A rubric folder that already exists is never redrafted, so reruns only add missing rubrics. `draft.json` records the sampled and omitted names, the published text of each criterion, the prompt and the model's answer. `rubrics/index.json` lists every rubric.

## Rubric viewer

`render_rubrics.py` builds a self-contained page for inspecting the drafted rubrics: `.local/experiments/<review>-s<seed>/rubrics/viewer.html`. For each rubric it shows, word for word, everything the participant received (system prompt and user message) next to the rubric it wrote, plus the raw response and usage. The published criteria and the names left out stay hidden behind **Show answer key**. Each rubric has its own link (`viewer.html#k2-r1`); the arrow keys move between rubrics.

```sh
make experiment-viewer REVIEW=Brons_2024
```

Rerun it after drafting new rubrics.

## Held-out evaluation

`manage.py evaluate_heldout` screens the held-out studies with one rubric through the app's own screening code (same prompt, model settings, validation and strict aggregation as a pilot) and scores the decisions against the gold labels. `eval_summary.py` runs it for every rubric of a split (`published` and `k*-r*`) and prints one table.

```sh
make experiment-rubric REVIEW=Brons_2024 ARGS=--published   # the authors' criteria as a rubric (no model call)
make experiment-eval REVIEW=Brons_2024                       # evaluate every rubric, then summarize
python3 experiment/eval_summary.py Brons_2024                # summary only
```

Each evaluation lives in `.local/experiments/<review>-s<seed>/eval/<rubric>/`: `rubric.json` (frozen criteria and settings), `results.jsonl` (full model result per study) and `metrics.json`. Reruns skip studies already screened and retry failures. Calls are logged in the study log with source `heldout_eval`. The main result is recall of final includes (papers in the review after full text) with workload, the share of studies sent on to full text (Include or Maybe); agreement with the abstract-stage labels is secondary, and the authors' own abstract-stage screening is the reference row. Gold files carry both `abstract_label` and `final_label`; a rerun rescores saved decisions with the current labels.

## Load a pack for a participant

```sh
make install migrate owner
SEED=.local/experiments/Brons_2024-s0/pack CODES="A01" make participants
```

## Recover public full-text PDFs

For the full-text study, `fulltext_manifest.py` draws from the original final-labeled SYNERGY pool, including records without abstracts. It uses the same seeded 30% held-out split by final label, then selects every held-out final include, enough other held-out papers to make 200, and 200 stratified development papers. The selected 400 are written to `fulltext/selection.csv` with labels; `fulltext/manifest.csv` holds retrieval links. Selection precedes any availability check. The earlier abstract-stage pack and evaluation remain separate.

```sh
python3 experiment/fulltext_manifest.py Cozim-Melges_2024
python3 experiment/fulltext_manifest.py Cozim-Melges_2024 --skip-head  # refresh public links without probing every link
python3 experiment/fulltext_manifest.py Cozim-Melges_2024 --offline  # selection and cached links, no network
```

The current manifest was refreshed against Europe PMC and Semantic Scholar with `--skip-head`; this does not change the selected IDs. Source lookup progress is saved every 25 papers. HEAD statuses in the manifest are historical checks for unchanged links, so use the recovery and extraction audits for actual coverage. Earlier PDFs remain in `fulltext/files/` and are reused by OpenAlex ID when they overlap the redrawn sample. After `fulltext_download.py`, try additional public links for papers still missing full text:

```sh
make experiment-fulltext-recover REVIEW=Cozim-Melges_2024
make experiment-fulltext-recover REVIEW=Cozim-Melges_2024 ARGS="--limit 20"
make experiment-fulltext-recover REVIEW=Cozim-Melges_2024 ARGS="--ids W3165183096 W2043585850"
```

`fulltext_recover.py` tries the manifest's preferred URL, other cached OpenAlex and Semantic Scholar PDF URLs, and PDF links in public landing pages. It uses unauthenticated HTTP requests only. A PDF is saved to `fulltext/files/` only when it parses, its first two pages contain enough of the study title, and at least 500 words can be extracted. Obvious supplementary PDF URLs are skipped. Each paper is capped at seven requests by default, and PDF responses at 50 MB. `fulltext/recovery_results.jsonl` appends a per-paper trace, and reruns skip files already saved. The previous cohort's recovery and download logs are archived under `fulltext/previous-abstract-present/`. It refreshes `needs_library_remaining.csv` and `needs_library_remaining_dois.txt` from the files actually present.

Europe PMC full-text XML can need longer than the PDF recovery timeout. The current pilot's eight remaining open-access PMC articles were retrieved separately as title-validated XML: two through Europe PMC, and six through [PMC's official OAI-PMH full-text API](https://pmc.ncbi.nlm.nih.gov/tools/oai/) after Europe PMC returned HTTP 500. Their request and validation traces are in `fulltext/epmc_results.jsonl` and `fulltext/pmc_oai_results.jsonl`.

Current OpenAlex metadata was refreshed for 272 then-missing papers through its public Works API. New locations for 103 papers yielded nine more validated PDFs. The metadata snapshot and per-paper trace are in `fulltext/openalex_refresh.json` and `fulltext/openalex_refresh_results.jsonl`.

## Publisher TDM retrieval and text audit

Check the remaining eligible papers without making API requests:

```sh
make experiment-fulltext-tdm REVIEW=Cozim-Melges_2024 ARGS="--dry-run"
```

When publisher access is ready, run one provider at a time:

```sh
make experiment-fulltext-tdm REVIEW=Cozim-Melges_2024 ARGS="--provider elsevier --limit 1"
make experiment-fulltext-tdm REVIEW=Cozim-Melges_2024 ARGS="--provider wiley --limit 1"
make experiment-fulltext-tdm REVIEW=Cozim-Melges_2024 ARGS="--provider springer --limit 1"
```

Credentials are read from environment variables or git-ignored files: `ELSEVIER_API_KEY` or `.local/elsevier-api-key` (optional `ELSEVIER_INSTTOKEN` or `.local/elsevier-insttoken`); `WILEY_TDM_TOKEN` or `.local/wiley-tdm-token`; `SPRINGER_TDM_API_KEY` and `SPRINGER_TDM_API_METRIC` or their `.local/springer-tdm-api-key` and `.local/springer-tdm-api-metric` files. Do not put credentials in command arguments or tracked files. [Elsevier requires a verified ScienceDirect/API entitlement](https://dev.elsevier.com/documentation/FullTextRetrievalAPI.wadl); an API key alone is insufficient. [Wiley requires a TDM token and licensed access](https://onlinelibrary.wiley.com/library-info/resources/text-and-datamining) and limits requests to 60 per 10 minutes; the client waits 10 seconds between Wiley papers. [Springer's full-text API requires a special agreement](https://dev.springernature.com/docs/api-endpoints/fulltext-api/).

API requests and outcomes are appended to `fulltext/tdm_results.jsonl` without credential values. The client saves only verified matching PDF or XML full texts, then refreshes the remaining-library lists. Re-running skips saved files.

Extract and audit whatever files are currently available:

```sh
make experiment-fulltext-extract REVIEW=Cozim-Melges_2024
```

This writes `fulltext/text/<openalex-id>.txt` and `fulltext/extraction.csv`. It flags short text and title mismatch for review without deleting a source file. Run it again after adding files.

## Full-text evidence seed packs

An evidence workspace in `seed.json` can set `"text_scope": "full_text"`. Its CSV needs `Title` and a nonempty `Full Text` column for every row; `Abstract` is optional. Put the extracted paper text in `Full Text`; keep it below 200,000 characters per paper. The app saves that text with each run, selects the separate `evidence-fulltext-screening-v2` prompt, which sends the paper only as numbered passages (about 400 per paper) so the screener cites passage numbers instead of copying quotes, and labels citations and discussion as full text. Abstract workspaces retain their existing behavior. The app's CSV reader accepts fields up to 800,000 characters, so long papers reach the 200,000-character check.

Build the packs from the frozen split (see [Full-text split](#full-text-split)); `--check` verifies the split without writing:

```sh
make experiment-fulltext-pack REVIEW=Cozim-Melges_2024 ARGS="--check"
make experiment-fulltext-pack REVIEW=Cozim-Melges_2024
```

The build reads which papers go where from `fulltext/split/`. It refuses to run if the split's files or its inputs (`selection.csv`, `extraction.csv`) changed after the split was frozen, and it refuses to overwrite a previous build. NUL bytes from PDF extraction are removed. Output goes to `fulltext/ready/`:
- `main/pack/`: the 150-paper dev pool, label-free. `main/rubrics/<name>/pack/` holds the same papers with each frozen starting rubric (the papers file is hard-linked). `main/gold/dev.csv` maps each position to its paper and final label.
- `ablation/<set>/`: the same layout for each of the nine fixed 50-paper dev sets (`r10-0` … `r40-2`).
- `test/test.csv`: the 165-paper test set with full text and labels, for the evaluator.
- `provenance.json`: counts, pack versions and hashes. After reviewing coverage and the pack, evaluate a rubric in a distinct folder:

```sh
cd backend
uv run manage.py evaluate_heldout --rubric ../.local/experiments/Cozim-Melges_2024-s0/rubrics/published/criteria.json \
  --heldout ../.local/experiments/Cozim-Melges_2024-s0/fulltext/ready/test/test.csv \
  --out ../.local/experiments/Cozim-Melges_2024-s0/eval-fulltext/published --text-scope full_text
```

Full-text evaluations freeze a hash of the held-out input, so reruns cannot silently reuse decisions after paper text changes. In their metrics, `retained_for_review` is the number of Include or Maybe decisions. The legacy `sent_to_full_text` field is also present for compatibility with the abstract-stage summarizer; it has the same count and should not be interpreted as a second full-text retrieval step.

## Tests

```sh
make experiment-test
```

The tests use a small fake review and never touch the network. `make check` runs them too.

### Full-text split

```sh
make experiment-fulltext-split REVIEW=Cozim-Melges_2024 ARGS="--accept W3033208552 W2524351615"
make experiment-fulltext-split REVIEW=Cozim-Melges_2024 ARGS="--check"   # counts only
```

`fulltext_split.py` freezes the pool and splits it. The pool is every selected paper whose audit status is `ok`, plus papers flagged `review` that were checked by hand and named with `--accept`. It writes `fulltext/split/`:
- `test.csv`: the fixed test set (165 papers), used only for scoring.
- `dev_pool.csv`: the papers the participant may read (150).
- `ablation.csv`: nine fixed 50-paper dev sets with 5, 10 or 20 final includes, three rotations each with as little overlap as possible.
- `manifest.json`: counts plus hashes of the inputs and outputs.

The split is seeded and stratified by final label. A rerun with the same inputs reports `unchanged`. If the result would differ, the script refuses to overwrite; move the old folder aside to rebuild. These files carry labels, so they stay outside any participant pack.

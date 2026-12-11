# Cairn

A research prototype for developing screening judgments through independent reading, evidence-grounded discussion, and iterative rubric refinement.

Companion software for **Scaling Judgment Without Automating Its Formation**, Miguel Piñero-Jacome, Princeton University (2026).

## Try it

The hosted demo is being prepared. The release includes a Render Blueprint in `render.yaml`; see [deployment instructions](docs/DEPLOYMENT.md).

In the hosted experience, each visitor receives a separate workspace with two clearly fictional paper abstracts. Visitors can edit criteria, import their own abstracts, record independent judgments, reveal live AI assessments, discuss evidence, revise the rubric, and test it again. Scripted presentation responses are disabled in the hosted build.

The public sandbox is for exploration, not confidential data. It stores work on the server; selected documents, criteria, and comments are sent to OpenAI for requested AI features. Guest access is tied to the browser session and cannot be recovered after signing out or clearing cookies. Hosted import currently supports abstracts in CSV format; local experiment tools also support full text.

## Run locally

Requires Python 3.10+, uv, Node.js 24.15+ (24.19 tested), npm, and make.

```sh
make install
make migrate
make owner
make openai-key
make dev
```

Open http://127.0.0.1:5173/. Select **Papers** for literature screening. The **Import papers (CSV)** button accepts UTF-8 files with `Title` and `Abstract` columns and optional `Authors`, `Year`, `Venue`, and `DOI` columns. Local command-line imports remain available:

```sh
EVIDENCE_CSV=/absolute/path/to/studies.csv make import-evidence
```

The default local mode signs in the single owner automatically and is intended for localhost only. [Local workflow details](docs/LOCAL-WORKFLOW.md) cover workspaces, model configuration, study accounts, and the optional fictional presentation walkthrough.

## Reproducibility

The `paper-v1.0` tag identifies the paper artifact. [Release contents](docs/RELEASE-PROVENANCE.md) describes the included code, example data, and reproducibility limits. No private database, API credential, participant record, or downloaded paper is included.

- `backend/`: Django persistence, screening, discussion, rubric refinement, and worker.
- `frontend/`: React interface.
- `experiment/`: computational evaluation and source preparation scripts; see its [README](experiment/README.md).
- `seed/public/`: fictional paper collection used by the hosted sandbox.
- `docs/`: architecture and deployment documentation.
- `CITATION.cff`: software citation metadata.

The experiment scripts are included; original downloaded corpora and local run outputs are not. Obtain the corresponding data separately and respect its terms. Re-running model evaluations can incur API costs and yield different results.

```sh
make check
```

This runs the frontend build and tests, Django checks and tests, migration consistency, launcher tests, and experiment tests. Public-sandbox tests verify session isolation, CSRF protection, import isolation, real-provider selection, and outbound AI request budgets without making paid model calls.

## Research status

Cairn is a functional research prototype. Citation matching verifies that quoted text occurs in the source; it does not establish that a model's interpretation is correct. Agreement with a researcher is not an independent measure of epistemic quality. The paper's empirical claims should be evaluated against the documented experiments, not the fictional hosted examples.

## License

MIT; see [LICENSE](LICENSE). Third-party dependencies and externally obtained datasets retain their own terms.

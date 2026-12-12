export UV_CACHE_DIR := $(CURDIR)/.local/uv-cache

.PHONY: install dev frontend backend worker openai-key migrate owner import-resumes import-evidence import-trajectories participants export-study-log workspaces-db experiment-seed experiment-recall experiment-rubric experiment-viewer experiment-eval experiment-fulltext-recover experiment-fulltext-extract experiment-fulltext-tdm experiment-fulltext-split experiment-fulltext-pack experiment-test check check-node
dev: check-node
	cd backend && uv run python ../scripts/dev.py
check-node:
	@node -e "const [major,minor]=process.versions.node.split('.').map(Number); if (!((major === 22 && minor >= 22) || (major === 24 && minor >= 15) || major >= 26)) { console.error('This frontend requires Node 22.22+, 24.15+, or 26+. Found ' + process.version + '.'); process.exit(1); }"
install: check-node
	mkdir -p .local
	cd frontend && npm ci
	cd backend && uv sync --locked
frontend: check-node
	cd frontend && npm run dev
backend:
	cd backend && uv run manage.py runserver 127.0.0.1:$(or $(SCREENING_BACKEND_PORT),8001)
worker:
	cd backend && uv run manage.py run_worker $(ARGS)
openai-key:
	cd backend && uv run manage.py setup_openai_key
migrate:
	cd backend && uv run manage.py migrate
owner:
	cd backend && uv run manage.py setup_owner
import-resumes:
	cd backend && uv run manage.py import_resumes "$(RESUMES_PATH)"
import-evidence:
	cd backend && uv run manage.py import_evidence "$(EVIDENCE_CSV)"
import-trajectories:
	cd backend && uv run manage.py import_trajectories "$(TRAJECTORIES_PATH)"
participants:
	cd backend && uv run manage.py setup_participants --seed "$(abspath $(SEED))" $(CODES)
export-study-log:
	cd backend && uv run manage.py export_study_log "$(abspath $(OUT))" $(if $(PARTICIPANT),--username "$(PARTICIPANT)")
experiment-seed:
	python3 experiment/synergy_to_seed.py "$(REVIEW)" --seed $(or $(SPLIT),0) $(ARGS)
experiment-recall:
	uv run --no-project --with anthropic python experiment/recall_check.py "$(REVIEW)" $(ARGS)
experiment-rubric:
	uv run --no-project --with anthropic python experiment/draft_rubric.py "$(REVIEW)" $(ARGS)
experiment-viewer:
	python3 experiment/render_rubrics.py "$(REVIEW)" $(ARGS)
experiment-eval:
	python3 experiment/eval_summary.py "$(REVIEW)" --seed $(or $(SPLIT),0) --run $(ARGS)
experiment-fulltext-recover:
	cd backend && uv run python ../experiment/fulltext_recover.py "$(REVIEW)" --seed $(or $(SPLIT),0) $(ARGS)
experiment-fulltext-extract:
	cd backend && uv run python ../experiment/fulltext_extract.py "$(REVIEW)" --seed $(or $(SPLIT),0) $(ARGS)
experiment-fulltext-tdm:
	cd backend && uv run python ../experiment/fulltext_tdm.py "$(REVIEW)" --seed $(or $(SPLIT),0) $(ARGS)
experiment-fulltext-split:
	python3 experiment/fulltext_split.py "$(REVIEW)" --seed $(or $(SPLIT),0) $(ARGS)
experiment-fulltext-pack:
	python3 experiment/fulltext_pack.py "$(REVIEW)" --seed $(or $(SPLIT),0) $(ARGS)
experiment-test:
	cd backend && uv run python -m unittest discover -s ../experiment -p 'test_*.py'
# One-time copy of the resume branch's database; the original stays unchanged for that branch.
workspaces-db:
	@if [ -e .local/screening-workspaces.sqlite3 ]; then echo ".local/screening-workspaces.sqlite3 already exists; nothing copied."; \
	else cp .local/resume-screening.sqlite3 .local/screening-workspaces.sqlite3 && echo "Copied the resume database."; fi
	cd backend && uv run manage.py migrate
check: check-node
	cd frontend && npm run build && npm test
	cd backend && uv run manage.py check && uv run manage.py test && uv run manage.py makemigrations --check --dry-run
	cd backend && uv run python -m unittest discover -s ../scripts -p 'test_*.py'
	cd backend && uv run python -m unittest discover -s ../experiment -p 'test_*.py'

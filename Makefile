# olc: hızlı ölçüm (≤30 sn). qa: tam kapı. Hepsi Docker içinde.
SHELL := /bin/bash
RUN := docker compose run --rm -T --no-deps claudeville
PY_CHANGED = $(shell { git diff --name-only HEAD -- '*.py'; git ls-files -o --exclude-standard -- '*.py'; } | sort -u | while read -r f; do [ -f "$$f" ] && echo "$$f"; done)

.PHONY: olc qa test replay yerel llm-olc sahte

# yerel: host-side MLX-Serve (OpenAI-compatible, port 11234). Checks, else starts it
# in the background (log: ~/.cache/claudeville/mlx-serve.log) and waits up to 60 s.
MLX_BIN ?= /Applications/MLX-Serve.app/Contents/MacOS/mlx-serve
MLX_URL ?= http://127.0.0.1:11234/v1/models
# Free RAM on this Mac leaves the in-memory prefix cache no budget; the SSD tier keeps each resident's prompt prefix instead
MLX_ARGS ?= --ctx-size 16384 --prefix-cache-disk 6GB
yerel:
	@if curl -fs --max-time 3 $(MLX_URL) >/dev/null 2>&1; then echo "MLX-Serve açık"; exit 0; fi; \
	if [ ! -x "$(MLX_BIN)" ]; then echo "MLX-Serve bulunamadı: $(MLX_BIN) (uygulamayı /Applications'a kur)"; exit 1; fi; \
	mkdir -p $$HOME/.cache/claudeville; \
	nohup "$(MLX_BIN)" serve --host 127.0.0.1 --port 11234 $(MLX_ARGS) >$$HOME/.cache/claudeville/mlx-serve.log 2>&1 & \
	for i in $$(seq 1 60); do \
	  if curl -fs --max-time 2 $(MLX_URL) >/dev/null 2>&1; then echo "MLX-Serve açık"; exit 0; fi; sleep 1; \
	done; \
	echo "MLX-Serve 60 sn içinde hazır olmadı; log: $$HOME/.cache/claudeville/mlx-serve.log"; exit 1

llm-olc:
	@$(RUN) python reverie/llm_olc.py probe

# replay: Django + reverie/replay_backend.py (recorded steps, no Claude) in a
# detached container. Run dir must be under environment/frontend_server/storage/runs.
# Stop: docker rm -f $(REPLAY_NAME)
REPLAY_PROJECT ?= $(notdir $(CURDIR))
REPLAY_NAME ?= $(REPLAY_PROJECT)-replay
REPLAY_PORT ?= 8765
REPLAY_RUN ?= base_the_ville_isabella_maria_klaus_20261102_195923
REPLAY_START ?= 1170
# Slow step production like real Claude steps: REPLAY_ARGS="--loop --sim-delay 0.6"
REPLAY_ARGS ?= --loop
replay:
	@[ -d "environment/frontend_server/storage/runs/$(REPLAY_RUN)" ] || { echo "replay: kayıtlı koşu yok: environment/frontend_server/storage/runs/$(REPLAY_RUN) (REPLAY_RUN=<dizin> ver)"; exit 1; }
	@docker compose -p $(REPLAY_PROJECT) run --rm -d --no-deps --name $(REPLAY_NAME) \
	  --publish 127.0.0.1:$(REPLAY_PORT):8000 claudeville sh -c 'cd environment/frontend_server && \
	  python manage.py migrate --run-syncdb >/dev/null 2>&1; \
	  python manage.py runserver 0.0.0.0:8000 >/tmp/django.log 2>&1 & \
	  exec python /app/reverie/replay_backend.py storage/runs/$(REPLAY_RUN) --start $(REPLAY_START) $(REPLAY_ARGS)' >/dev/null
	@echo "replay: http://127.0.0.1:$(REPLAY_PORT)/simulator_home  (durdur: docker rm -f $(REPLAY_NAME))"

# sahte: the real web backend on reverie/dev_fake_llm.py (scripted model in the container,
# no Claude/MLX/network) in a detached container. Stop: docker rm -f $(SAHTE_NAME)
SAHTE_NAME ?= $(REPLAY_PROJECT)-sahte
SAHTE_PORT ?= 8790
# Model latency like the measured local model (one call at a time):
# SAHTE_ENV="-e FAKE_LLM_DELAY_MEDIAN=9 -e FAKE_LLM_DELAY_P90=15 -e CLAUDEVILLE_LLM_CONCURRENCY=1"
SAHTE_ENV ?=
sahte:
	@docker compose -p $(REPLAY_PROJECT) run --rm -d --no-deps --name $(SAHTE_NAME) $(SAHTE_ENV) \
	  --publish 127.0.0.1:$(SAHTE_PORT):8000 claudeville sh -c 'cd environment/frontend_server && \
	  python manage.py migrate --run-syncdb >/dev/null 2>&1; \
	  python manage.py runserver 0.0.0.0:8000 >/tmp/django.log 2>&1 & \
	  exec python /app/reverie/dev_fake_llm.py' >/dev/null
	@echo "sahte: http://127.0.0.1:$(SAHTE_PORT)/simulator_home  (durdur: docker rm -f $(SAHTE_NAME))"

olc:
	@set -eo pipefail; \
	$(RUN) sh -c 'python -m compileall -q reverie environment/frontend_server >/dev/null && echo "syntax: ok" && \
	  { [ -z "$(PY_CHANGED)" ] || ruff check --quiet $(PY_CHANGED); } && echo "ruff (değişen): ok"'; \
	if [ -f AGENTS.md ]; then n=$$(wc -l < AGENTS.md); [ $$n -le 200 ] || { echo "AGENTS.md $$n satır > 200"; exit 1; }; fi; \
	echo "OLC: GEÇTİ"

test:
	@$(RUN) sh -c 'cd reverie/backend_server && python -m unittest discover -s tests -t . 2>&1'

qa:
	@set -eo pipefail; \
	$(RUN) sh -c 'python -m compileall -q reverie environment/frontend_server >/dev/null && ruff check --quiet reverie environment/frontend_server/translator && \
	  cd reverie/backend_server && { python -m unittest discover -s tests -t . >/tmp/qa.log 2>&1; rc=$$?; tail -4 /tmp/qa.log; grep -E "^(FAIL|ERROR):" /tmp/qa.log || true; exit $$rc; }'; \
	echo "QA: GEÇTİ"

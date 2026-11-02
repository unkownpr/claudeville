# olc: hızlı ölçüm (≤30 sn). qa: tam kapı. Hepsi Docker içinde.
SHELL := /bin/bash
RUN := docker compose run --rm -T --no-deps claudeville
PY_CHANGED = $(shell { git diff --name-only HEAD -- '*.py'; git ls-files -o --exclude-standard -- '*.py'; } | sort -u)

.PHONY: olc qa test

olc:
	@set -eo pipefail; \
	$(RUN) sh -c 'python -m compileall -q reverie environment/frontend_server >/dev/null && echo "syntax: ok" && \
	  { [ -z "$(PY_CHANGED)" ] || ruff check --quiet $(PY_CHANGED); } && echo "ruff (değişen): ok"'; \
	n=$$(wc -l < AGENTS.md); [ $$n -le 200 ] || { echo "AGENTS.md $$n satır > 200"; exit 1; }; \
	echo "OLC: GEÇTİ (AGENTS.md $$n satır)"

test:
	@$(RUN) sh -c 'cd reverie/backend_server && python -m unittest discover -s tests -t . 2>&1'

qa:
	@set -eo pipefail; \
	$(RUN) sh -c 'python -m compileall -q reverie environment/frontend_server >/dev/null && ruff check --quiet reverie environment/frontend_server/translator && \
	  cd reverie/backend_server && { python -m unittest discover -s tests -t . >/tmp/qa.log 2>&1; rc=$$?; tail -4 /tmp/qa.log; exit $$rc; }'; \
	echo "QA: GEÇTİ"

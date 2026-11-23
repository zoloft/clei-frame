# Clei Frame. Run `make` for the list of targets.
#
# Everything that touches the backend runs inside the Debian 13 development
# container, so that tests use the same library versions as the frame.

SHELL := /bin/bash
.DEFAULT_GOAL := help

PI_HOST ?= dietpi@192.168.1.71
DEV_IMAGE ?= clei-frame-dev
BACKEND := backend

# Run a command in the development container with the repository mounted and
# output files owned by the calling user.
DOCKER_BASE := docker run --rm \
	-u $$(id -u):$$(id -g) \
	-e HOME=/tmp \
	-e PYTHONDONTWRITEBYTECODE=1 \
	-v "$$(pwd)":/src

DOCKER_RUN := $(DOCKER_BASE) -w /src/$(BACKEND) $(DEV_IMAGE)
DOCKER_RUN_ROOT := $(DOCKER_BASE) -w /src $(DEV_IMAGE)

.PHONY: help container lint format test types check \
        deb deploy vendor-hashes logs pi hil api-test api-test-pi image clean

help: ## Show this help
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

container: ## Build the Debian 13 development container
	docker build -f devcontainer/Dockerfile -t $(DEV_IMAGE) .

lint: ## Check formatting and lint
	$(DOCKER_RUN_ROOT) ruff format --check .
	$(DOCKER_RUN_ROOT) ruff check .
	$(DOCKER_RUN) python3 tools/check-deps.py

format: ## Apply formatting and safe lint fixes
	$(DOCKER_RUN_ROOT) ruff format .
	$(DOCKER_RUN_ROOT) ruff check --fix .

test: ## Run unit tests
	$(DOCKER_RUN) pytest

types: ## Type-check the backend
	$(DOCKER_RUN) python3 -m mypy src

check: lint test ## Lint and test; what CI runs

deb: ## Build the Debian package
	$(DOCKER_RUN) dpkg-buildpackage -us -uc -b
	$(DOCKER_RUN_ROOT) lintian --fail-on error --tag-display-limit 0 clei-frame_*.deb
	@ls -l clei-frame_*.deb

deploy: ## Install the current build on the frame
	HOST=$(PI_HOST) bash tools/deploy.sh

vendor-hashes: ## Print hashes for the vendored wheel versions
	$(DOCKER_RUN) bash -c 'rm -rf /tmp/v && python3 -m pip download --no-deps \
		--only-binary :all: --dest /tmp/v \
		$$(grep -vE "^(#|--)" vendor/requirements.txt | sed "s/ --hash.*//") \
		>/dev/null && sha256sum /tmp/v/*.whl'

logs: ## Follow the daemon log on the frame
	ssh -t $(PI_HOST) 'sudo journalctl -u clei-frame -f --no-pager'

pi: ## Open a shell on the frame
	ssh -t $(PI_HOST)

hil: ## Run the hardware tests against the frame
	@echo "make hil is not available yet; see task M2-02 in brain/plan.md" >&2; exit 1

API_PORT ?= 18080
API_ENV ?= sim
CODE ?=

api-test: ## Run the Bruno collection against a fresh simulator
	@docker rm -f cf-api-test >/dev/null 2>&1 || true
	@docker run -d --name cf-api-test -p $(API_PORT):8080 \
		-v "$$(pwd)":/src -w /src \
		-e PYTHONPATH=/src/backend/src -e CLEI_FRAME_ROOT=/tmp/cf-bruno \
		-e CLEI_FRAME_PAIRING_CODE=123456 $(DEV_IMAGE) \
		bash -c 'rm -rf /tmp/cf-bruno; python3 -m clei_frame --sim --skip-ready' >/dev/null
	@./tools/wait-for-port.sh cf-api-test $(API_PORT) 60
	@cd api-tests && npx -y @usebruno/cli run --env $(API_ENV); status=$$?; \
		docker rm -f cf-api-test >/dev/null 2>&1; exit $$status

api-test-pi: ## Run the collection against the frame; pass CODE=<code on the panel>
	@test -n "$(CODE)" || { echo "usage: make api-test-pi CODE=123456 (the code shown on the panel)" >&2; exit 1; }
	@cd api-tests && npx -y @usebruno/cli run --env pi --env-var code=$(CODE)

image: ## Build the SD card image
	@echo "make image is not available yet; see task M6-04 in brain/plan.md" >&2; exit 1

clean: ## Remove caches and build outputs
	rm -rf $(BACKEND)/.pytest_cache $(BACKEND)/.ruff_cache $(BACKEND)/.mypy_cache
	find $(BACKEND) -name __pycache__ -type d -prune -exec rm -rf {} +

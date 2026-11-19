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
        deb deploy logs pi hil api-test image clean

help: ## Show this help
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  \033[36m%-10s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

container: ## Build the Debian 13 development container
	docker build -f devcontainer/Dockerfile -t $(DEV_IMAGE) .

lint: ## Check formatting and lint
	$(DOCKER_RUN_ROOT) ruff format --check .
	$(DOCKER_RUN_ROOT) ruff check .

format: ## Apply formatting and safe lint fixes
	$(DOCKER_RUN_ROOT) ruff format .
	$(DOCKER_RUN_ROOT) ruff check --fix .

test: ## Run unit tests
	$(DOCKER_RUN) pytest

types: ## Type-check the backend
	$(DOCKER_RUN) python3 -m mypy src

check: lint test ## Lint and test; what CI runs

deb: ## Build the Debian package
	@echo "make deb is not available yet; see task M2-01 in brain/plan.md" >&2; exit 1

deploy: ## Install the current build on the frame
	@echo "make deploy is not available yet; see task M2-02 in brain/plan.md" >&2; exit 1

logs: ## Follow the daemon log on the frame
	ssh -t $(PI_HOST) 'sudo journalctl -u clei-frame -f --no-pager'

pi: ## Open a shell on the frame
	ssh -t $(PI_HOST)

hil: ## Run the hardware tests against the frame
	@echo "make hil is not available yet; see task M2-02 in brain/plan.md" >&2; exit 1

api-test: ## Run the Bruno API collection
	@echo "make api-test is not available yet; see task M4-15 in brain/plan.md" >&2; exit 1

image: ## Build the SD card image
	@echo "make image is not available yet; see task M6-04 in brain/plan.md" >&2; exit 1

clean: ## Remove caches and build outputs
	rm -rf $(BACKEND)/.pytest_cache $(BACKEND)/.ruff_cache $(BACKEND)/.mypy_cache
	find $(BACKEND) -name __pycache__ -type d -prune -exec rm -rf {} +

# In some parts this is hardcoded
# see pyproject.toml for the available script names
# see src/insights_mcp/server.py for accepted environment variables
VALID_CONTAINER_BRANDS := insights red-hat-lightspeed
CONTAINER_BRAND ?= insights
PARALLEL_TESTS ?= 1

ifeq ($(filter $(CONTAINER_BRAND),$(VALID_CONTAINER_BRANDS)),)
  $(error invalid CONTAINER_BRAND: $(CONTAINER_BRAND). \
Valid options are: $(VALID_CONTAINER_BRANDS))
endif

IMAGE_NAME := $(CONTAINER_BRAND)-mcp

ifeq ($(CONTAINER_BRAND),insights)
  CONTAINER_BRAND_TITLE_CASE := Red Hat Insights
  CONTAINER_BRAND_UPPERCASE := INSIGHTS
else ifeq ($(CONTAINER_BRAND),red-hat-lightspeed)
  CONTAINER_BRAND_TITLE_CASE := Red Hat Lightspeed
  CONTAINER_BRAND_UPPERCASE := LIGHTSPEED
else
	$(error invalid CONTAINER_BRAND for image name: $(CONTAINER_BRAND))
endif
SCRIPT_NAME ?= $(IMAGE_NAME)

.PHONY: build
build: generate-docs ## Build the container image
	podman build \
	  --build-arg INSIGHTS_MCP_VERSION=$(VERSION) \
	  --build-arg CONTAINER_BRAND=$(CONTAINER_BRAND) \
	  --tag $(IMAGE_NAME) .

.PHONY: build-prod
build-prod: generate-docs ## Build the container image but with the upstream tag
	podman build \
	  --build-arg INSIGHTS_MCP_VERSION=$(VERSION) \
	  --build-arg CONTAINER_BRAND=$(CONTAINER_BRAND) \
	  --tag ghcr.io/redhatinsights/$(IMAGE_NAME) .

# please set from outside
CONTAINER_IMAGE ?= ghcr.io/redhatinsights/$(IMAGE_NAME):latest
TAG ?= v0.0.0-dev
VERSION ?= $(TAG)

.PHONY: build-claude-extension
build-claude-extension: ## Build the Claude extension (both .dxt and .mcpb formats)
	# Generate and package DXT format (legacy)
	sed \
	  -e "s/{{VERSION}}/$(TAG)/g" \
	  -e "s/{{IMAGE_NAME}}/$(IMAGE_NAME)/g" \
	  -e "s|{{CONTAINER_IMAGE}}|$(CONTAINER_IMAGE)|g" \
	  -e "s|{{CONTAINER_BRAND_TITLE_CASE}}|$(CONTAINER_BRAND_TITLE_CASE)|g" \
	  -e "s|{{CONTAINER_BRAND}}|$(CONTAINER_BRAND)|g" \
	  -e "s|{{CONTAINER_BRAND_UPPERCASE}}|$(CONTAINER_BRAND_UPPERCASE)|g" \
	  -e "s/{{MANIFEST_VERSION_FIELD}}/dxt_version/g" \
	  -e "s/{{MANIFEST_VERSION_VALUE}}/0.2/g" \
	  claude_desktop/manifest.json.template > claude_desktop/manifest.json
	zip -j $(IMAGE_NAME)-$(TAG).dxt claude_desktop/manifest.json claude_desktop/icon.png
	# Generate and package MCPB format (current)
	sed \
	  -e "s/{{VERSION}}/$(TAG)/g" \
	  -e "s/{{IMAGE_NAME}}/$(IMAGE_NAME)/g" \
	  -e "s|{{CONTAINER_IMAGE}}|$(CONTAINER_IMAGE)|g" \
	  -e "s|{{CONTAINER_BRAND_TITLE_CASE}}|$(CONTAINER_BRAND_TITLE_CASE)|g" \
	  -e "s|{{CONTAINER_BRAND}}|$(CONTAINER_BRAND)|g" \
	  -e "s|{{CONTAINER_BRAND_UPPERCASE}}|$(CONTAINER_BRAND_UPPERCASE)|g" \
	  -e "s/{{MANIFEST_VERSION_FIELD}}/manifest_version/g" \
	  -e "s/{{MANIFEST_VERSION_VALUE}}/0.3/g" \
	  claude_desktop/manifest.json.template > claude_desktop/manifest.json
	zip -j $(IMAGE_NAME)-$(TAG).mcpb claude_desktop/manifest.json claude_desktop/icon.png
	# Cleanup
	rm claude_desktop/manifest.json

build-claude-extension-dev: build ## Build Claude extension for local development
	$(MAKE) build-claude-extension TAG=local-dev CONTAINER_BRAND=$(CONTAINER_BRAND) CONTAINER_IMAGE=localhost/$(IMAGE_NAME):latest

.PHONY: lint
lint: install-test-deps ## Run linting with pre-commit (same hooks as CI lint workflow)
	uv run pre-commit run --show-diff-on-failure --all-files --hook-stage manual

.PHONY: test
test: install-test-deps test-instrumentation test-skills ## Run tests with pytest (hides logging output)
	@echo "Running pytest tests..."
	env DEEPEVAL_TELEMETRY_OPT_OUT=YES uv run pytest -v --numprocesses=$(PARALLEL_TESTS)

.PHONY: test-instrumentation
test-instrumentation: ## Non-behavioral instrumentation checks (MCP catalogs, wiring)
	@echo "Running instrumentation_tests..."
	env DEEPEVAL_TELEMETRY_OPT_OUT=YES uv run pytest -v instrumentation_tests/

.PHONY: test-verbose
test-verbose: install-test-deps ## Run tests with pytest with verbose output (shows logging output)
	@echo "Running pytest tests with verbose output..."
	env DEEPEVAL_TELEMETRY_OPT_OUT=YES uv run pytest -vv -o log_cli=true --numprocesses=$(PARALLEL_TESTS)

.PHONY: test-very-verbose
test-very-verbose: install-test-deps ## Run tests with pytest showing all intermediate agent steps (shows logging output)
	@echo "Running pytest tests with debug output..."
	env DEEPEVAL_TELEMETRY_OPT_OUT=YES uv run pytest -vvv -o log_cli=true --numprocesses=$(PARALLEL_TESTS)

.PHONY: test-coverage
test-coverage: install-test-deps ## Run tests with coverage reporting
	@echo "Running pytest tests with coverage..."
	env DEEPEVAL_TELEMETRY_OPT_OUT=YES uv run pytest -v --cov=. --cov-report=html --cov-report=term-missing --numprocesses=$(PARALLEL_TESTS)

.PHONY: test-llm
test-llm: ## Run only @pytest.mark.llm behavioral tests (needs test_config.json; Insights creds only in live mode)
	@echo "Running LLM tests (pytest -m llm)..."
	env DEEPEVAL_TELEMETRY_OPT_OUT=YES uv run pytest -m llm -v --numprocesses=$(PARALLEL_TESTS)

.PHONY: test-llm-verbose
test-llm-verbose: ## Run only @pytest.mark.llm behavioral tests (needs test_config.json; Insights creds only in live mode)
	@echo "Running LLM tests (pytest -m llm)..."
	env DEEPEVAL_TELEMETRY_OPT_OUT=YES uv run pytest -m llm -vv -o log_cli=true --numprocesses=$(PARALLEL_TESTS)

.PHONY: test-llm-very-verbose
test-llm-very-verbose: ## Run only @pytest.mark.llm behavioral tests showing all intermediate agent steps
	@echo "Running LLM tests with debug output (pytest -m llm)..."
	env DEEPEVAL_TELEMETRY_OPT_OUT=YES uv run pytest -m llm -vvv -o log_cli=true --numprocesses=$(PARALLEL_TESTS)

.PHONY: test-skills
test-skills: install-test-deps ## Run agent skill validation tests (format + content, tests/skills/)
	@echo "Running agent skill tests..."
	env DEEPEVAL_TELEMETRY_OPT_OUT=YES uv run pytest -v tests/skills/

# Define a reusable check function for container sanity tests
# $(1) = image URL, $(2) = expected CONTAINER_BRAND value
define check_container
	@echo -e "\n----- Checking $(1)"
	podman run --rm -ti \
	  --entrypoint /bin/bash \
	  --pull always \
	  $(1) -c "env; (echo 'Checking container brand…' ; env | grep 'CONTAINER_BRAND=$(2)') \
	     && (echo 'Checking insights mcp version…' ; env | grep 'INSIGHTS_MCP_VERSION')" || \
	  ( echo 'FAILED $(1) seems broken'; exit 1 )
	@echo -e "\nCheck usage output to at least contain the container brand"
	podman run --rm -ti \
	  $(1) --help | grep $(2)
endef

.PHONY: test-upstream-containers
test-upstream-containers: ## Pull the upstream container images and check if they are sane
	$(call check_container,ghcr.io/redhatinsights/red-hat-lightspeed-mcp:latest,red-hat-lightspeed)
	$(call check_container,quay.io/redhat-services-prod/insights-management-tenant/insights-mcp/red-hat-lightspeed-mcp:latest,red-hat-lightspeed)
	$(call check_container,ghcr.io/redhatinsights/insights-mcp:latest,insights)
	$(call check_container,quay.io/redhat-services-prod/insights-management-tenant/insights-mcp/insights-mcp:latest,insights)

# Local image smoke tests (Tier 1/2): host pytest talking to podman run of `make build` output.
# Override LOCAL_CONTAINER_IMAGE if your tag differs from $(IMAGE_NAME).
LOCAL_CONTAINER_IMAGE ?= $(IMAGE_NAME)

.PHONY: test-local-container-smoke
test-local-container-smoke: install-test-deps ## Run MCP smoke tests against LOCAL_CONTAINER_IMAGE (no build)
	@echo "Running container smoke tests against $(LOCAL_CONTAINER_IMAGE) (brand=$(CONTAINER_BRAND), version=$(VERSION))..."
	env DEEPEVAL_TELEMETRY_OPT_OUT=YES \
	  RUN_LOCAL_CONTAINER_SMOKE=1 \
	  LOCAL_CONTAINER_IMAGE=$(LOCAL_CONTAINER_IMAGE) \
	  EXPECTED_MCP_VERSION=$(VERSION) \
	  CONTAINER_BRAND=$(CONTAINER_BRAND) \
	  uv run pytest -v instrumentation_tests/test_container_mcp_smoke.py

.PHONY: test-local-container
test-local-container: build test-local-container-smoke ## Build the local image and run MCP container smoke tests

.PHONY: test-local-containers
test-local-containers: ## Build and smoke-test both brand images (insights + red-hat-lightspeed)
	$(MAKE) test-local-container CONTAINER_BRAND=insights
	$(MAKE) test-local-container CONTAINER_BRAND=red-hat-lightspeed

.PHONY: install-test-deps
install-test-deps: pyproject.toml uv.lock ## Install test dependencies (dev optional extras)
	uv sync --locked --all-extras --dev $(if $(PHOENIX_COLLECTOR_ENDPOINT),--group phoenix)

.PHONY: clean-test
clean-test: ## Clean test artifacts and cache
	@echo "Cleaning test artifacts..."
	rm -rf .pytest_cache/
	rm -rf htmlcov/
	rm -rf .coverage
	find . -name "*.pyc" -delete
	find . -name "__pycache__" -delete

.DEFAULT_GOAL := help

.PHONY: help
help: ## Show this help message
	@echo "make [TARGETS...]"
	@echo
	@echo 'Targets:'
	@awk '/^[a-zA-Z_\/-]+:.*? ## .*$$/ { split($$0, parts, " ## "); split(parts[1], target_parts, ":"); printf "  \033[36m%-30s\033[0m %s\n", target_parts[1], parts[2] }' $(MAKEFILE_LIST) | sort


# `INSIGHTS_CLIENT_ID` and `INSIGHTS_CLIENT_SECRET` are optional
# if you hand those over via http headers from the client.
.PHONY: run-sse
run-sse: build ## Run the MCP server with SSE transport
	# add firewall rules for fedora
	# !! ONLY set INSIGHTS_* environment variables in case you need to
	# contact another server than production
	podman run --rm -p 127.0.0.1:9000:9000 \
	  --env INSIGHTS_PROXY_URL \
	  --env INSIGHTS_BASE_URL \
	  --env INSIGHTS_SSO_BASE_URL \
	  --name $(CONTAINER_BRAND)-mcp-sse localhost/$(CONTAINER_BRAND)-mcp:latest sse --host 0.0.0.0

define run_http_cmd
# add firewall rules for fedora
# !! ONLY set INSIGHTS_PROXY_URL, INSIGHTS_BASE_URL and INSIGHTS_SSO_BASE_URL
# environment variables in case you really need to
# contact another server than production
podman run --rm -p 127.0.0.1:8000:8000 \
  --env INSIGHTS_PROXY_URL \
  --env INSIGHTS_BASE_URL \
  --env INSIGHTS_SSO_BASE_URL \
  --name $(CONTAINER_BRAND)-mcp-http \
  localhost/$(CONTAINER_BRAND)-mcp:latest $(1) http --host 0.0.0.0
endef

.PHONY: run-http run-http-all-tools
run-http: build ## Run the MCP server with HTTP transport (read-only)
	$(call run_http_cmd,)
run-http-all-tools: build ## Run the MCP server with HTTP transport (all tools)
	$(call run_http_cmd,--all-tools)

# just an example command
# doesn't really make sense
# rather integrate this with an MCP client directly
.PHONY: run-stdio
run-stdio: build ## Run the MCP server with stdio transport
	# !! ONLY set INSIGHTS_PROXY_URL, INSIGHTS_BASE_URL and INSIGHTS_SSO_BASE_URL
	# environment variables in case you really need to
	# contact another server than production
	podman run --interactive --tty --rm \
	  --env INSIGHTS_REFRESH_TOKEN \
	  --env INSIGHTS_CLIENT_ID \
	  --env INSIGHTS_CLIENT_SECRET \
	  --env INSIGHTS_PROXY_URL \
	  --env INSIGHTS_BASE_URL \
	  --env INSIGHTS_SSO_BASE_URL \
	  --name $(CONTAINER_BRAND)-mcp-stdio localhost/$(CONTAINER_BRAND)-mcp:latest

run-oauth: build ## Run the MCP server with OAuth transport
	podman run --rm -p 127.0.0.1:8000:8000 \
	--env SSO_CLIENT_ID --env SSO_CLIENT_SECRET --env OAUTH_ENABLED=True \
	--name insights-mcp-oauth localhost/insights-mcp:latest http \
	--host 0.0.0.0

ALL_PYTHON_FILES := $(shell find src -name "*.py")

PROMPTS_GENERATOR_DEPS := scripts/generate_test_prompts.py src/insights_mcp/test_prompts_markdown.py tests/mcp_llm_eval/data.py

.PHONY: generate-rbac-docs
generate-rbac-docs: ## Refresh generated RBAC role names in README and getting-started skills
	uv run python scripts/generate_rbac_docs.py

.PHONY: generate-docs tool-tokens-md test-prompts-md prepare-mkdocs build-mkdocs serve-mkdocs catalog-info
generate-docs: generate-rbac-docs usage.md toolsets.md catalog-info.yaml docs/tool-tokens.md test-prompts-md docs/architecture-structure.svg docs/architecture-deployment.svg prepare-mkdocs .agents/skills/README.md .claude/skills/README.md ## Generate documentation from the MCP server

tool-tokens-md: docs/tool-tokens.md ## Generate MCP tool input token table

TEST_PROMPTS_MD := \
	src/image_builder_mcp/test_prompts.md \
	src/vulnerability_mcp/test_prompts.md \
	src/inventory_mcp/test_prompts.md \
	src/advisor_mcp/test_prompts.md \
	src/remediations_mcp/test_prompts.md \
	src/rbac_mcp/test_prompts.md \
	src/rhsm_mcp/test_prompts.md \
	src/content_sources_mcp/test_prompts.md \
	src/ocp_advisor_mcp/test_prompts.md \
	src/planning_mcp/test_prompts.md

test-prompts-md: $(TEST_PROMPTS_MD) ## Generate all toolset test_prompts.md files

docs/tool-tokens.md: $(ALL_PYTHON_FILES) scripts/dump_tool_tokens.py
	uv run --isolated --frozen --python 3.12 --all-extras python scripts/dump_tool_tokens.py -o $@

src/image_builder_mcp/test_prompts.md: src/image_builder_mcp/test_prompts.py $(PROMPTS_GENERATOR_DEPS)
	uv run python scripts/generate_test_prompts.py --module image_builder_mcp.test_prompts -o $@

src/vulnerability_mcp/test_prompts.md: src/vulnerability_mcp/test_prompts.py $(PROMPTS_GENERATOR_DEPS)
	uv run python scripts/generate_test_prompts.py --module vulnerability_mcp.test_prompts -o $@

src/inventory_mcp/test_prompts.md: src/inventory_mcp/test_prompts.py $(PROMPTS_GENERATOR_DEPS)
	uv run python scripts/generate_test_prompts.py --module inventory_mcp.test_prompts -o $@

src/advisor_mcp/test_prompts.md: src/advisor_mcp/test_prompts.py $(PROMPTS_GENERATOR_DEPS)
	uv run python scripts/generate_test_prompts.py --module advisor_mcp.test_prompts -o $@

src/remediations_mcp/test_prompts.md: src/remediations_mcp/test_prompts.py $(PROMPTS_GENERATOR_DEPS)
	uv run python scripts/generate_test_prompts.py --module remediations_mcp.test_prompts -o $@

src/rbac_mcp/test_prompts.md: src/rbac_mcp/test_prompts.py $(PROMPTS_GENERATOR_DEPS)
	uv run python scripts/generate_test_prompts.py --module rbac_mcp.test_prompts -o $@

src/rhsm_mcp/test_prompts.md: src/rhsm_mcp/test_prompts.py $(PROMPTS_GENERATOR_DEPS)
	uv run python scripts/generate_test_prompts.py --module rhsm_mcp.test_prompts -o $@

src/content_sources_mcp/test_prompts.md: src/content_sources_mcp/test_prompts.py $(PROMPTS_GENERATOR_DEPS)
	uv run python scripts/generate_test_prompts.py --module content_sources_mcp.test_prompts -o $@

src/ocp_advisor_mcp/test_prompts.md: src/ocp_advisor_mcp/test_prompts.py $(PROMPTS_GENERATOR_DEPS)
	uv run python scripts/generate_test_prompts.py --module ocp_advisor_mcp.test_prompts -o $@

src/planning_mcp/test_prompts.md: src/planning_mcp/test_prompts.py $(PROMPTS_GENERATOR_DEPS)
	uv run python scripts/generate_test_prompts.py --module planning_mcp.test_prompts -o $@

prepare-mkdocs: generate-rbac-docs usage.md toolsets.md docs/architecture-structure.svg docs/architecture-deployment.svg README.md HACKING.md tests/mcp_llm_eval/README.md ## Prepare MkDocs staging files under docs/mkdocs/
	uv run python scripts/prepare_mkdocs.py

build-mkdocs: install-test-deps prepare-mkdocs ## Build mkdocs documentation (--strict)
	uv run mkdocs build --strict

serve-mkdocs: install-test-deps prepare-mkdocs ## Serve mkdocs documentation locally
	uv run mkdocs serve

catalog-info.yaml: catalog-info.base.yaml $(ALL_PYTHON_FILES) Makefile
	uv run python scripts/generate_catalog_info.py

.PHONY: catalog-info
catalog-info: catalog-info.yaml ## Regenerate catalog-info.yaml tool primitives

usage.md: $(ALL_PYTHON_FILES) Makefile
	echo '```' > $@
	uv run $(SCRIPT_NAME) --help >> $@
	echo '```' >> $@

toolsets.md: $(ALL_PYTHON_FILES) Makefile
	uv run python -m insights_mcp --toolset-help > $@

docs/architecture-structure.svg docs/architecture-deployment.svg: HACKING.md scripts/generate_diagrams.py
	uv run python scripts/generate_diagrams.py --format svg

.agents/skills/README.md: README.md generate-rbac-docs
	cp README.md .agents/skills/README.md

.claude/skills/README.md: README.md generate-rbac-docs
	cp README.md .claude/skills/README.md

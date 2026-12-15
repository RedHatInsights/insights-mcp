# Instrumentation tests

These checks validate **structure and wiring** (tool catalogs, MCP contracts) without asserting LLM judgments or golden conversational behavior.

Run:

```bash
make test-instrumentation
```

Container smoke (locally built image via Podman):

```bash
make test-local-container              # one brand (CONTAINER_BRAND, default insights)
make test-local-containers             # both insights and red-hat-lightspeed images
make test-local-container-smoke        # skip build; use existing LOCAL_CONTAINER_IMAGE tag
```

``make test`` runs ``make test-instrumentation``, which collects this directory. Container smoke stays skipped unless ``RUN_LOCAL_CONTAINER_SMOKE=1``. ``make test-local-container-smoke`` sets that variable; ``make test-local-containers`` is what local runs and the container-smoke workflow use. A bare ``pytest`` does not collect this directory (``testpaths`` in ``pyproject.toml``).

GitHub Actions runs ``make test-local-containers`` in the **Test container smoke** workflow (``.github/workflows/test-container-smoke.yaml``) on pull requests, merge queue, and pushes to ``main`` — as its own pipeline/check, alongside the main **Test** workflow.

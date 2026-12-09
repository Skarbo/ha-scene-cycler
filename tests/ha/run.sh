#!/bin/sh
# Run the Home Assistant-level tests in a throwaway Python 3.14 container.
# The virtual environment is kept in the Docker volume scene-cycler-test-venv between runs.
set -e
root=$(cd "$(dirname "$0")/../.." && pwd)
exec docker run --rm -v "$root":/src:ro -v scene-cycler-test-venv:/venv -w /src \
  -e PYTHONDONTWRITEBYTECODE=1 python:3.14-slim sh -c '
    [ -x /venv/bin/pytest ] && cmp -s tests/ha/requirements.txt /venv/requirements.txt || {
      python -m venv /venv && /venv/bin/pip install -q -r tests/ha/requirements.txt && cp tests/ha/requirements.txt /venv/
    }
    /venv/bin/pytest -p no:cacheprovider -c tests/ha/pytest.ini tests/ha "$@"' sh "$@"

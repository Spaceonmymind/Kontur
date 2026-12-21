"""One pytest run with module-scoped environment for the two real worker suites."""

import os
from pathlib import Path
import tempfile
from uuid import uuid4

import pytest


class WorkerSettings:
    @pytest.fixture(scope="module", autouse=True)
    def isolated_workers(self, request):
        module = request.module.__name__
        if module not in {"test_f064", "test_f07", "test_recovery01", "test_recovery021"}:
            yield
            return
        base = os.environ["KONTUR_DATABASE_URL"].rsplit("/", 1)[0]
        with (
            tempfile.TemporaryDirectory() as directory,
            pytest.MonkeyPatch.context() as env,
        ):
            research = module in {"test_f064", "test_recovery01", "test_recovery021"}
            env.setenv("KONTUR_REFERENCE_FIXTURES_ENABLED", str(research).lower())
            env.setenv("KONTUR_RESEARCH_EXPERIMENTS_ENABLED", str(module in {"test_recovery01", "test_recovery021"}).lower())
            env.setenv("KONTUR_ENVIRONMENT", "test")
            env.setenv("KONTUR_STORAGE_ROOT", directory)
            env.setenv(
                "KONTUR_DATABASE_URL",
                os.environ.get("F064_TEST_URL", base + "/kontur_test_f064")
                if research else base + "/kontur_test_f07",
            )
            env.setenv(
                "KONTUR_REDIS_URL", "redis://redis:6379/" + ("14" if research else "13")
            )
            env.setenv("KONTUR_RESEARCH_ENABLED", str(research).lower())
            env.setenv("KONTUR_RESEARCH_OWNER", str(uuid4()))
            env.setenv(
                "KONTUR_RESEARCH_BUNDLE", "/workspace/private_reference/f064.json"
            )
            env.setenv(
                "F064_HASHES",
                Path("/workspace/private_reference/f064_hashes.json").read_text(),
            )
            env.setenv("F07_TEST", "1")
            yield


if __name__ == "__main__":
    raise SystemExit(
        pytest.main(
            [
                "-q",
                "--portable-xirr",
                "-p",
                "no:cacheprovider",
                "tests",
                "/workspace/tests/financial_engine",
            ],
            plugins=[WorkerSettings()],
        )
    )

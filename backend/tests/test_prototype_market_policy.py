from uuid import uuid4

import pytest

from kontur.config import Settings


@pytest.mark.parametrize(("environment", "database", "redis", "opt_in", "enabled"), [
    ("test", "kontur_test_f064", 14, True, True),
    ("test", "kontur_test_f064", 14, False, False),
    ("test", "kontur_test_f064", 0, True, False),
    ("test", "primary", 14, True, False),
    ("development", "kontur_test_f064", 14, True, False),
])
def test_market_research_coexists_only_in_the_explicit_prototype_demo(
    tmp_path, environment, database, redis, opt_in, enabled,
):
    owner = uuid4()
    settings = Settings(
        environment=environment, database_url=f"postgresql://test:test@db/{database}",
        redis_url=f"redis://redis/{redis}", storage_root=tmp_path, research_enabled=True,
        research_owner=str(owner), prototype_finance_enabled=True,
        web_research_enabled=True, prototype_web_research=opt_in,
    )
    assert settings.web_research_available() == enabled
    assert settings.web_research_allowed(owner) == enabled
    assert not settings.web_research_allowed(uuid4())

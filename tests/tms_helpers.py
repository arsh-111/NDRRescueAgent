from app.tms.client import TMSClient
from tests.fake_tms import FakeTMS

FAST = dict(rate_per_min=60_000, burst=50, max_attempts=5, backoff_base=0.001, backoff_cap=0.01)


def client_for(fake: FakeTMS, api_key: str, **overrides) -> TMSClient:
    return TMSClient(api_key, base_url="http://fake-tms", transport=fake.transport(), **{**FAST, **overrides})

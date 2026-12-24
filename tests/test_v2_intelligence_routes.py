"""/api/v2/intelligence route tests — ADR-0003 D1/D4/D5/D7.

Direct-call handler tests (the suite's route-test convention) over a stateful
in-memory fake repo, so the orchestration is exercised end-to-end without a DB:
PUT classifies each route's trust zone with the REAL classifier, seals the key
and never echoes it; consent is a separate step that flips the cloud opt-in;
test-connection is SSRF-guarded. ``_make_client`` is stubbed so no call leaves.
"""

from __future__ import annotations

import dataclasses
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages" / "py"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "api"))

from analysis.llm.client import HealthcheckResult  # noqa: E402
from analysis.netguard import SsrfError  # noqa: E402
from auth import TokenEncryptionError, last4  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from server.api import v2_intelligence as mod  # noqa: E402
from storage.timescale.intelligence import (  # noqa: E402
    Connection,
    CredentialRef,
    FallbackRoute,
    SavedKeyUnreadable,
    Settings,
)

NOW = datetime(2026, 6, 10, tzinfo=UTC)
OWNER = mod.repo_module.DEFAULT_OWNER_ID


class _FakeSession:
    async def commit(self):
        return None


class _FakeRepo:
    """In-memory stand-in for storage.timescale.intelligence (module + repo)."""

    def __init__(self):
        self.default_repository = self
        self.connections: list[Connection] = []
        self.credentials: dict[int, CredentialRef] = {}
        self.secrets: dict[int, str] = {}
        self.settings: Settings | None = None
        self.routes: list[FallbackRoute] = []
        self._cid = 0
        self._credid = 0
        self.audit: list[str] = []

    # credentials
    async def put_credential(self, session, *, provider, api_key, owner_id=OWNER):
        self._credid += 1
        ref = CredentialRef(
            id=self._credid,
            provider=provider,
            key_version="v0",
            key_last4=last4(api_key),
            created_at=NOW,
        )
        self.credentials[self._credid] = ref
        self.secrets[self._credid] = api_key
        self.audit.append("credential_set")
        return ref

    async def rotate_credential(self, session, *, credential_id, api_key, owner_id=OWNER):
        old = self.credentials[credential_id]
        self.credentials[credential_id] = dataclasses.replace(old, key_last4=last4(api_key))
        self.secrets[credential_id] = api_key
        self.audit.append("credential_rotated")

    async def get_credential(self, session, *, credential_id, owner_id=OWNER):
        return self.credentials.get(credential_id)

    async def get_connection_secret(self, session, *, connection_id, owner_id=OWNER):
        conn = next((c for c in self.connections if c.id == connection_id), None)
        if conn is None or conn.credential_id is None:
            return None
        return self.secrets.get(conn.credential_id)

    # connections
    async def upsert_connection(
        self,
        session,
        *,
        provider,
        destination,
        connection_id=None,
        display_name=None,
        base_url=None,
        credential_id=None,
        enabled=True,
        owner_id=OWNER,
    ):
        if connection_id is None:
            self._cid += 1
            conn = Connection(
                id=self._cid,
                provider=provider,
                display_name=display_name,
                base_url=base_url,
                destination=destination,
                credential_id=credential_id,
                enabled=enabled,
                last_test_status=None,
                last_test_at=None,
            )
            self.connections.append(conn)
            return conn
        idx = next(i for i, c in enumerate(self.connections) if c.id == connection_id)
        conn = dataclasses.replace(
            self.connections[idx],
            provider=provider,
            display_name=display_name,
            base_url=base_url,
            destination=destination,
            credential_id=credential_id,
            enabled=enabled,
        )
        self.connections[idx] = conn
        return conn

    async def get_connection(self, session, *, connection_id, owner_id=OWNER):
        return next((c for c in self.connections if c.id == connection_id), None)

    async def list_connections(self, session, *, owner_id=OWNER):
        return list(self.connections)

    async def record_test_result(self, session, *, connection_id, status, owner_id=OWNER):
        idx = next(i for i, c in enumerate(self.connections) if c.id == connection_id)
        self.connections[idx] = dataclasses.replace(
            self.connections[idx], last_test_status=status, last_test_at=NOW
        )
        self.audit.append("provider_healthcheck")

    # settings
    async def get_settings(self, session, *, owner_id=OWNER):
        return self.settings

    async def update_settings(self, session, *, owner_id=OWNER, actor=None, **fields):
        cur = self.settings or Settings(
            owner_id=OWNER,
            mode="off",
            primary_connection_id=None,
            primary_model=None,
            primary_temperature=None,
            primary_max_tokens=None,
            primary_timeout_ms=None,
            allow_cloud_egress=False,
            redact_cloud_prompts=True,
            revision=0,
            consent_version=None,
            consent_text_hash=None,
            consented_at=None,
            consented_by=None,
        )
        merged = dataclasses.replace(
            cur,
            revision=cur.revision + 1,
            **{k: v for k, v in fields.items() if v is not None},
        )
        self.settings = merged
        self.audit.append("settings_updated")
        return merged

    async def record_consent(
        self,
        session,
        *,
        owner_id=OWNER,
        granted,
        consent_version=None,
        consent_text_hash=None,
        consented_by=None,
        actor=None,
        reason=None,
    ):
        assert self.settings is not None
        self.settings = dataclasses.replace(
            self.settings,
            allow_cloud_egress=granted,
            consent_version=consent_version if granted else None,
            consent_text_hash=consent_text_hash if granted else None,
            consented_at=NOW if granted else None,
            consented_by=consented_by if granted else None,
            revision=self.settings.revision + 1,  # consent is a settings change
        )
        self.audit.append("consent_granted" if granted else "consent_revoked")

    # fallback
    async def get_fallback_routes(self, session, *, owner_id=OWNER):
        return list(self.routes)

    async def set_fallback_routes(self, session, *, routes, owner_id=OWNER):
        self.routes = [
            FallbackRoute(
                id=i + 1,
                priority=i,
                connection_id=r.connection_id,
                model=r.model,
                temperature=r.temperature,
                max_tokens=r.max_tokens,
                timeout_ms=r.timeout_ms,
            )
            for i, r in enumerate(routes)
        ]


@pytest.fixture
def repo(monkeypatch):
    fake = _FakeRepo()
    monkeypatch.setattr(mod, "_repo", fake)
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    return fake


def _request(trusted=()):
    llm = SimpleNamespace(trusted_local_hosts=list(trusted))
    return SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(analysis_config=SimpleNamespace(llm=llm)))
    )


def _no_secret_anywhere(view: dict, secret: str):
    import json

    assert secret not in json.dumps(view, default=str)


# ── GET ────────────────────────────────────────────────────────────────


async def test_get_empty_is_off_and_not_managed_by_env(repo):
    view = await mod.get_intelligence(session=_FakeSession())
    assert view["mode"] == "off"
    assert view["managed_by_env"] is False
    assert view["primary"] is None
    assert view["consent"]["granted"] is False
    assert view["allow_cloud_egress"] is False


async def test_get_managed_by_env_when_env_set_and_db_unconfigured(repo, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "deepseek")
    view = await mod.get_intelligence(session=_FakeSession())
    assert view["managed_by_env"] is True
    assert view["env_provider"] == "deepseek"


# ── PUT ────────────────────────────────────────────────────────────────


async def test_put_cloud_primary_classifies_seals_and_hides_key(repo):
    body = mod.ApplyIntelligenceRequest(
        mode="cloud",
        primary=mod.PrimaryInput(
            provider="deepseek", model="deepseek/deepseek-chat", api_key="sk-SECRET"
        ),
    )
    view = await mod.put_intelligence(request=_request(), body=body, session=_FakeSession())

    # Server classified deepseek as cloud (client never said so).
    assert view["primary"]["provider"] == "deepseek"
    assert view["primary"]["destination"] == "cloud"
    assert view["primary"]["model"] == "deepseek/deepseek-chat"
    # The key was sealed → only last4 surfaces, raw key never echoed.
    assert view["primary"]["key_last4"] == last4("sk-SECRET")
    _no_secret_anywhere(view, "sk-SECRET")
    # mode=cloud configured but egress NOT yet allowed (consent is separate).
    assert view["mode"] == "cloud"
    assert view["allow_cloud_egress"] is False
    assert view["consent"]["granted"] is False
    assert "credential_set" in repo.audit


async def test_put_key_on_a_server_that_cannot_lock_it_says_what_to_set(repo, monkeypatch):
    async def _no_key(session, *, provider, api_key):
        raise TokenEncryptionError("no encryption key configured")

    monkeypatch.setattr(repo, "put_credential", _no_key)
    body = mod.ApplyIntelligenceRequest(
        mode="cloud",
        primary=mod.PrimaryInput(provider="deepseek", model="m", api_key="sk-SECRET"),
    )
    with pytest.raises(HTTPException) as refused:
        await mod.put_intelligence(request=_request(), body=body, session=_FakeSession())
    assert refused.value.status_code == 409
    assert "HDH_TOKEN_ENC_KEY" in refused.value.detail
    assert "sk-SECRET" not in refused.value.detail
    assert repo.connections == []


async def test_put_local_ollama_is_classified_local(repo):
    body = mod.ApplyIntelligenceRequest(
        mode="local",
        primary=mod.PrimaryInput(
            provider="ollama", model="llama3.1:8b", base_url="http://ollama:11434"
        ),
    )
    view = await mod.put_intelligence(request=_request(), body=body, session=_FakeSession())
    assert view["primary"]["destination"] == "local"


async def test_put_omitting_key_keeps_existing_credential(repo):
    first = mod.ApplyIntelligenceRequest(
        mode="cloud",
        primary=mod.PrimaryInput(provider="deepseek", model="m", api_key="sk-first"),
    )
    await mod.put_intelligence(request=_request(), body=first, session=_FakeSession())
    assert len(repo.credentials) == 1

    # Re-save without a key → no new credential, no rotation.
    again = mod.ApplyIntelligenceRequest(
        mode="cloud",
        primary=mod.PrimaryInput(provider="deepseek", model="m2"),
    )
    await mod.put_intelligence(request=_request(), body=again, session=_FakeSession())
    assert len(repo.credentials) == 1
    assert repo.audit.count("credential_rotated") == 0
    assert len(repo.connections) == 1  # reused, not duplicated


async def test_put_fallback_chain_creates_ordered_routes(repo):
    body = mod.ApplyIntelligenceRequest(
        mode="cloud",
        primary=mod.PrimaryInput(provider="deepseek", model="deepseek/deepseek-chat", api_key="k"),
        fallback=[
            mod.ConnectionInput(provider="openrouter", model="openrouter/a:free", api_key="or"),
            mod.ConnectionInput(provider="openrouter", model="openrouter/b:free"),
        ],
    )
    view = await mod.put_intelligence(request=_request(), body=body, session=_FakeSession())
    assert [f["priority"] for f in view["fallback"]] == [0, 1]
    assert [f["model"] for f in view["fallback"]] == ["openrouter/a:free", "openrouter/b:free"]
    # both fallback rows share the single openrouter connection
    assert len({f["connection_id"] for f in view["fallback"]}) == 1


# ── consent (separate step) ─────────────────────────────────────────────


async def test_consent_requires_cloud_mode(repo):
    with pytest.raises(HTTPException) as exc:
        await mod.post_consent(body=mod.ConsentRequest(granted=True), session=_FakeSession())
    assert exc.value.status_code == 409


async def test_put_then_consent_grants_then_revokes(repo):
    await mod.put_intelligence(
        request=_request(),
        body=mod.ApplyIntelligenceRequest(
            mode="cloud", primary=mod.PrimaryInput(provider="deepseek", model="m", api_key="k")
        ),
        session=_FakeSession(),
    )
    granted = await mod.post_consent(
        body=mod.ConsentRequest(granted=True, consent_version="2026-06"), session=_FakeSession()
    )
    assert granted["allow_cloud_egress"] is True
    assert granted["consent"]["granted"] is True
    assert granted["consent"]["version"] == "2026-06"

    revoked = await mod.post_consent(body=mod.ConsentRequest(granted=False), session=_FakeSession())
    assert revoked["allow_cloud_egress"] is False
    assert revoked["consent"]["granted"] is False


async def _put(repo, mode, provider, *, api_key=None, base_url=None, fallback=None):
    return await mod.put_intelligence(
        request=_request(),
        body=mod.ApplyIntelligenceRequest(
            mode=mode,
            primary=mod.PrimaryInput(
                provider=provider, model="m", api_key=api_key, base_url=base_url
            ),
            fallback=fallback,
        ),
        session=_FakeSession(),
    )


async def _grant():
    view = await mod.post_consent(
        body=mod.ConsentRequest(granted=True, consent_version="2026-06"), session=_FakeSession()
    )
    assert view["allow_cloud_egress"] is True
    return view


async def test_consent_to_one_provider_does_not_carry_over_to_another(repo):
    """Consent to A, switch to local, then to cloud with B: B must not get data."""
    await _put(repo, "cloud", "deepseek", api_key="k")
    await _grant()

    await _put(repo, "local", "ollama", base_url="http://ollama:11434")
    view = await _put(repo, "cloud", "openrouter", api_key="or")

    assert view["allow_cloud_egress"] is False
    assert view["consent"]["granted"] is False
    assert "consent_revoked" in repo.audit


async def test_a_mode_change_revokes_consent_until_it_is_granted_again(repo):
    await _put(repo, "cloud", "deepseek", api_key="k")
    await _grant()

    await _put(repo, "local", "deepseek")
    view = await _put(repo, "cloud", "deepseek")
    assert view["allow_cloud_egress"] is False

    await _grant()


async def test_a_new_cloud_fallback_revokes_consent(repo):
    await _put(repo, "cloud", "deepseek", api_key="k")
    await _grant()

    view = await _put(
        repo,
        "cloud",
        "deepseek",
        fallback=[mod.ConnectionInput(provider="openrouter", model="o", api_key="or")],
    )
    assert view["allow_cloud_egress"] is False


async def test_resaving_the_same_destinations_keeps_consent(repo):
    """Same mode and cloud destinations: a model change or key rotation keeps it."""
    await _put(repo, "cloud", "deepseek", api_key="k")
    await _grant()

    view = await _put(repo, "cloud", "deepseek", api_key="k2")
    assert view["allow_cloud_egress"] is True
    assert view["consent"]["granted"] is True
    assert "consent_revoked" not in repo.audit


async def _set_redaction(redact: bool):
    return await mod.put_intelligence(
        request=_request(),
        body=mod.ApplyIntelligenceRequest(
            mode="cloud",
            primary=mod.PrimaryInput(provider="deepseek", model="m"),
            redact_cloud_prompts=redact,
        ),
        session=_FakeSession(),
    )


async def test_turning_redaction_off_revokes_consent(repo):
    """Unredacted prompts carry more than what was consented to: ask again."""
    await _put(repo, "cloud", "deepseek", api_key="k")
    assert repo.settings.redact_cloud_prompts is True
    await _grant()

    view = await _set_redaction(False)

    assert view["allow_cloud_egress"] is False
    assert view["consent"]["granted"] is False


async def test_turning_redaction_on_keeps_consent(repo):
    await _put(repo, "cloud", "deepseek", api_key="k")
    await _set_redaction(False)
    await _grant()

    view = await _set_redaction(True)

    assert view["allow_cloud_egress"] is True


# ── test-connection (SSRF-guarded) ──────────────────────────────────────


async def test_test_connection_inline_ok(repo, monkeypatch):
    class _OkClient:
        async def healthcheck(self):
            return HealthcheckResult(
                ok=True, destination="cloud", model="deepseek/x", latency_ms=42
            )

    monkeypatch.setattr(mod, "_make_client", lambda config: _OkClient())
    out = await mod.test_connection(
        request=_request(),
        body=mod.TestConnectionRequest(provider="deepseek", model="deepseek/x", api_key="sk-x"),
        session=_FakeSession(),
    )
    assert out["ok"] is True
    assert out["latency_ms"] == 42
    _no_secret_anywhere(out, "sk-x")


async def test_test_connection_ssrf_returns_400(repo, monkeypatch):
    class _Ssrf:
        async def healthcheck(self):
            raise SsrfError("resolves to non-public address")

    monkeypatch.setattr(mod, "_make_client", lambda config: _Ssrf())
    with pytest.raises(HTTPException) as exc:
        await mod.test_connection(
            request=_request(),
            body=mod.TestConnectionRequest(
                provider="custom", model="m", base_url="https://sneaky.internal", api_key="k"
            ),
            session=_FakeSession(),
        )
    assert exc.value.status_code == 400


async def test_test_connection_requires_provider_or_id(repo):
    with pytest.raises(HTTPException) as exc:
        await mod.test_connection(
            request=_request(), body=mod.TestConnectionRequest(), session=_FakeSession()
        )
    assert exc.value.status_code == 422


async def test_test_connection_stored_records_result(repo, monkeypatch):
    # Seed a stored connection via PUT, then test it by id.
    await mod.put_intelligence(
        request=_request(),
        body=mod.ApplyIntelligenceRequest(
            mode="cloud", primary=mod.PrimaryInput(provider="deepseek", model="m", api_key="k")
        ),
        session=_FakeSession(),
    )
    conn_id = repo.connections[0].id

    class _OkClient:
        async def healthcheck(self):
            return HealthcheckResult(ok=True, destination="cloud", model="m", latency_ms=10)

    monkeypatch.setattr(mod, "_make_client", lambda config: _OkClient())
    out = await mod.test_connection(
        request=_request(),
        body=mod.TestConnectionRequest(connection_id=conn_id),
        session=_FakeSession(),
    )
    assert out["ok"] is True
    assert repo.connections[0].last_test_status == "ok"
    assert "provider_healthcheck" in repo.audit


async def test_test_connection_says_plainly_when_the_saved_key_cannot_be_opened(repo, monkeypatch):
    # The saved key exists but this server's keys cannot open it. The test
    # must answer in the result the page already shows, not a server error,
    # and must not call the provider without a key.
    await mod.put_intelligence(
        request=_request(),
        body=mod.ApplyIntelligenceRequest(
            mode="cloud", primary=mod.PrimaryInput(provider="deepseek", model="m", api_key="k")
        ),
        session=_FakeSession(),
    )
    conn_id = repo.connections[0].id

    async def _cannot_open(session, *, connection_id, owner_id=OWNER):
        raise SavedKeyUnreadable("no ring key matches")

    def _no_provider_call(config):
        raise AssertionError("the provider must not be called without the key")

    monkeypatch.setattr(repo, "get_connection_secret", _cannot_open)
    monkeypatch.setattr(mod, "_make_client", _no_provider_call)
    out = await mod.test_connection(
        request=_request(),
        body=mod.TestConnectionRequest(connection_id=conn_id),
        session=_FakeSession(),
    )
    assert out["ok"] is False
    assert out["error"] == mod.SAVED_KEY_UNREADABLE_MESSAGE
    assert "enter" in out["error"].lower() and "key" in out["error"].lower()
    assert out["destination"] == "cloud"
    assert repo.connections[0].last_test_status == "failed"
    assert "provider_healthcheck" in repo.audit


@pytest.mark.parametrize("stored", [False, True])
@pytest.mark.parametrize("trusted", [False, True])
async def test_connection_preserves_server_local_trust_over_http(
    repo, monkeypatch, stored, trusted
):
    import httpx
    from fastapi import FastAPI

    # Documentation address; provider I/O is mocked, never sent to a LAN.
    host = "192.0.2.46"
    base_url = f"http://{host}:11434"
    hosts = (host,) if trusted else ()
    calls = []

    async def complete(**kwargs):
        calls.append(kwargs)
        return None

    # Keep the real HealthLLMClient classification and SSRF guard.
    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=complete))
    app = FastAPI()
    app.state.analysis_config = _request(trusted=hosts).app.state.analysis_config
    app.dependency_overrides[mod.get_session] = lambda: _FakeSession()
    app.dependency_overrides[mod.verify_api_key] = lambda: None
    app.include_router(mod.router)
    payload = {"provider": "ollama", "model": "llama3.1:8b", "base_url": base_url}
    if stored:
        # A stored destination label must not override current server trust.
        conn = await repo.upsert_connection(
            _FakeSession(), provider="ollama", destination="local", base_url=base_url
        )
        payload = {"connection_id": conn.id, "model": "llama3.1:8b"}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/api/v2/intelligence/test-connection", json=payload)

    if trusted:
        assert response.status_code == 200, response.text
        assert response.json()["ok"] is True
        assert response.json()["destination"] == "local"
        assert len(calls) == 1
        assert calls[0]["api_base"] == base_url
        assert calls[0]["max_tokens"] == 1
        assert calls[0]["messages"] == [{"role": "user", "content": "ping"}]
        if stored:
            assert "provider_healthcheck" in repo.audit
    else:
        assert response.status_code == 400
        assert response.json()["detail"].startswith("unsafe target:")
        assert calls == []


# ── detect-local (Phase 4 easy-local discovery) ─────────────────────────


async def test_probe_ollama_parses_models(monkeypatch):
    import httpx

    real_client = httpx.AsyncClient  # capture before patching to avoid recursion

    def handler(request):
        return httpx.Response(200, json={"models": [{"name": "llama3.1:8b"}, {"name": "qwen3"}]})

    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler))
    )
    out = await mod._probe_ollama("http://ollama:11434")
    assert out == {
        "url": "http://ollama:11434",
        "reachable": True,
        "models": ["llama3.1:8b", "qwen3"],
    }


async def test_probe_ollama_unreachable_is_not_an_error():
    # A refused connection is a normal "not reachable" answer, never a raise.
    out = await mod._probe_ollama("http://127.0.0.1:1")
    assert out["reachable"] is False
    assert out["models"] == []


async def test_detect_local_aggregates_known_endpoints(monkeypatch):
    async def fake_probe(url):
        return {"url": url, "reachable": url.endswith("ollama:11434"), "models": ["m"]}

    monkeypatch.setattr(mod, "_probe_ollama", fake_probe)
    out = await mod.detect_local()
    urls = [c["url"] for c in out["candidates"]]
    assert urls == list(mod._LOCAL_OLLAMA_URLS)
    assert out["candidates"][0]["reachable"] is True  # the sidecar

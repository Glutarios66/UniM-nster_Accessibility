"""REST API with API keys (api/auth.py): access only with a key, own objects only, limits."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def api(svc):
    from pdfa11y.api.app import create_app
    from pdfa11y.api.auth import KeyStore
    ks = KeyStore(svc.db)
    with TestClient(create_app(svc, embedded_worker=False, auth=True)) as c:
        yield c, ks


def _h(plain):
    return {"X-API-Key": plain}


def _upload(c, fixtures_dir, plain, name="memo.pdf", path=("eval", "memo.pdf"), pipeline="baseline"):
    with open(fixtures_dir.joinpath(*path), "rb") as fh:
        return c.post("/jobs/remediate", headers=_h(plain), files={"file": (name, fh, "application/pdf")},
                      data={"pipeline": pipeline})


def test_key_required_and_hash_only(api, svc):
    c, ks = api
    assert c.get("/health").status_code == 200                  # public
    assert c.get("/pipelines").status_code == 401                # no key
    assert c.get("/pipelines", headers=_h("pa11y_wrong")).status_code == 401
    k, plain = ks.create("tester")
    assert c.get("/pipelines", headers=_h(plain)).status_code == 200
    assert c.get("/pipelines", headers={"Authorization": f"Bearer {plain}"}).status_code == 200
    assert k.key_hash != plain and plain not in str(svc.db.engine.url)
    ks.revoke(k.id)
    assert c.get("/pipelines", headers=_h(plain)).status_code == 401


def test_users_see_only_their_own_runs(api, fixtures_dir):
    c, ks = api
    _, alice = ks.create("alice")
    _, bob = ks.create("bob")
    r = _upload(c, fixtures_dir, alice)
    assert r.status_code == 202
    run_id, job_id = r.json()["run_ids"][0], r.json()["job_id"]
    assert c.get(f"/runs/{run_id}", headers=_h(alice)).status_code == 200
    for url in (f"/runs/{run_id}", f"/jobs/{job_id}", f"/runs/{run_id}/artifacts/output_pdf"):
        assert c.get(url, headers=_h(bob)).status_code == 404   # not even confirmed to exist
    docs_alice = c.get("/documents", headers=_h(alice)).json()
    assert len(docs_alice) == 1 and c.get("/documents", headers=_h(bob)).json() == []
    assert c.post("/jobs/batch-documents", headers=_h(bob),
                  json={"document_ids": [docs_alice[0]["id"]], "pipeline": "baseline"}).status_code == 404


def test_pipeline_ai_quota_and_page_limits(api, fixtures_dir):
    c, ks = api
    _, plain = ks.create("limited", runs_per_day=1, max_pages=100)
    assert _upload(c, fixtures_dir, plain, pipeline="image_first").status_code == 403   # not in the allowed list
    _, custom = ks.create("custom", allow_ai=False, pipelines=["hybrid"])
    assert _upload(c, fixtures_dir, custom, pipeline="hybrid").status_code == 403       # needs GenAI, no permission
    assert _upload(c, fixtures_dir, plain).status_code == 202
    assert _upload(c, fixtures_dir, plain).status_code == 429                           # 1 run per day
    _, tiny = ks.create("tiny", max_pages=0)
    assert _upload(c, fixtures_dir, tiny).status_code == 413
    assert c.post("/experiments", headers=_h(plain), json={"name": "x"}).status_code == 403


def test_non_ai_keys_force_deterministic_runs(api, svc, fixtures_dir):
    c, ks = api
    _, plain = ks.create("noai", allow_ai=False)
    run_id = _upload(c, fixtures_dir, plain, pipeline="auto").json()["run_ids"][0]
    from pdfa11y.infrastructure.db import Run
    with svc.db.session() as s:
        assert s.get(Run, run_id).options.get("deny_external_ai") is True


def test_new_keys_get_genai_by_default(api, svc, fixtures_dir):
    """D49: a key created without options may use GenAI, including hybrid; --no-ai still switches it off."""
    from pdfa11y.api.auth import KeyStore
    from pdfa11y.infrastructure.db import Run
    c, ks = api
    k, plain = ks.create("default")
    assert k.allow_ai is True and "hybrid" in KeyStore.allowed_pipelines(k)
    run_id = _upload(c, fixtures_dir, plain, pipeline="hybrid").json()["run_ids"][0]
    with svc.db.session() as s:
        assert not s.get(Run, run_id).options.get("deny_external_ai")
    _, off = ks.create("off", allow_ai=False)
    assert _upload(c, fixtures_dir, off, pipeline="hybrid").status_code == 403


def test_rate_limit(api):
    c, ks = api
    _, plain = ks.create("chatty", requests_per_minute=3)
    codes = [c.get("/pipelines", headers=_h(plain)).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


def test_same_content_does_not_reveal_another_users_file_name(api, fixtures_dir, svc):
    """D70: documents are shared by content. Bob uploading the file Alice uploaded must not see Alice's file name or
    upload time, nor get her name into his run (title fallback, manifest), nor see her runs."""
    c, ks = api
    _, alice = ks.create("alice")
    _, bob = ks.create("bob")
    ra = _upload(c, fixtures_dir, alice, name="Mietvertrag_Alice_Mueller.pdf")
    rb = _upload(c, fixtures_dir, bob, name="bob_copy.pdf")
    assert ra.status_code == rb.status_code == 202
    docs_bob = c.get("/documents", headers=_h(bob)).json()
    assert [d["filename"] for d in docs_bob] == ["bob_copy.pdf"]
    assert "Alice" not in str(docs_bob)
    run_b = rb.json()["run_ids"][0]
    svc.execute_run(run_b)
    man = (svc.storage.run_dir(run_b) / "manifest.json").read_text()
    assert "Mueller" not in man and "bob_copy.pdf" in man
    rows = c.get(f"/jobs/{rb.json()['job_id']}/comparison", headers=_h(bob)).json()["rows"]
    assert [r["filename"] for r in rows] == ["bob_copy.pdf"]
    assert c.get(f"/runs/{ra.json()['run_ids'][0]}", headers=_h(bob)).status_code == 404
    with open(fixtures_dir.joinpath("eval", "memo.pdf"), "rb") as fh:
        up = c.post("/documents", headers=_h(bob), files={"file": ("again.pdf", fh, "application/pdf")})
    assert up.json()["filename"] == "bob_copy.pdf"  # his own first name for this content, never Alice's

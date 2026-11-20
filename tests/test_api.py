"""REST API end-to-end (same service core as the CLI)."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient


def test_api_remediate_download_and_rerun(fixtures_dir, svc):
    from pdfa11y.api.app import create_app
    from pdfa11y.workers.worker import drain
    app = create_app(svc, embedded_worker=False)
    with TestClient(app) as c:
        assert c.get("/health").json()["status"] == "ok"
        assert {p["name"] for p in c.get("/pipelines").json()} >= {"baseline", "auto", "hybrid", "image_first"}
        with open(fixtures_dir / "pilot" / "report_figure.pdf", "rb") as fh:
            r = c.post("/jobs/remediate", files={"file": ("report.pdf", fh, "application/pdf")},
                       data={"pipeline": "auto", "options": "{}"})
        assert r.status_code == 202
        acc = r.json()
        run_id = acc["run_ids"][0]
        assert c.get(f"/runs/{run_id}").json()["status"] == "queued"  # handler did not block
        drain(svc, 1)
        run = c.get(f"/runs/{run_id}").json()  # short summary by default
        assert run["status"] in ("succeeded", "partial") and run["route"] and run["run_id"] == run_id
        assert run["output_pdf"] == f"/runs/{run_id}/artifacts/output_pdf" and "stages" not in run
        assert set(run) <= {"run_id", "status", "pipeline", "route", "duration_s", "verapdf_compliant", "error",
                            "incomplete_steps", "output_pdf", "details"}
        full = c.get(f"/runs/{run_id}", params={"details": "true"}).json()
        assert full["id"] == run_id and full["route"]["pipeline"] and full["stages"]
        pdf = c.get(f"/runs/{run_id}/artifacts/output_pdf")
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
        ir = c.get(f"/runs/{run_id}/artifacts/ir").json()
        rep = c.get(f"/runs/{run_id}/report").json()
        assert rep["requirements"] and "metrics" in rep
        fig = next(e["id"] for e in ir["elements"].values() if e["role"] == "Figure")
        r2 = c.post(f"/runs/{run_id}/rerun", json={"from_stage": "enrich",
                                                    "edits": [{"element_id": fig, "alt": "API-EDITED alt text"}]})
        assert r2.status_code == 202
        drain(svc, 1)
        rid2 = r2.json()["run_ids"][0]
        out = c.get(f"/runs/{rid2}/artifacts/output_pdf").content
        tmp = svc.settings.home / "api_rerun.pdf"
        tmp.write_bytes(out)
        from pdfa11y.devtools.inspect import structure_tree
        assert "API-EDITED alt text" in json.dumps(structure_tree(tmp))
        assert c.get("/runs/nope").status_code == 404
        bad = c.post("/jobs/remediate", files={"file": ("x.pdf", b"garbage", "application/pdf")}, data={"pipeline": "auto"})
        assert bad.status_code == 422


def test_api_compare_and_evaluate(fixtures_dir, svc):
    from pdfa11y.api.app import create_app
    from pdfa11y.workers.worker import drain
    with TestClient(create_app(svc, embedded_worker=False)) as c:
        with open(fixtures_dir / "eval" / "memo.pdf", "rb") as fh:
            doc = c.post("/documents", files={"file": ("memo.pdf", fh, "application/pdf")}).json()
        j = c.post("/jobs/compare", json={"document_id": doc["id"], "pipelines": ["baseline", "hybrid"]}).json()
        with open(fixtures_dir / "eval" / "memo.pdf", "rb") as fh:
            e = c.post("/jobs/evaluate", files={"file": ("memo.pdf", fh, "application/pdf")}).json()
        drain(svc, 2)
        rows = c.get(f"/jobs/{j['job_id']}/comparison").json()["rows"]
        assert {r["pipeline"]: r["status"] for r in rows} == {"baseline": "succeeded", "hybrid": "unavailable"}
        er = c.get(f"/runs/{e['run_ids'][0]}/report").json()
        s01 = next(x for x in er["checks"] if x["check_id"] == "S01")
        assert s01["status"] == "fail" and s01["failure_kind"] == "absent_feature"  # untagged input
        v = c.post("/pipelines/validate", content="name: x\nsteps: [{stage: parse, adapter: nope}]",
                   headers={"content-type": "text/plain"}).json()
        assert v["valid"] is False

import importlib
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def isolated_db(monkeypatch, tmp_path):
    monkeypatch.setenv("ADMIN_TOKEN", "test-token")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))


def load_app(monkeypatch):
    import config
    import database
    import main

    importlib.reload(config)
    importlib.reload(database)
    importlib.reload(main)
    return main


def test_search_requires_admin_token(monkeypatch):
    main = load_app(monkeypatch)

    class EmptyScraper:
        async def search(self, query, max_results):
            return []

    monkeypatch.setattr(main, "GoogleMapsScraper", EmptyScraper)
    client = TestClient(main.app)

    response = client.post("/api/search?query=dokter&max_results=10")

    assert response.status_code == 401


def test_index_renders(monkeypatch):
    main = load_app(monkeypatch)
    client = TestClient(main.app)

    response = client.get("/")

    assert response.status_code == 200
    assert "GMaps Client Finder" in response.text


def test_search_rejects_excessive_max_results(monkeypatch):
    main = load_app(monkeypatch)

    class EmptyScraper:
        async def search(self, query, max_results):
            return []

    monkeypatch.setattr(main, "GoogleMapsScraper", EmptyScraper)
    client = TestClient(main.app)

    response = client.post(
        "/api/search?query=dokter&max_results=201",
        headers={"X-Admin-Token": "test-token"},
    )

    assert response.status_code == 422


def test_search_reports_scraper_failure(monkeypatch):
    main = load_app(monkeypatch)

    class BrokenScraper:
        async def search(self, query, max_results):
            raise RuntimeError("maps unavailable")

    monkeypatch.setattr(main, "GoogleMapsScraper", BrokenScraper)
    client = TestClient(main.app, raise_server_exceptions=False)

    response = client.post(
        "/api/search?query=dokter&max_results=10",
        headers={"X-Admin-Token": "test-token"},
    )

    assert response.status_code == 502
    assert response.json()["error"] == "scraper_failed"


def test_prospect_mutations_require_admin_token(monkeypatch):
    main = load_app(monkeypatch)
    client = TestClient(main.app)

    toggle_response = client.put("/api/prospects/1/contacted")
    delete_response = client.delete("/api/prospects/1")

    assert toggle_response.status_code == 401
    assert delete_response.status_code == 401


def test_bulk_search_generates_area_queries(monkeypatch):
    main = load_app(monkeypatch)
    calls = []

    class FakeScraper:
        async def search(self, query, max_results):
            calls.append((query, max_results))
            return []

    monkeypatch.setattr(main, "GoogleMapsScraper", FakeScraper)
    client = TestClient(main.app)

    response = client.post(
        "/api/search/bulk",
        json={
            "niches": ["dokter gigi", "klinik kecantikan"],
            "locations": ["Lebak Bulus", "Pondok Labu"],
            "max_results_per_query": 5,
        },
        headers={"X-Admin-Token": "test-token"},
    )

    assert response.status_code == 200
    assert response.json()["queries"] == [
        "dokter gigi Lebak Bulus",
        "dokter gigi Pondok Labu",
        "klinik kecantikan Lebak Bulus",
        "klinik kecantikan Pondok Labu",
    ]
    assert calls == [(query, 5) for query in response.json()["queries"]]


def test_prospect_scoring_prioritizes_reviews_and_rating(monkeypatch):
    main = load_app(monkeypatch)

    hot = main.score_prospect({"rating": 4.8, "reviews": 150, "phone": "628123", "address": "Menteng"})
    cold = main.score_prospect({"rating": 3.1, "reviews": 2, "phone": None, "address": None})

    assert hot > cold
    assert hot >= 80


def test_update_outreach_status_requires_token_and_persists(monkeypatch):
    main = load_app(monkeypatch)
    db = main.SessionLocal()
    phone = f"628{uuid.uuid4().int % 10_000_000_000:010d}"
    try:
        prospect = main.Prospect(name="Klinik Test", phone=phone, score=75)
        db.add(prospect)
        db.commit()
        prospect_id = prospect.id
    finally:
        db.close()

    client = TestClient(main.app)

    unauthorized = client.put(
        f"/api/prospects/{prospect_id}/outreach",
        json={"outreach_status": "first_contact", "notes": "minta video audit"},
    )
    authorized = client.put(
        f"/api/prospects/{prospect_id}/outreach",
        json={"outreach_status": "first_contact", "notes": "minta video audit"},
        headers={"X-Admin-Token": "test-token"},
    )

    assert unauthorized.status_code == 401
    assert authorized.status_code == 200
    assert authorized.json()["outreach_status"] == "first_contact"
    assert authorized.json()["notes"] == "minta video audit"

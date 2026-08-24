import asyncio
import importlib
import sys
import time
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
    monkeypatch.delenv("ACCESS_PASSCODE", raising=False)
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    monkeypatch.delenv("ACCESS_COOKIE_SECURE", raising=False)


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
    assert "DDGS" in response.text
    assert "crosscheckConfigured: true" in response.text


def test_team_passcode_protects_dashboard_and_api(monkeypatch):
    monkeypatch.setenv("ACCESS_PASSCODE", "solivate-only")
    monkeypatch.setenv("SESSION_SECRET", "test-session-secret")
    main = load_app(monkeypatch)
    client = TestClient(main.app)

    dashboard = client.get("/", follow_redirects=False)
    api = client.get("/api/stats")
    login_page = client.get("/login")

    assert dashboard.status_code == 303
    assert dashboard.headers["location"] == "/login?next=/"
    assert api.status_code == 401
    assert login_page.status_code == 200
    assert "Masukkan passcode tim" in login_page.text
    assert 'name="passcode"' in login_page.text


def test_team_passcode_creates_and_clears_secure_session(monkeypatch):
    monkeypatch.setenv("ACCESS_PASSCODE", "solivate-only")
    monkeypatch.setenv("SESSION_SECRET", "test-session-secret")
    main = load_app(monkeypatch)
    client = TestClient(main.app)

    rejected = client.post(
        "/login",
        data={"passcode": "wrong", "next": "/"},
        follow_redirects=False,
    )
    accepted = client.post(
        "/login",
        data={"passcode": "solivate-only", "next": "/"},
        follow_redirects=False,
    )

    assert rejected.status_code == 401
    assert "Passcode tidak cocok" in rejected.text
    assert accepted.status_code == 303
    assert accepted.headers["location"] == "/"
    assert "httponly" in accepted.headers["set-cookie"].lower()
    assert "samesite=strict" in accepted.headers["set-cookie"].lower()
    assert client.get("/").status_code == 200

    logged_out = client.post("/logout", follow_redirects=False)
    assert logged_out.status_code == 303
    assert client.get("/", follow_redirects=False).status_code == 303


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


def test_new_search_keeps_existing_prospects(monkeypatch):
    main = load_app(monkeypatch)
    db = main.SessionLocal()
    try:
        db.add(main.Prospect(name="Prospek Lama", phone="628111111111", score=40))
        db.commit()
    finally:
        db.close()

    class OneResultScraper:
        async def search(self, query, max_results):
            return [{
                "name": "Prospek Baru",
                "phone": "628222222222",
                "address": "Jakarta",
                "rating": 4.6,
                "reviews": 18,
                "category": "Klinik",
                "wa_link": "https://wa.me/628222222222",
                "maps_url": "https://maps.google.com/example",
            }]

    monkeypatch.setattr(main, "GoogleMapsScraper", OneResultScraper)
    client = TestClient(main.app)

    response = client.post(
        "/api/search?query=klinik&max_results=10",
        headers={"X-Admin-Token": "test-token"},
    )
    prospects = client.get("/api/prospects?per_page=10").json()

    assert response.status_code == 200
    assert response.json()["new_prospects"] == 1
    assert prospects["total"] == 2
    assert {item["name"] for item in prospects["items"]} == {"Prospek Lama", "Prospek Baru"}


def test_background_search_job_reports_real_progress_and_completes(monkeypatch):
    main = load_app(monkeypatch)

    class ProgressiveScraper:
        def __init__(self, progress_callback=None, result_callback=None):
            self.progress_callback = progress_callback
            self.result_callback = result_callback

        async def search(self, query, max_results):
            result = {
                "name": "Prospek Job",
                "phone": "628333333333",
                "address": "Depok",
                "rating": 4.4,
                "reviews": 22,
                "category": "Bengkel",
                "wa_link": "https://wa.me/628333333333",
                "maps_url": "https://maps.google.com/job",
            }
            await self.result_callback(result)
            self.progress_callback({
                "stage": "maps", "progress": 62, "message": "Memeriksa listing 4",
                "found": 1, "scanned": 4,
            })
            return [result]

    monkeypatch.setattr(main, "GoogleMapsScraper", ProgressiveScraper)
    with TestClient(main.app) as client:
        accepted = client.post(
            "/api/jobs/search?query=bengkel&max_results=10",
            headers={"X-Admin-Token": "test-token"},
        )
        assert accepted.status_code == 202
        job_id = accepted.json()["job_id"]

        job = None
        for _ in range(50):
            job = client.get(
                f"/api/jobs/{job_id}",
                headers={"X-Admin-Token": "test-token"},
            ).json()
            if job["status"] in {"completed", "failed"}:
                break
            time.sleep(0.01)

    assert job["status"] == "completed"
    assert job["progress"] == 100
    assert job["result"]["new_prospects"] == 1
    assert job["result"]["total_scraped"] == 1


def test_background_job_persists_lead_before_scan_finishes(monkeypatch):
    main = load_app(monkeypatch)

    class SlowIncrementalScraper:
        def __init__(self, progress_callback=None, result_callback=None):
            self.progress_callback = progress_callback
            self.result_callback = result_callback

        async def search(self, query, max_results):
            result = {
                "name": "Lead Langsung",
                "phone": "628444444444",
                "address": "Bogor",
                "rating": 4.5,
                "reviews": 31,
                "category": "Studio",
                "wa_link": "https://wa.me/628444444444",
                "maps_url": "https://maps.google.com/incremental",
            }
            await self.result_callback(result)
            self.progress_callback({"stage": "maps", "progress": 55, "message": "Masih scan", "found": 1})
            await asyncio.sleep(0.3)
            return [result]

    monkeypatch.setattr(main, "GoogleMapsScraper", SlowIncrementalScraper)
    with TestClient(main.app) as client:
        accepted = client.post(
            "/api/jobs/search?query=studio&max_results=10",
            headers={"X-Admin-Token": "test-token"},
        )
        job_id = accepted.json()["job_id"]
        running_job = None
        for _ in range(40):
            running_job = client.get(
                f"/api/jobs/{job_id}", headers={"X-Admin-Token": "test-token"}
            ).json()
            if running_job.get("saved") == 1 and running_job["status"] == "running":
                break
            time.sleep(0.01)
        prospects = client.get("/api/prospects?per_page=10").json()

    assert running_job["status"] == "running"
    assert running_job["saved"] == 1
    assert prospects["total"] == 1
    assert prospects["items"][0]["name"] == "Lead Langsung"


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


def test_crosscheck_requires_serper_key_only_when_serper_is_selected(monkeypatch):
    monkeypatch.setenv("SEARCH_PROVIDER", "serper")
    monkeypatch.delenv("SERPER_API_KEY", raising=False)
    main = load_app(monkeypatch)
    client = TestClient(main.app)

    response = client.post(
        "/api/jobs/crosscheck",
        json={"limit": 10},
        headers={"X-Admin-Token": "test-token"},
    )

    assert response.status_code == 422
    assert "SERPER_API_KEY" in response.json()["detail"]


def test_ddgs_client_runs_in_process_and_caches_queries():
    from crosscheck import DDGSSearchClient

    calls = []

    class FakeDDGS:
        def __init__(self, **options):
            calls.append({"options": options})

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def text(self, query, **options):
            calls[-1].update({"query": query, "search_options": options})
            return [{
                "href": "https://dewakonstruksi.com",
                "title": "Dewa Konstruksi",
                "body": "Kontraktor Bogor",
            }]

    async def run_search():
        search = DDGSSearchClient(
            delay=0, cache_ttl=60, region="id-id", search_factory=FakeDDGS
        )
        first = await search.search('"Dewa Konstruksi" Bogor')
        second = await search.search('"Dewa Konstruksi" Bogor')
        return first, second

    first, second = asyncio.run(run_search())

    assert first == second
    assert first[0]["snippet"] == "Kontraktor Bogor"
    assert len(calls) == 1
    assert calls[0]["search_options"]["region"] == "id-id"
    assert calls[0]["search_options"]["backend"] == "auto"


def test_crosscheck_requires_root_domain_ownership_before_accepting_website():
    from crosscheck import DigitalPresenceCrosschecker

    class StrongFirstResult:
        def __init__(self):
            self.queries = []

        async def search(self, query, limit=10):
            self.queries.append(query)
            return [{
                "url": "https://dewakonstruksi.com/",
                "title": "Dewa Konstruksi Bogor",
                "snippet": "Hubungi 628123456789 untuk jasa kontraktor Bogor",
            }]

    async def run_check():
        search = StrongFirstResult()
        checker = DigitalPresenceCrosschecker(search_client=search)

        async def fake_crawl(_url):
            return {
                "text": "Dewa Konstruksi Bogor 628123456789",
                "links": [],
                "final_url": "https://dewakonstruksi.com/",
                "identity": {
                    "brand_names": ["Dewa Konstruksi"],
                    "schema_types": ["LocalBusiness"],
                    "schema_names": ["Dewa Konstruksi"],
                    "schema_phones": ["628123456789"],
                    "schema_addresses": ["Bogor Jawa Barat"],
                    "same_as": [],
                },
            }

        checker._crawl = fake_crawl
        try:
            result = await checker.check({
                "name": "Dewa Konstruksi",
                "phone": "628123456789",
                "address": "Bogor, Jawa Barat",
                "category": "Kontraktor",
            })
            return result, search.queries
        finally:
            await checker.close()

    result, queries = asyncio.run(run_check())

    assert len(queries) == 5
    assert result["presence_status"] == "WEBSITE_FOUND_SEARCH"
    assert result["official_website"] == "https://dewakonstruksi.com/"
    assert result["total_queries"] == 5


def test_article_mention_is_hard_rejected_even_when_phone_and_name_match():
    from crosscheck import score_candidate, verify_domain_ownership

    prospect = {
        "name": "Klinik Cantik Aulia",
        "phone": "628123456789",
        "address": "Jl. Pajajaran, Bogor, Jawa Barat",
        "category": "Klinik Kecantikan",
    }
    candidate = {
        "url": "https://infobogor.id/artikel/klinik-cantik-aulia-bogor",
        "title": "Klinik Cantik Aulia Bogor",
        "snippet": "Klinik Cantik Aulia dapat dihubungi di 08123456789",
    }
    relevance, _ = score_candidate(prospect, candidate, candidate["snippet"])
    ownership = verify_domain_ownership(
        prospect,
        candidate,
        {
            "text": "Info Bogor Portal Berita Bogor",
            "links": [],
            "final_url": "https://infobogor.id/",
            "identity": {
                "brand_names": ["Info Bogor - Portal Berita Bogor"],
                "schema_types": ["NewsMediaOrganization"],
                "schema_names": ["Info Bogor"],
                "schema_phones": [],
                "schema_addresses": [],
                "same_as": [],
            },
        },
    )

    assert relevance >= 75
    assert ownership["hard_reject"] is True
    assert ownership["ownership_verified"] is False
    assert ownership["ownership_score"] == 0
    assert ownership["site_type"] == "NEWS_MEDIA"


def test_brand_and_domain_similarity_cannot_bypass_strong_ownership_gate():
    from crosscheck import verify_domain_ownership

    ownership = verify_domain_ownership(
        {"name": "Klinik Cantik Aulia", "phone": "628123456789", "address": "Bogor"},
        {"url": "https://klinikkantikaulia.id/promo", "title": "Klinik Cantik Aulia"},
        {
            "text": "Klinik Cantik Aulia layanan kecantikan",
            "links": [],
            "final_url": "https://klinikkantikaulia.id/",
            "identity": {
                "brand_names": ["Klinik Cantik Aulia"],
                "schema_types": ["WebSite"],
                "schema_names": ["Klinik Cantik Aulia"],
                "schema_phones": [],
                "schema_addresses": [],
                "same_as": [],
            },
        },
    )

    assert ownership["ownership_score"] < 70
    assert ownership["strong_signals"] == []
    assert ownership["ownership_verified"] is False


def test_crosscheck_classifies_article_only_results_as_third_party_mention():
    from crosscheck import DigitalPresenceCrosschecker

    class ArticleSearch:
        async def search(self, query, limit=10):
            return [{
                "url": "https://infobogor.id/artikel/klinik-cantik-aulia-bogor",
                "title": "Klinik Cantik Aulia Bogor",
                "snippet": "Hubungi Klinik Cantik Aulia di 628123456789",
            }]

    async def run_check():
        checker = DigitalPresenceCrosschecker(search_client=ArticleSearch())

        async def fake_crawl(_url):
            return {
                "text": "Info Bogor Portal Berita Bogor",
                "links": [],
                "final_url": "https://infobogor.id/",
                "identity": {
                    "brand_names": ["Info Bogor"],
                    "schema_types": ["NewsMediaOrganization"],
                    "schema_names": ["Info Bogor"],
                    "schema_phones": [],
                    "schema_addresses": [],
                    "same_as": [],
                },
            }

        checker._crawl = fake_crawl
        try:
            return await checker.check({
                "name": "Klinik Cantik Aulia",
                "phone": "628123456789",
                "address": "Bogor, Jawa Barat",
                "category": "Klinik Kecantikan",
            })
        finally:
            await checker.close()

    result = asyncio.run(run_check())

    assert result["presence_status"] == "THIRD_PARTY_MENTION"
    assert result["official_website"] is None
    assert result["website_confidence"] == 0
    assert result["evidence"][0]["source"] == "third_party_mention"


def test_crosscheck_job_persists_presence_and_evidence(monkeypatch):
    main = load_app(monkeypatch)
    db = main.SessionLocal()
    try:
        prospect = main.Prospect(
            name="Dewa Konstruksi",
            phone="628123456789",
            address="Bogor, Jawa Barat",
            category="Kontraktor",
            score=70,
        )
        db.add(prospect)
        db.commit()
        prospect_id = prospect.id
    finally:
        db.close()

    class FakeCrosschecker:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def check(self, prospect, progress_callback=None):
            progress_callback(1, 3, '"Dewa Konstruksi" Bogor')
            return {
                "presence_status": "WEBSITE_FOUND_SEARCH",
                "official_website": "https://dewakonstruksi.com/",
                "website_source": "search",
                "website_confidence": 95,
                "social_links": {"instagram": "https://instagram.com/dewakonstruksi/"},
                "evidence": [{
                    "source": "search",
                    "url": "https://dewakonstruksi.com/",
                    "title": "Dewa Konstruksi Bogor",
                    "snippet": "Kontraktor Bogor 08123456789",
                    "confidence": 95,
                    "breakdown": {"phone_match": 45, "name_match": 25},
                }],
                "errors": [],
            }

    monkeypatch.setattr(main, "DigitalPresenceCrosschecker", FakeCrosschecker)

    async def provider_ready():
        return None

    monkeypatch.setattr(main, "_ensure_search_provider_ready", provider_ready)
    with TestClient(main.app) as client:
        accepted = client.post(
            "/api/jobs/crosscheck",
            json={"prospect_ids": [prospect_id], "force": True},
            headers={"X-Admin-Token": "test-token"},
        )
        assert accepted.status_code == 202
        job_id = accepted.json()["job_id"]
        for _ in range(50):
            job = client.get(
                f"/api/jobs/{job_id}", headers={"X-Admin-Token": "test-token"}
            ).json()
            if job["status"] in {"completed", "failed"}:
                break
            time.sleep(0.01)
        detail = client.get(f"/api/prospects/{prospect_id}/crosscheck").json()
        filtered = client.get("/api/prospects?presence_status=WEBSITE_FOUND_SEARCH").json()
        stats = client.get("/api/stats").json()

    assert job["status"] == "completed"
    assert job["result"]["website_found"] == 1
    assert detail["prospect"]["official_website"] == "https://dewakonstruksi.com/"
    assert detail["prospect"]["website_confidence"] == 95
    assert detail["evidence"][0]["match_breakdown"]["phone_match"] == 45
    assert filtered["total"] == 1
    assert stats["presence"]["WEBSITE_FOUND_SEARCH"] == 1


def test_identity_scoring_rejects_directory_and_rewards_phone_match():
    from crosscheck import score_candidate

    prospect = {
        "name": "Dewa Konstruksi",
        "phone": "628123456789",
        "address": "Bogor, Jawa Barat",
        "category": "Kontraktor",
    }
    official_score, official_breakdown = score_candidate(
        prospect,
        {"url": "https://dewakonstruksi.com", "title": "Dewa Konstruksi Bogor", "snippet": "Kontraktor terpercaya"},
        "Dewa Konstruksi Bogor hubungi +62 812-3456-789",
    )
    directory_score, directory_breakdown = score_candidate(
        prospect,
        {"url": "https://indonetwork.co.id/dewa-konstruksi", "title": "Dewa Konstruksi", "snippet": "Bogor"},
    )

    assert official_score >= 75
    assert official_breakdown["phone_match"] == 45
    assert directory_breakdown["directory_penalty"] == -50
    assert directory_score < official_score


def test_crosscheck_provider_failure_is_uncertain_not_confirmed():
    from crosscheck import DigitalPresenceCrosschecker

    class FailingSearch:
        async def search(self, query, limit=10):
            raise RuntimeError("provider timeout")

    async def run_check():
        checker = DigitalPresenceCrosschecker(
            api_key="fake", endpoint="https://example.test", search_client=FailingSearch()
        )
        try:
            return await checker.check({"name": "Bisnis Test", "phone": "628123456789", "address": "Bogor"})
        finally:
            await checker.close()

    result = asyncio.run(run_check())

    assert result["presence_status"] == "UNCERTAIN"
    assert result["successful_queries"] == 0
    assert result["errors"]


def test_crosscheck_confirms_absence_only_after_all_queries_succeed():
    from crosscheck import DigitalPresenceCrosschecker

    class EmptySearch:
        async def search(self, query, limit=10):
            return []

    async def run_check():
        checker = DigitalPresenceCrosschecker(
            api_key="fake", endpoint="https://example.test", search_client=EmptySearch()
        )
        try:
            return await checker.check({"name": "Bisnis Test", "phone": "628123456789", "address": "Bogor"})
        finally:
            await checker.close()

    result = asyncio.run(run_check())

    assert result["presence_status"] == "NO_WEBSITE_CONFIRMED"
    assert result["successful_queries"] == result["total_queries"]


def test_prospect_table_supports_column_sorting_and_direction(monkeypatch):
    main = load_app(monkeypatch)
    db = main.SessionLocal()
    try:
        db.add_all([
            main.Prospect(name="Zulu Studio", phone="628700000001", score=30, rating=4.1, presence_status="SOCIAL_ONLY"),
            main.Prospect(name="Alpha Studio", phone="628700000002", score=90, rating=4.8, presence_status="NO_WEBSITE_CONFIRMED"),
            main.Prospect(name="Metro Studio", phone="628700000003", score=60, rating=4.4, presence_status="WEBSITE_FOUND_SEARCH"),
        ])
        db.commit()
    finally:
        db.close()
    client = TestClient(main.app)

    by_name = client.get("/api/prospects?sort=name&sort_dir=asc").json()["items"]
    by_score = client.get("/api/prospects?sort=score&sort_dir=desc").json()["items"]
    by_presence = client.get("/api/prospects?sort=presence&sort_dir=asc").json()["items"]

    assert [item["name"] for item in by_name] == ["Alpha Studio", "Metro Studio", "Zulu Studio"]
    assert [item["score"] for item in by_score] == [90, 60, 30]
    assert [item["presence_status"] for item in by_presence] == [
        "NO_WEBSITE_CONFIRMED", "SOCIAL_ONLY", "WEBSITE_FOUND_SEARCH"
    ]

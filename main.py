import asyncio
import hashlib
import hmac
import json
import time
import uuid
from datetime import datetime, timezone

from fastapi import Body, Depends, FastAPI, Form, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import asc, case, desc, func, insert
from sqlalchemy.exc import IntegrityError
from database import CrosscheckEvidence, SessionLocal, Prospect, SearchHistory, init_db
from crosscheck import DigitalPresenceCrosschecker
from scraper import GoogleMapsScraper
import config

app = FastAPI(title="GMaps Client Finder")
templates = Jinja2Templates(directory=str(config.BASE_DIR / "templates"))
app.mount("/static", StaticFiles(directory=str(config.BASE_DIR / "static")), name="static")

init_db()

search_jobs = {}
search_tasks = {}
login_failures = {}

SESSION_COOKIE = "gmaps_access"
LOGIN_WINDOW_SECONDS = 10 * 60
LOGIN_MAX_FAILURES = 5


def _session_signature(issued_at: str):
    return hmac.new(
        config.SESSION_SECRET.encode("utf-8"),
        issued_at.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()


def _new_session_token():
    issued_at = str(int(time.time()))
    return f"{issued_at}.{_session_signature(issued_at)}"


def _has_valid_session(request: Request):
    token = request.cookies.get(SESSION_COOKIE, "")
    try:
        issued_at, signature = token.split(".", 1)
        timestamp = int(issued_at)
    except (TypeError, ValueError):
        return False
    age = int(time.time()) - timestamp
    max_age = config.ACCESS_SESSION_HOURS * 3600
    return -300 <= age <= max_age and hmac.compare_digest(signature, _session_signature(issued_at))


def _request_ip(request: Request):
    forwarded = request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for", "").split(",")[0]
    return forwarded.strip() or (request.client.host if request.client else "unknown")


def _recent_login_failures(request: Request):
    now = time.monotonic()
    ip = _request_ip(request)
    recent = [stamp for stamp in login_failures.get(ip, []) if now - stamp < LOGIN_WINDOW_SECONDS]
    if recent:
        login_failures[ip] = recent
    else:
        login_failures.pop(ip, None)
    return ip, recent


@app.middleware("http")
async def require_team_session(request: Request, call_next):
    if not config.ACCESS_PASSCODE:
        return await call_next(request)
    path = request.url.path
    if path == "/login" or path.startswith("/static/"):
        return await call_next(request)
    admin_header = request.headers.get("x-admin-token", "")
    if _has_valid_session(request) or (
        config.ADMIN_TOKEN and hmac.compare_digest(admin_header, config.ADMIN_TOKEN)
    ):
        return await call_next(request)
    if path.startswith("/api/"):
        return JSONResponse({"detail": "team authentication required"}, status_code=401)
    return RedirectResponse(url=f"/login?next={path}", status_code=303)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def require_admin(x_admin_token: str | None = Header(default=None)):
    if not config.ADMIN_TOKEN or x_admin_token != config.ADMIN_TOKEN:
        raise HTTPException(status_code=401, detail="invalid admin token")


async def _ensure_search_provider_ready():
    if config.SEARCH_PROVIDER == "ddgs":
        return
    if config.SEARCH_PROVIDER == "serper":
        if not config.SERPER_API_KEY:
            raise HTTPException(status_code=422, detail="SERPER_API_KEY belum diset untuk provider Serper.")
        return
    raise HTTPException(status_code=422, detail="SEARCH_PROVIDER harus 'ddgs' atau 'serper'.")


def score_prospect(result):
    rating = float(result.get("rating") or 0)
    reviews = int(result.get("reviews") or 0)
    score = 0
    if result.get("phone"):
        score += 25
    if result.get("address"):
        score += 10
    score += min(35, reviews // 4)
    if rating >= 4.7:
        score += 30
    elif rating >= 4.3:
        score += 22
    elif rating >= 4.0:
        score += 14
    elif rating >= 3.5:
        score += 6
    return min(score, 100)


def build_bulk_queries(niches, locations):
    queries = []
    seen = set()
    for niche in niches:
        clean_niche = " ".join(niche.split())
        if not clean_niche:
            continue
        for location in locations:
            clean_location = " ".join(location.split())
            if not clean_location:
                continue
            query = f"{clean_niche} {clean_location}"
            key = query.lower()
            if key not in seen:
                queries.append(query)
                seen.add(key)
    return queries


def save_results(db, query, results):
    unique_results = {}
    for r in results:
        phone = r.get("phone")
        if not phone:
            continue
        unique_results.setdefault(phone, r)
    if not unique_results:
        return 0

    phones = list(unique_results)
    existing = {
        phone for (phone,) in db.query(Prospect.phone).filter(Prospect.phone.in_(phones)).all()
    }
    rows = []
    for phone, result in unique_results.items():
        if phone in existing:
            continue
        rows.append({
            "name": result.get("name") or "Tanpa nama",
            "phone": phone,
            "address": result.get("address"),
            "rating": result.get("rating"),
            "reviews": result.get("reviews"),
            "category": result.get("category"),
            "search_query": query,
            "wa_link": result.get("wa_link"),
            "maps_url": result.get("maps_url"),
            "score": score_prospect(result),
            "contacted": False,
            "outreach_status": "new",
            "notes": "",
            "created_at": datetime.now(timezone.utc),
        })
    if not rows:
        return 0
    try:
        db.execute(insert(Prospect), rows)
        db.commit()
        return len(rows)
    except IntegrityError:
        db.rollback()
        count = 0
        for row in rows:
            if db.query(Prospect.id).filter(Prospect.phone == row["phone"]).first():
                continue
            try:
                db.execute(insert(Prospect), [row])
                db.commit()
                count += 1
            except IntegrityError:
                db.rollback()
        return count


def _utc_now():
    return datetime.now(timezone.utc).isoformat()


def _create_job(kind, total_queries=1):
    if len(search_jobs) >= 50:
        finished = [job_id for job_id, job in search_jobs.items() if job["status"] in {"completed", "failed", "cancelled"}]
        for job_id in finished[: max(1, len(search_jobs) - 49)]:
            search_jobs.pop(job_id, None)
            search_tasks.pop(job_id, None)
    job_id = uuid.uuid4().hex
    search_jobs[job_id] = {
        "job_id": job_id, "kind": kind, "status": "queued", "stage": "browser",
        "progress": 0, "message": "Menunggu worker lokal.", "found": 0, "saved": 0,
        "scanned": 0, "total_queries": total_queries, "current_query": 0,
        "created_at": _utc_now(), "updated_at": _utc_now(), "result": None, "error": None,
    }
    return job_id


def _update_job(job_id, **values):
    job = search_jobs.get(job_id)
    if not job:
        return
    if "progress" in values:
        values["progress"] = max(job.get("progress", 0), min(100, int(values["progress"])))
    job.update(values)
    job["updated_at"] = _utc_now()


def _decode_json(value, fallback):
    try:
        return json.loads(value) if value else fallback
    except (TypeError, ValueError):
        return fallback


def _prospect_payload(prospect):
    return {
        "id": prospect.id,
        "name": prospect.name,
        "phone": prospect.phone,
        "address": prospect.address,
        "rating": prospect.rating,
        "reviews": prospect.reviews,
        "category": prospect.category,
        "search_query": prospect.search_query,
        "wa_link": prospect.wa_link,
        "maps_url": prospect.maps_url,
        "contacted": prospect.contacted,
        "score": prospect.score,
        "outreach_status": prospect.outreach_status,
        "notes": prospect.notes,
        "last_contacted_at": prospect.last_contacted_at.isoformat() if prospect.last_contacted_at else None,
        "crosscheck_status": prospect.crosscheck_status or "pending",
        "presence_status": prospect.presence_status or "PENDING",
        "official_website": prospect.official_website,
        "website_source": prospect.website_source,
        "website_confidence": prospect.website_confidence or 0,
        "social_links": _decode_json(prospect.social_links, {}),
        "crosscheck_error": prospect.crosscheck_error,
        "crosschecked_at": prospect.crosschecked_at.isoformat() if prospect.crosschecked_at else None,
        "created_at": prospect.created_at.isoformat() if prospect.created_at else None,
    }


async def _run_single_job(job_id, query, max_results):
    _update_job(job_id, status="running", message="Menyiapkan browser lokal.")
    saved_count = 0

    def on_progress(payload):
        _update_job(job_id, **payload)

    async def on_result(result):
        nonlocal saved_count
        db = SessionLocal()
        try:
            saved_count += save_results(db, query, [result])
        finally:
            db.close()
        _update_job(
            job_id, saved=saved_count,
            message=f"{saved_count} prospek baru sudah aman di SQLite.",
        )

    try:
        scraper = GoogleMapsScraper(progress_callback=on_progress, result_callback=on_result)
        results = await scraper.search(query, max_results)
        _update_job(job_id, stage="database", progress=93, message=f"Menyimpan {len(results)} hasil ke SQLite.")
        db = SessionLocal()
        try:
            saved_count += save_results(db, query, results)
            db.add(SearchHistory(query=query, results_count=saved_count))
            db.commit()
        finally:
            db.close()
        result = {"query": query, "new_prospects": saved_count, "total_scraped": len(results)}
        _update_job(job_id, status="completed", stage="database", progress=100, found=len(results), saved=saved_count, message=f"Selesai. {saved_count} prospek baru disimpan.", result=result)
    except asyncio.CancelledError:
        _update_job(job_id, status="cancelled", message="Scan dibatalkan.")
    except Exception as exc:
        _update_job(job_id, status="failed", message=str(exc), error=str(exc))


async def _run_bulk_job(job_id, queries, max_results):
    _update_job(job_id, status="running", message="Menyiapkan bulk scan.")
    summaries = []
    total_new = 0
    try:
        for index, query in enumerate(queries):
            _update_job(job_id, current_query=index + 1, message=f"Query {index + 1}/{len(queries)}: {query}")
            query_new = 0

            def on_progress(payload, query_index=index, current=query):
                local_progress = payload.pop("progress", 0)
                overall = int(((query_index + local_progress / 100) / len(queries)) * 96)
                payload["message"] = f"[{query_index + 1}/{len(queries)}] {current} — {payload.get('message', '')}"
                _update_job(job_id, progress=overall, **payload)

            async def on_result(result):
                nonlocal total_new, query_new
                db = SessionLocal()
                try:
                    inserted = save_results(db, query, [result])
                finally:
                    db.close()
                total_new += inserted
                query_new += inserted
                _update_job(job_id, saved=total_new, message=f"{total_new} prospek baru sudah aman di SQLite.")

            try:
                scraper = GoogleMapsScraper(progress_callback=on_progress, result_callback=on_result)
                results = await scraper.search(query, max_results)
                _update_job(job_id, stage="database", message=f"[{index + 1}/{len(queries)}] Menyimpan hasil ke SQLite.")
                db = SessionLocal()
                try:
                    fallback_count = save_results(db, query, results)
                    query_new += fallback_count
                    total_new += fallback_count
                    db.add(SearchHistory(query=query, results_count=query_new))
                    db.commit()
                finally:
                    db.close()
                summaries.append({"query": query, "status": "ok", "new_prospects": query_new, "total_scraped": len(results)})
            except Exception as exc:
                if query_new:
                    db = SessionLocal()
                    try:
                        db.add(SearchHistory(query=query, results_count=query_new))
                        db.commit()
                    finally:
                        db.close()
                summaries.append({"query": query, "status": "error", "detail": str(exc), "new_prospects": query_new, "total_scraped": 0})
        result = {"queries": queries, "summary": summaries, "new_prospects": total_new}
        _update_job(job_id, status="completed", stage="database", progress=100, message=f"Bulk scan selesai. {total_new} prospek baru disimpan.", result=result)
    except asyncio.CancelledError:
        _update_job(job_id, status="cancelled", message="Bulk scan dibatalkan.")


async def _run_crosscheck_job(job_id, prospect_ids):
    total = len(prospect_ids)
    processed = 0
    current_id = None
    summary = {
        "processed": 0,
        "website_found": 0,
        "social_only": 0,
        "third_party": 0,
        "no_website": 0,
        "uncertain": 0,
        "failed": 0,
    }
    _update_job(job_id, status="running", stage="browser", message=f"Menyiapkan crosscheck untuk {total} prospek.")
    try:
        async with DigitalPresenceCrosschecker(
            api_key=config.SERPER_API_KEY,
            endpoint=config.SERPER_ENDPOINT,
            provider=config.SEARCH_PROVIDER,
            region=config.DDGS_REGION,
            backend=config.DDGS_BACKEND,
            proxy=config.DDGS_PROXY,
            timeout=config.CROSSCHECK_TIMEOUT,
            delay=config.CROSSCHECK_DELAY,
            cache_ttl=config.CROSSCHECK_CACHE_TTL,
            max_candidates=config.CROSSCHECK_MAX_CANDIDATES,
        ) as checker:
            for index, prospect_id in enumerate(prospect_ids):
                current_id = prospect_id
                db = SessionLocal()
                try:
                    prospect = db.query(Prospect).filter(Prospect.id == prospect_id).first()
                    if not prospect:
                        summary["failed"] += 1
                        continue
                    prospect.crosscheck_status = "running"
                    prospect.crosscheck_error = None
                    db.commit()
                    prospect_data = _prospect_payload(prospect)
                finally:
                    db.close()

                def on_progress(query_index, query_total, query):
                    fraction = query_index / max(1, query_total)
                    progress = int(((index + fraction) / total) * 96)
                    _update_job(
                        job_id,
                        stage="maps",
                        progress=progress,
                        scanned=processed,
                        current_query=index + 1,
                        message=f"[{index + 1}/{total}] Mencari jejak digital {prospect_data['name']}.",
                    )

                try:
                    result = await checker.check(prospect_data, progress_callback=on_progress)
                    db = SessionLocal()
                    try:
                        prospect = db.query(Prospect).filter(Prospect.id == prospect_id).first()
                        if not prospect:
                            raise RuntimeError("Prospek dihapus saat crosscheck berjalan")
                        db.query(CrosscheckEvidence).filter(CrosscheckEvidence.prospect_id == prospect_id).delete()
                        prospect.crosscheck_status = "completed"
                        prospect.presence_status = result["presence_status"]
                        prospect.official_website = result["official_website"]
                        prospect.website_source = result["website_source"]
                        prospect.website_confidence = result["website_confidence"]
                        prospect.social_links = json.dumps(result["social_links"], ensure_ascii=False)
                        prospect.crosscheck_error = "; ".join(result.get("errors") or [])[:2000] or None
                        prospect.crosschecked_at = datetime.now(timezone.utc)
                        for evidence in result["evidence"]:
                            db.add(CrosscheckEvidence(
                                prospect_id=prospect_id,
                                source=evidence["source"],
                                url=evidence["url"],
                                title=evidence.get("title"),
                                snippet=evidence.get("snippet"),
                                confidence=evidence.get("confidence", 0),
                                match_breakdown=json.dumps(evidence.get("breakdown") or {}, ensure_ascii=False),
                            ))
                        db.commit()
                    finally:
                        db.close()
                    status = result["presence_status"]
                    if status in {"WEBSITE_FOUND_SEARCH", "WEBSITE_FOUND_SOCIAL", "WEBSITE_FOUND_MAPS"}:
                        summary["website_found"] += 1
                    elif status == "SOCIAL_ONLY":
                        summary["social_only"] += 1
                    elif status == "THIRD_PARTY_MENTION":
                        summary["third_party"] += 1
                    elif status == "NO_WEBSITE_CONFIRMED":
                        summary["no_website"] += 1
                    else:
                        summary["uncertain"] += 1
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    db = SessionLocal()
                    try:
                        prospect = db.query(Prospect).filter(Prospect.id == prospect_id).first()
                        if prospect:
                            prospect.crosscheck_status = "failed"
                            prospect.presence_status = "UNCERTAIN"
                            prospect.crosscheck_error = str(exc)[:2000]
                            prospect.crosschecked_at = datetime.now(timezone.utc)
                            db.commit()
                    finally:
                        db.close()
                    summary["failed"] += 1
                processed += 1
                summary["processed"] = processed
                _update_job(
                    job_id,
                    stage="database",
                    progress=int((processed / total) * 98),
                    saved=processed,
                    scanned=processed,
                    found=summary["no_website"] + summary["social_only"],
                    message=f"{processed}/{total} prospek selesai dicrosscheck dan disimpan.",
                )
        _update_job(
            job_id,
            status="completed",
            stage="database",
            progress=100,
            saved=processed,
            message=f"Crosscheck selesai. {summary['no_website']} tanpa website; {summary['third_party']} hanya mention pihak ketiga; {summary['social_only']} hanya sosial.",
            result=summary,
        )
    except asyncio.CancelledError:
        if current_id is not None:
            db = SessionLocal()
            try:
                prospect = db.query(Prospect).filter(Prospect.id == current_id, Prospect.crosscheck_status == "running").first()
                if prospect:
                    prospect.crosscheck_status = "pending"
                    db.commit()
            finally:
                db.close()
        _update_job(job_id, status="cancelled", message="Crosscheck dibatalkan; hasil yang sudah selesai tetap tersimpan.")
    except Exception as exc:
        _update_job(job_id, status="failed", message=str(exc), error=str(exc))


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, next: str = Query(default="/")):
    if not config.ACCESS_PASSCODE or _has_valid_session(request):
        destination = next if next.startswith("/") and not next.startswith("//") else "/"
        return RedirectResponse(destination, status_code=303)
    return templates.TemplateResponse(request, "login.html", {"error": None, "next": next})


@app.post("/login", response_class=HTMLResponse)
async def login(request: Request, passcode: str = Form(...), next: str = Form(default="/")):
    if not config.ACCESS_PASSCODE:
        return RedirectResponse("/", status_code=303)
    ip, failures = _recent_login_failures(request)
    if len(failures) >= LOGIN_MAX_FAILURES:
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "Terlalu banyak percobaan. Coba lagi dalam beberapa menit.", "next": next},
            status_code=429,
        )
    if not hmac.compare_digest(passcode, config.ACCESS_PASSCODE):
        if len(login_failures) > 2000:
            login_failures.clear()
        login_failures.setdefault(ip, []).append(time.monotonic())
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "Passcode tidak cocok. Periksa lalu coba lagi.", "next": next},
            status_code=401,
        )
    login_failures.pop(ip, None)
    destination = next if next.startswith("/") and not next.startswith("//") else "/"
    response = RedirectResponse(destination, status_code=303)
    response.set_cookie(
        SESSION_COOKIE,
        _new_session_token(),
        max_age=config.ACCESS_SESSION_HOURS * 3600,
        httponly=True,
        secure=config.ACCESS_COOKIE_SECURE,
        samesite="strict",
        path="/",
    )
    return response


@app.post("/logout")
async def logout():
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(SESSION_COOKIE, path="/", samesite="strict")
    return response


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    provider_configured = config.SEARCH_PROVIDER == "ddgs" or bool(config.SERPER_API_KEY)
    return templates.TemplateResponse(request, "index.html", {
        "admin_token": config.ADMIN_TOKEN,
        "crosscheck_configured": provider_configured,
        "search_provider": config.SEARCH_PROVIDER,
    })


@app.post("/api/search")
async def search(
    query: str = Query(..., min_length=2, max_length=120),
    max_results: int = Query(default=50, ge=1, le=200),
    _: None = Depends(require_admin),
):
    scraper = GoogleMapsScraper()
    try:
        results = await scraper.search(query, max_results)
    except Exception as exc:
        return JSONResponse({"error": "scraper_failed", "detail": str(exc)}, status_code=502)
    db = SessionLocal()
    try:
        count = save_results(db, query, results)
        history = SearchHistory(query=query, results_count=count)
        db.add(history)
        db.commit()
    finally:
        db.close()
    return JSONResponse({"status": "ok", "query": query, "new_prospects": count, "total_scraped": len(results)})


@app.post("/api/search/bulk")
async def bulk_search(payload: dict = Body(...), _: None = Depends(require_admin)):
    niches = payload.get("niches") or []
    locations = payload.get("locations") or []
    max_results = int(payload.get("max_results_per_query") or 20)
    if not isinstance(niches, list) or not isinstance(locations, list):
        raise HTTPException(status_code=422, detail="niches and locations must be lists")
    if max_results < 1 or max_results > 100:
        raise HTTPException(status_code=422, detail="max_results_per_query must be between 1 and 100")
    queries = build_bulk_queries(niches[:20], locations[:300])
    if not queries:
        raise HTTPException(status_code=422, detail="at least one niche and one location are required")
    if len(queries) > 500:
        raise HTTPException(status_code=422, detail="bulk search is limited to 500 queries")

    scraper = GoogleMapsScraper()
    summaries = []
    db = SessionLocal()
    try:
        for query in queries:
            try:
                results = await scraper.search(query, max_results)
            except Exception as exc:
                summaries.append({"query": query, "status": "error", "detail": str(exc), "new_prospects": 0, "total_scraped": 0})
                continue
            count = save_results(db, query, results)
            history = SearchHistory(query=query, results_count=count)
            db.add(history)
            db.commit()
            summaries.append({"query": query, "status": "ok", "new_prospects": count, "total_scraped": len(results)})
    finally:
        db.close()

    return JSONResponse({
        "status": "ok",
        "queries": queries,
        "summary": summaries,
        "new_prospects": sum(item["new_prospects"] for item in summaries),
    })


@app.post("/api/jobs/search", status_code=202)
async def create_search_job(
    query: str = Query(..., min_length=2, max_length=120),
    max_results: int = Query(default=50, ge=1, le=200),
    _: None = Depends(require_admin),
):
    job_id = _create_job("single")
    search_tasks[job_id] = asyncio.create_task(_run_single_job(job_id, query, max_results))
    return JSONResponse({"status": "accepted", "job_id": job_id}, status_code=202)


@app.post("/api/jobs/search/bulk", status_code=202)
async def create_bulk_search_job(payload: dict = Body(...), _: None = Depends(require_admin)):
    niches = payload.get("niches") or []
    locations = payload.get("locations") or []
    max_results = int(payload.get("max_results_per_query") or 20)
    if not isinstance(niches, list) or not isinstance(locations, list):
        raise HTTPException(status_code=422, detail="niches and locations must be lists")
    if max_results < 1 or max_results > 100:
        raise HTTPException(status_code=422, detail="max_results_per_query must be between 1 and 100")
    queries = build_bulk_queries(niches[:20], locations[:300])
    if not queries:
        raise HTTPException(status_code=422, detail="at least one niche and one location are required")
    if len(queries) > 500:
        raise HTTPException(status_code=422, detail="bulk search is limited to 500 queries")
    job_id = _create_job("bulk", len(queries))
    search_tasks[job_id] = asyncio.create_task(_run_bulk_job(job_id, queries, max_results))
    return JSONResponse({"status": "accepted", "job_id": job_id, "total_queries": len(queries)}, status_code=202)


@app.post("/api/jobs/crosscheck", status_code=202)
async def create_crosscheck_job(payload: dict = Body(default={}), _: None = Depends(require_admin)):
    await _ensure_search_provider_ready()
    requested_ids = payload.get("prospect_ids") or []
    force = bool(payload.get("force", False))
    limit = int(payload.get("limit") or 50)
    if not isinstance(requested_ids, list):
        raise HTTPException(status_code=422, detail="prospect_ids harus berupa list")
    if limit < 1 or limit > 100:
        raise HTTPException(status_code=422, detail="limit harus antara 1 dan 100")
    db = SessionLocal()
    try:
        query = db.query(Prospect.id)
        if requested_ids:
            try:
                clean_ids = list(dict.fromkeys(int(value) for value in requested_ids))[:100]
            except (TypeError, ValueError):
                raise HTTPException(status_code=422, detail="prospect_ids harus berisi ID angka")
            query = query.filter(Prospect.id.in_(clean_ids))
        elif not force:
            query = query.filter(Prospect.crosscheck_status.in_(["pending", "failed"]))
        prospect_ids = [row[0] for row in query.order_by(Prospect.id).limit(limit).all()]
    finally:
        db.close()
    if not prospect_ids:
        raise HTTPException(status_code=422, detail="Tidak ada prospek yang perlu dicrosscheck.")
    job_id = _create_job("crosscheck", len(prospect_ids))
    search_tasks[job_id] = asyncio.create_task(_run_crosscheck_job(job_id, prospect_ids))
    return JSONResponse({"status": "accepted", "job_id": job_id, "total_prospects": len(prospect_ids)}, status_code=202)


@app.get("/api/jobs/{job_id}")
async def get_search_job(job_id: str, _: None = Depends(require_admin)):
    job = search_jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job not found")
    return JSONResponse(job)


@app.delete("/api/jobs/{job_id}")
async def cancel_search_job(job_id: str, _: None = Depends(require_admin)):
    job = search_jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job not found")
    if job["status"] not in {"queued", "running"}:
        return JSONResponse({"status": job["status"]})
    task = search_tasks.get(job_id)
    if task and not task.done():
        task.cancel()
    _update_job(job_id, status="cancelled", message="Scan dibatalkan oleh pengguna.")
    return JSONResponse({"status": "cancelled"})


@app.get("/api/prospects")
async def get_prospects(
    contacted: str = Query(default="all"),
    outreach_status: str = Query(default="all"),
    presence_status: str = Query(default="all"),
    search: str = Query(default=""),
    sort: str = Query(default="newest"),
    sort_dir: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=20, ge=1, le=100),
):
    db = SessionLocal()
    try:
        q = db.query(Prospect)
        if contacted == "yes":
            q = q.filter(Prospect.contacted == True)
        elif contacted == "no":
            q = q.filter(Prospect.contacted == False)
        if outreach_status != "all":
            q = q.filter(Prospect.outreach_status == outreach_status)
        if presence_status != "all":
            q = q.filter(Prospect.presence_status == presence_status)
        if search:
            q = q.filter(
                Prospect.name.ilike(f"%{search}%")
                | Prospect.address.ilike(f"%{search}%")
                | Prospect.category.ilike(f"%{search}%")
            )
        presence_rank = case(
            (Prospect.presence_status == "NO_WEBSITE_CONFIRMED", 1),
            (Prospect.presence_status == "THIRD_PARTY_MENTION", 2),
            (Prospect.presence_status == "SOCIAL_ONLY", 3),
            (Prospect.presence_status == "PENDING", 4),
            (Prospect.presence_status == "UNCERTAIN", 5),
            (Prospect.presence_status == "WEBSITE_FOUND_SEARCH", 6),
            (Prospect.presence_status == "WEBSITE_FOUND_SOCIAL", 7),
            else_=7,
        )
        sort_columns = {
            "name": func.lower(Prospect.name),
            "phone": Prospect.phone,
            "rating": Prospect.rating,
            "reviews": Prospect.reviews,
            "score": Prospect.score,
            "presence": presence_rank,
            "pipeline": Prospect.outreach_status,
            "newest": Prospect.created_at,
        }
        sort_column = sort_columns.get(sort, Prospect.created_at)
        order = asc(sort_column) if sort_dir == "asc" else desc(sort_column)
        q = q.order_by(order, desc(Prospect.id))
        total = q.count()
        items = q.offset((page - 1) * per_page).limit(per_page).all()
        return JSONResponse({
            "items": [_prospect_payload(p) for p in items],
            "total": total,
            "page": page,
            "per_page": per_page,
        })
    finally:
        db.close()


@app.get("/api/prospects/{prospect_id}/crosscheck")
async def get_prospect_crosscheck(prospect_id: int):
    db = SessionLocal()
    try:
        prospect = db.query(Prospect).filter(Prospect.id == prospect_id).first()
        if not prospect:
            raise HTTPException(status_code=404, detail="prospect not found")
        evidence = db.query(CrosscheckEvidence).filter(
            CrosscheckEvidence.prospect_id == prospect_id
        ).order_by(desc(CrosscheckEvidence.confidence), CrosscheckEvidence.id).all()
        return JSONResponse({
            "prospect": _prospect_payload(prospect),
            "evidence": [
                {
                    "id": item.id,
                    "source": item.source,
                    "url": item.url,
                    "title": item.title,
                    "snippet": item.snippet,
                    "confidence": item.confidence,
                    "match_breakdown": _decode_json(item.match_breakdown, {}),
                    "created_at": item.created_at.isoformat() if item.created_at else None,
                }
                for item in evidence
            ],
        })
    finally:
        db.close()


@app.put("/api/prospects/{prospect_id}/outreach")
async def update_outreach(prospect_id: int, payload: dict = Body(...), _: None = Depends(require_admin)):
    allowed_statuses = {"new", "qualified", "first_contact", "audit_sent", "call_scheduled", "proposal_sent", "won", "lost"}
    outreach_status = payload.get("outreach_status")
    notes = payload.get("notes")
    if outreach_status not in allowed_statuses:
        raise HTTPException(status_code=422, detail="invalid outreach_status")
    db = SessionLocal()
    try:
        p = db.query(Prospect).filter(Prospect.id == prospect_id).first()
        if not p:
            return JSONResponse({"error": "not found"}, status_code=404)
        p.outreach_status = outreach_status
        if notes is not None:
            p.notes = str(notes)[:1000]
        if outreach_status in {"first_contact", "audit_sent", "call_scheduled", "proposal_sent"}:
            p.last_contacted_at = datetime.now(timezone.utc)
        db.commit()
        return JSONResponse({"status": "ok", "outreach_status": p.outreach_status, "notes": p.notes})
    finally:
        db.close()


@app.put("/api/prospects/{prospect_id}/contacted")
async def toggle_contacted(prospect_id: int, _: None = Depends(require_admin)):
    db = SessionLocal()
    try:
        p = db.query(Prospect).filter(Prospect.id == prospect_id).first()
        if not p:
            return JSONResponse({"error": "not found"}, status_code=404)
        p.contacted = not p.contacted
        db.commit()
        return JSONResponse({"status": "ok", "contacted": p.contacted})
    finally:
        db.close()


@app.delete("/api/prospects/{prospect_id}")
async def delete_prospect(prospect_id: int, _: None = Depends(require_admin)):
    db = SessionLocal()
    try:
        p = db.query(Prospect).filter(Prospect.id == prospect_id).first()
        if not p:
            return JSONResponse({"error": "not found"}, status_code=404)
        db.query(CrosscheckEvidence).filter(CrosscheckEvidence.prospect_id == prospect_id).delete()
        db.delete(p)
        db.commit()
        return JSONResponse({"status": "ok"})
    finally:
        db.close()


@app.get("/api/stats")
async def stats():
    db = SessionLocal()
    try:
        total = db.query(Prospect).count()
        contacted = db.query(Prospect).filter(Prospect.contacted == True).count()
        not_contacted = total - contacted
        searches = db.query(SearchHistory).count()
        pipeline = {
            status: count
            for status, count in db.query(Prospect.outreach_status, func.count(Prospect.id))
            .group_by(Prospect.outreach_status)
            .all()
        }
        presence = {
            status: count
            for status, count in db.query(Prospect.presence_status, func.count(Prospect.id))
            .group_by(Prospect.presence_status)
            .all()
        }
        return JSONResponse({
            "total": total,
            "contacted": contacted,
            "not_contacted": not_contacted,
            "searches": searches,
            "pipeline": pipeline,
            "presence": presence,
        })
    finally:
        db.close()


@app.get("/api/history")
async def history():
    db = SessionLocal()
    try:
        items = db.query(SearchHistory).order_by(desc(SearchHistory.created_at)).limit(20).all()
        return JSONResponse({
            "items": [
                {
                    "id": h.id,
                    "query": h.query,
                    "results_count": h.results_count,
                    "created_at": h.created_at.isoformat() if h.created_at else None,
                }
                for h in items
            ]
        })
    finally:
        db.close()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=config.HOST, port=config.PORT)

from datetime import datetime, timezone

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import desc
from sqlalchemy.exc import IntegrityError
from database import SessionLocal, Prospect, SearchHistory, init_db
from scraper import GoogleMapsScraper
import config

app = FastAPI(title="GMaps Client Finder")
templates = Jinja2Templates(directory="templates")

init_db()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def require_admin(x_admin_token: str | None = Header(default=None)):
    if not config.ADMIN_TOKEN or x_admin_token != config.ADMIN_TOKEN:
        raise HTTPException(status_code=401, detail="invalid admin token")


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
    count = 0
    for r in results:
        if not r.get("phone"):
            continue
        existing = db.query(Prospect).filter(Prospect.phone == r["phone"]).first()
        if existing:
            continue
        prospect = Prospect(
            name=r["name"],
            phone=r["phone"],
            address=r["address"],
            rating=r["rating"],
            reviews=r["reviews"],
            category=r["category"],
            search_query=query,
            wa_link=r["wa_link"],
            maps_url=r["maps_url"],
            score=score_prospect(r),
        )
        db.add(prospect)
        try:
            db.commit()
            count += 1
        except IntegrityError:
            db.rollback()
            continue
    return count


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(request, "index.html", {"admin_token": config.ADMIN_TOKEN})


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


@app.get("/api/prospects")
async def get_prospects(
    contacted: str = Query(default="all"),
    search: str = Query(default=""),
    sort: str = Query(default="newest"),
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
        if search:
            q = q.filter(
                Prospect.name.ilike(f"%{search}%")
                | Prospect.address.ilike(f"%{search}%")
                | Prospect.category.ilike(f"%{search}%")
            )
        if sort == "newest":
            q = q.order_by(desc(Prospect.created_at))
        elif sort == "rating":
            q = q.order_by(desc(Prospect.rating))
        elif sort == "reviews":
            q = q.order_by(desc(Prospect.reviews))
        elif sort == "score":
            q = q.order_by(desc(Prospect.score))
        total = q.count()
        items = q.offset((page - 1) * per_page).limit(per_page).all()
        return JSONResponse({
            "items": [
                {
                    "id": p.id,
                    "name": p.name,
                    "phone": p.phone,
                    "address": p.address,
                    "rating": p.rating,
                    "reviews": p.reviews,
                    "category": p.category,
                    "search_query": p.search_query,
                    "wa_link": p.wa_link,
                    "maps_url": p.maps_url,
                    "contacted": p.contacted,
                    "score": p.score,
                    "outreach_status": p.outreach_status,
                    "notes": p.notes,
                    "last_contacted_at": p.last_contacted_at.isoformat() if p.last_contacted_at else None,
                    "created_at": p.created_at.isoformat() if p.created_at else None,
                }
                for p in items
            ],
            "total": total,
            "page": page,
            "per_page": per_page,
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
        return JSONResponse({
            "total": total,
            "contacted": contacted,
            "not_contacted": not_contacted,
            "searches": searches,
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

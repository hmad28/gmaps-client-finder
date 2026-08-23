import asyncio
import ipaddress
import json
import re
import socket
import time
from collections import OrderedDict
from difflib import SequenceMatcher
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup
from ddgs import DDGS


SOCIAL_HOSTS = {
    "instagram.com": "instagram",
    "facebook.com": "facebook",
    "tiktok.com": "tiktok",
    "linkedin.com": "linkedin",
    "youtube.com": "youtube",
    "x.com": "x",
    "twitter.com": "x",
}
LINK_BIO_HOSTS = {
    "linktr.ee", "lynk.id", "beacons.ai", "msha.ke", "carrd.co", "s.id",
    "bio.site", "taplink.cc", "solo.to",
}
DIRECTORY_HOSTS = {
    "google.com", "google.co.id", "maps.google.com", "goo.gl",
    "tokopedia.com", "shopee.co.id", "bukalapak.com", "blibli.com",
    "gofood.co.id", "grab.com", "tripadvisor.com", "foursquare.com",
    "yellowpages.co.id", "indonetwork.co.id", "indotrading.com",
    "olx.co.id", "glints.com", "jobstreet.co.id", "waze.com",
}
MEDIA_HOSTS = {
    "kompas.com", "detik.com", "kumparan.com", "tribunnews.com",
    "liputan6.com", "tempo.co", "cnnindonesia.com", "okezone.com",
    "suara.com", "merdeka.com", "idntimes.com", "antaranews.com",
}
ARTICLE_PATH_MARKERS = {
    "blog", "artikel", "article", "news", "berita", "review", "ulasan",
    "directory", "direktori", "listing", "business", "place", "profile",
}
MEDIA_SCHEMA_TYPES = {
    "NewsMediaOrganization", "NewsArticle", "Article", "Blog", "BlogPosting",
    "Report", "ReviewNewsArticle", "OpinionNewsArticle",
}
BUSINESS_SCHEMA_TYPES = {
    "Organization", "LocalBusiness", "Store", "ProfessionalService",
    "MedicalBusiness", "Dentist", "Restaurant", "FoodEstablishment",
    "LodgingBusiness", "Hotel", "TravelAgency", "RealEstateAgent",
    "AutomotiveBusiness", "HomeAndConstructionBusiness", "HealthAndBeautyBusiness",
    "BeautySalon", "HairSalon", "NailSalon", "DaySpa", "MedicalClinic",
    "Physician", "Pharmacy", "LegalService", "Attorney", "AccountingService",
    "Electrician", "Plumber", "RoofingContractor", "GeneralContractor",
    "AutoRepair", "AutoDealer", "ChildCare", "School",
}
GENERIC_NAME_WORDS = {
    "pt", "cv", "ud", "tbk", "the", "dan", "and", "official", "indonesia",
}
LOCATION_NOISE = {
    "jalan", "jln", "street", "no", "nomor", "rt", "rw", "kelurahan",
    "kecamatan", "kabupaten", "provinsi", "indonesia",
}
USER_AGENT = "LeadMapsCrosscheck/1.0 (+local research tool)"


def _host(url):
    value = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    return value


def _host_matches(host, domains):
    return next((domain for domain in domains if host == domain or host.endswith(f".{domain}")), None)


def _normalize_text(value):
    return " ".join(re.findall(r"[a-z0-9]+", str(value or "").lower()))


def _name_tokens(value):
    return [token for token in _normalize_text(value).split() if len(token) > 1 and token not in GENERIC_NAME_WORDS]


def _digits(value):
    return re.sub(r"\D", "", str(value or ""))


def _canonical_url(url):
    try:
        parts = urlsplit(str(url or "").strip())
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            return None
        path = parts.path.rstrip("/") or "/"
        return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, "", ""))
    except ValueError:
        return None


def _origin_url(url):
    canonical = _canonical_url(url)
    if not canonical:
        return None
    parts = urlsplit(canonical)
    return urlunsplit((parts.scheme, parts.netloc, "/", "", ""))


def _path_has_article_risk(url):
    parts = urlsplit(url or "")
    segments = set(_normalize_text(parts.path).split())
    return bool(segments & ARTICLE_PATH_MARKERS)


def _location_terms(address):
    parts = [part.strip() for part in str(address or "").split(",") if part.strip()]
    tail = " ".join(parts[-3:]) if parts else str(address or "")
    return {
        token for token in _normalize_text(tail).split()
        if len(token) >= 4 and token not in LOCATION_NOISE and not token.isdigit()
    }


def _phone_matches(needle, haystack):
    wanted = _digits(needle)
    if len(wanted) < 8:
        return False
    compact = _digits(haystack)
    return wanted in compact or wanted[-9:] in compact


def classify_url(url):
    host = _host(url)
    social = _host_matches(host, SOCIAL_HOSTS)
    if social:
        return "social", SOCIAL_HOSTS[social]
    if _host_matches(host, LINK_BIO_HOSTS):
        return "link_bio", "link_bio"
    if _host_matches(host, DIRECTORY_HOSTS):
        return "directory", "directory"
    return "website", "website"


def score_candidate(prospect, candidate, page_text="", linked_from_social=False):
    name = prospect.get("name") or ""
    phone = prospect.get("phone") or ""
    address = prospect.get("address") or ""
    category = prospect.get("category") or ""
    title = candidate.get("title") or ""
    snippet = candidate.get("snippet") or ""
    url = candidate.get("url") or ""
    combined = _normalize_text(f"{title} {snippet} {page_text}")
    name_words = _name_tokens(name)
    candidate_words = set(_name_tokens(f"{title} {snippet}"))
    normalized_name = " ".join(name_words)
    normalized_title = " ".join(_name_tokens(title))
    ratio = SequenceMatcher(None, normalized_name, normalized_title).ratio() if normalized_name else 0
    overlap = len(set(name_words) & candidate_words) / max(1, len(set(name_words)))
    breakdown = {}

    if ratio >= 0.82 or overlap >= 0.8:
        breakdown["name_match"] = 25
    elif ratio >= 0.62 or overlap >= 0.5:
        breakdown["name_match"] = 15

    host_label = _host(url).split(".")[0].replace("-", " ")
    domain_ratio = SequenceMatcher(None, normalized_name.replace(" ", ""), _normalize_text(host_label).replace(" ", "")).ratio()
    if domain_ratio >= 0.62:
        breakdown["domain_match"] = 20

    if phone and _phone_matches(phone, f"{snippet} {page_text}"):
        breakdown["phone_match"] = 45

    location_hits = _location_terms(address) & set(combined.split())
    if location_hits:
        breakdown["location_match"] = 15

    if normalized_name and normalized_name in _normalize_text(page_text):
        breakdown["page_name_match"] = 10

    category_tokens = set(_name_tokens(category))
    if category_tokens and category_tokens & set(combined.split()):
        breakdown["category_match"] = 5

    kind, _ = classify_url(url)
    if kind == "directory":
        breakdown["directory_penalty"] = -50
    if linked_from_social:
        breakdown["social_link_signal"] = 10

    return max(0, min(100, sum(breakdown.values()))), breakdown


def _identity_similarity(prospect_name, value):
    wanted = " ".join(_name_tokens(prospect_name))
    candidate = " ".join(_name_tokens(value))
    if not wanted or not candidate:
        return 0.0
    wanted_tokens = set(wanted.split())
    candidate_tokens = set(candidate.split())
    overlap = len(wanted_tokens & candidate_tokens) / max(1, len(wanted_tokens))
    ratio = SequenceMatcher(None, wanted, candidate).ratio()
    return max(overlap, ratio)


def _address_tokens(value):
    return {
        token for token in _normalize_text(value).split()
        if len(token) >= 4 and token not in LOCATION_NOISE and not token.isdigit()
    }


def _same_social_profile(left, right):
    left_url = _canonical_url(left)
    right_url = _canonical_url(right)
    if not left_url or not right_url or _host(left_url) != _host(right_url):
        return False
    left_path = urlsplit(left_url).path.strip("/").lower()
    right_path = urlsplit(right_url).path.strip("/").lower()
    return bool(left_path and right_path and left_path == right_path)


def _jsonld_nodes(value):
    if isinstance(value, list):
        for item in value:
            yield from _jsonld_nodes(item)
    elif isinstance(value, dict):
        graph = value.get("@graph")
        if graph:
            yield from _jsonld_nodes(graph)
        yield value


def _schema_text(value):
    if isinstance(value, dict):
        return " ".join(str(item) for item in value.values() if not isinstance(item, (dict, list)))
    if isinstance(value, list):
        return " ".join(_schema_text(item) for item in value)
    return str(value or "")


def extract_site_identity(soup):
    def meta_value(*selectors):
        for selector in selectors:
            node = soup.select_one(selector)
            value = (node.get("content") if node else "") or ""
            if value.strip():
                return value.strip()
        return ""

    title = soup.title.get_text(" ", strip=True)[:300] if soup.title else ""
    og_site = meta_value('meta[property="og:site_name"]', 'meta[name="og:site_name"]')
    app_name = meta_value('meta[name="application-name"]', 'meta[name="apple-mobile-web-app-title"]')
    h1_names = [node.get_text(" ", strip=True)[:300] for node in soup.select("h1")[:3] if node.get_text(" ", strip=True)]
    logo_names = []
    for node in soup.select('header img[alt], img[class*="logo" i][alt], a[class*="logo" i] img[alt]')[:5]:
        alt = (node.get("alt") or "").strip()
        if alt:
            logo_names.append(alt[:300])

    schema_types, schema_names, schema_phones, schema_addresses, same_as = [], [], [], [], []
    for script in soup.select('script[type="application/ld+json"]')[:20]:
        try:
            payload = json.loads(script.string or script.get_text() or "null")
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        for node in _jsonld_nodes(payload):
            node_types = node.get("@type") or []
            if isinstance(node_types, str):
                node_types = [node_types]
            schema_types.extend(str(value).rstrip("/").rsplit("/", 1)[-1] for value in node_types)
            if node.get("name"):
                schema_names.append(_schema_text(node["name"])[:300])
            if node.get("telephone"):
                schema_phones.append(_schema_text(node["telephone"])[:100])
            if node.get("address"):
                schema_addresses.append(_schema_text(node["address"])[:1000])
            node_same_as = node.get("sameAs") or []
            if isinstance(node_same_as, str):
                node_same_as = [node_same_as]
            same_as.extend(url for url in node_same_as if _canonical_url(url))

    brand_names = [title, og_site, app_name, *h1_names, *logo_names, *schema_names]
    return {
        "brand_names": list(dict.fromkeys(value for value in brand_names if value))[:20],
        "schema_types": list(dict.fromkeys(schema_types))[:30],
        "schema_names": list(dict.fromkeys(schema_names))[:30],
        "schema_phones": list(dict.fromkeys(schema_phones))[:20],
        "schema_addresses": list(dict.fromkeys(schema_addresses))[:20],
        "same_as": list(dict.fromkeys(same_as))[:30],
    }


def verify_domain_ownership(prospect, candidate, root_page, support_pages=None, social_links=None, linked_from_social=False):
    """Decide whether the host itself represents the prospect, not merely mentions it."""
    support_pages = support_pages or []
    social_links = social_links or {}
    identity = root_page.get("identity") or {}
    all_pages = [root_page, *support_pages]
    all_text = " ".join(page.get("text", "") for page in all_pages)
    root_url = root_page.get("final_url") or _origin_url(candidate.get("url"))
    host = _host(root_url)
    schema_types = set(identity.get("schema_types") or [])
    brand_names = list(dict.fromkeys(identity.get("brand_names") or []))
    brand_similarity = max((_identity_similarity(prospect.get("name"), value) for value in brand_names), default=0)
    domain_label = host.split(".")[0].replace("-", " ") if host else ""
    domain_similarity = _identity_similarity(prospect.get("name"), domain_label)
    path_risk = _path_has_article_risk(candidate.get("url"))
    hard_reject = False
    reject_reason = None
    site_type = "UNKNOWN"

    if _host_matches(host, DIRECTORY_HOSTS):
        hard_reject, reject_reason, site_type = True, "known_directory", "DIRECTORY"
    elif _host_matches(host, MEDIA_HOSTS) or (schema_types & MEDIA_SCHEMA_TYPES and not schema_types & BUSINESS_SCHEMA_TYPES):
        hard_reject, reject_reason, site_type = True, "news_or_media_site", "NEWS_MEDIA"
    elif "ItemList" in schema_types and brand_similarity < 0.55:
        hard_reject, reject_reason, site_type = True, "directory_schema", "DIRECTORY"
    elif path_risk and brand_names and brand_similarity < 0.45:
        hard_reject, reject_reason, site_type = True, "article_on_different_brand", "BLOG"
    elif brand_names and brand_similarity < 0.28 and domain_similarity < 0.28:
        hard_reject, reject_reason, site_type = True, "root_brand_mismatch", "THIRD_PARTY"

    ownership = 0
    signals = {}
    strong_signals = []
    if brand_similarity >= 0.8:
        signals["root_brand_match"] = 25
        ownership += 25
    elif brand_similarity >= 0.55:
        signals["root_brand_match"] = 15
        ownership += 15
    if domain_similarity >= 0.72:
        signals["domain_match"] = 15
        ownership += 15

    phone = prospect.get("phone")
    if phone and _phone_matches(phone, all_text):
        signals["phone_on_owned_pages"] = 35
        ownership += 35
        strong_signals.append("phone_on_home_or_contact")

    schema_names = identity.get("schema_names") or []
    schema_name_match = max((_identity_similarity(prospect.get("name"), value) for value in schema_names), default=0)
    schema_phones = identity.get("schema_phones") or []
    schema_phone_match = bool(phone and any(_phone_matches(phone, value) for value in schema_phones))
    if schema_name_match >= 0.75 and schema_types & BUSINESS_SCHEMA_TYPES:
        signals["business_schema_name"] = 15
        ownership += 15
    if schema_phone_match:
        signals["business_schema_phone"] = 30
        ownership += 30
        strong_signals.append("jsonld_phone")
    if schema_name_match >= 0.75 and schema_phone_match:
        strong_signals.append("jsonld_business_identity")

    wanted_address = _address_tokens(prospect.get("address"))
    address_hits = wanted_address & _address_tokens(" ".join([all_text, *(identity.get("schema_addresses") or [])]))
    if len(address_hits) >= 2:
        signals["strong_address_match"] = 20
        ownership += 20
        strong_signals.append("address_on_home_or_contact")

    root_socials = [url for url in identity.get("same_as", []) + root_page.get("links", []) if classify_url(url)[0] == "social"]
    reciprocal_social = any(
        _same_social_profile(root_social, discovered)
        for root_social in root_socials
        for discovered in social_links.values()
    )
    if reciprocal_social:
        signals["domain_links_matching_social"] = 15
        ownership += 15
    if linked_from_social:
        signals["social_links_domain"] = 40
        ownership += 40
        strong_signals.append("social_links_domain")
        if reciprocal_social:
            signals["reciprocal_social_domain"] = 50
            ownership += 50
            strong_signals.append("reciprocal_social_domain")

    if hard_reject:
        ownership = 0
    elif ownership >= 70 and strong_signals:
        site_type = "OFFICIAL_BUSINESS"

    return {
        "root_url": root_url,
        "ownership_score": max(0, min(100, ownership)),
        "ownership_verified": not hard_reject and ownership >= 70 and bool(strong_signals),
        "strong_signals": list(dict.fromkeys(strong_signals)),
        "signals": signals,
        "hard_reject": hard_reject,
        "reject_reason": reject_reason,
        "site_type": site_type,
        "root_brand": brand_names[:5],
        "root_brand_similarity": round(brand_similarity, 3),
        "path_article_risk": path_risk,
    }


class SerperSearchClient:
    def __init__(self, api_key, endpoint, timeout=12, delay=0.35, client=None):
        self.api_key = api_key
        self.endpoint = endpoint
        self.delay = max(0, delay)
        self.client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            headers={"X-API-KEY": api_key, "Content-Type": "application/json", "User-Agent": USER_AGENT},
        )
        self._owns_client = client is None

    async def close(self):
        if self._owns_client:
            await self.client.aclose()

    async def search(self, query, limit=10):
        if not self.api_key:
            raise RuntimeError("SERPER_API_KEY belum diset")
        last_error = None
        for attempt in range(3):
            try:
                response = await self.client.post(
                    self.endpoint,
                    json={"q": query, "gl": "id", "hl": "id", "num": min(10, max(1, limit))},
                )
                if response.status_code == 429 or response.status_code >= 500:
                    raise RuntimeError(f"Serper sementara tidak tersedia ({response.status_code})")
                response.raise_for_status()
                payload = response.json()
                await asyncio.sleep(self.delay)
                return [
                    {
                        "url": item.get("link"),
                        "title": item.get("title") or "",
                        "snippet": item.get("snippet") or "",
                    }
                    for item in payload.get("organic", [])[:limit]
                    if item.get("link")
                ]
            except (httpx.HTTPError, ValueError, RuntimeError) as exc:
                last_error = exc
                if attempt < 2:
                    await asyncio.sleep(0.6 * (attempt + 1))
        raise RuntimeError(f"Pencarian Serper gagal: {last_error}")


class DDGSSearchClient:
    """Run metasearch in-process without an API key or a separate service."""

    def __init__(
        self,
        timeout=12,
        delay=0.75,
        region="id-id",
        backend="auto",
        proxy="",
        cache_ttl=86400,
        search_factory=None,
    ):
        self.timeout = max(1, int(timeout))
        self.delay = max(0, float(delay))
        self.region = region or "id-id"
        self.backend = backend or "auto"
        self.proxy = proxy or None
        self.cache_ttl = max(0, int(cache_ttl))
        self.search_factory = search_factory or DDGS
        self._cache = OrderedDict()
        self._throttle_lock = asyncio.Lock()
        self._next_request_at = 0.0

    async def close(self):
        return None

    def _cached(self, key):
        cached = self._cache.get(key)
        if not cached:
            return None
        created_at, results = cached
        if self.cache_ttl and time.monotonic() - created_at <= self.cache_ttl:
            self._cache.move_to_end(key)
            return [dict(item) for item in results]
        self._cache.pop(key, None)
        return None

    async def _wait_for_slot(self):
        async with self._throttle_lock:
            wait = self._next_request_at - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._next_request_at = time.monotonic() + self.delay

    async def search(self, query, limit=10):
        limit = min(20, max(1, int(limit)))
        cache_key = (query, limit, self.region, self.backend)
        cached = self._cached(cache_key)
        if cached is not None:
            return cached

        last_error = None
        for attempt in range(3):
            try:
                await self._wait_for_slot()
                raw_results = await asyncio.to_thread(
                    self._search_sync,
                    query,
                    limit,
                )
                results = [
                    {
                        "url": item.get("href") or item.get("url"),
                        "title": item.get("title") or "",
                        "snippet": item.get("body") or item.get("content") or item.get("snippet") or "",
                    }
                    for item in (raw_results or [])[:limit]
                    if item.get("href") or item.get("url")
                ]
                self._cache[cache_key] = (time.monotonic(), results)
                self._cache.move_to_end(cache_key)
                while len(self._cache) > 500:
                    self._cache.popitem(last=False)
                return [dict(item) for item in results]
            except Exception as exc:
                last_error = exc
                if attempt < 2:
                    await asyncio.sleep(0.75 * (2 ** attempt))
        raise RuntimeError(f"Pencarian DDGS gagal atau terkena rate-limit: {last_error}")

    def _search_sync(self, query, limit):
        with self.search_factory(proxy=self.proxy, timeout=self.timeout) as search:
            return search.text(
                query,
                region=self.region,
                safesearch="off",
                max_results=limit,
                backend=self.backend,
            )


class DigitalPresenceCrosschecker:
    def __init__(
        self,
        api_key="",
        endpoint="https://google.serper.dev/search",
        timeout=12,
        delay=0.75,
        max_candidates=3,
        search_client=None,
        provider="ddgs",
        region="id-id",
        backend="auto",
        proxy="",
        cache_ttl=86400,
    ):
        self.timeout = timeout
        self.max_candidates = max(1, min(5, int(max_candidates)))
        provider = str(provider or "ddgs").strip().lower()
        if search_client:
            self.search = search_client
        elif provider == "serper":
            self.search = SerperSearchClient(api_key, endpoint, timeout, delay)
        elif provider == "ddgs":
            self.search = DDGSSearchClient(timeout, delay, region, backend, proxy, cache_ttl)
        else:
            raise ValueError("SEARCH_PROVIDER harus 'ddgs' atau 'serper'")
        self.provider = provider
        self._owns_search = search_client is None
        self.http = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"},
            follow_redirects=False,
        )
        self.robots_cache = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        await self.close()

    async def close(self):
        await self.http.aclose()
        if self._owns_search:
            await self.search.close()

    async def _safe_public_url(self, url):
        canonical = _canonical_url(url)
        if not canonical:
            return False
        hostname = urlsplit(canonical).hostname
        if not hostname or hostname.lower() == "localhost":
            return False
        try:
            addresses = await asyncio.to_thread(socket.getaddrinfo, hostname, None)
        except socket.gaierror:
            return False
        for address in addresses:
            ip = ipaddress.ip_address(address[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
        return True

    async def _download(self, url, max_bytes=524288, require_html=True):
        current = _canonical_url(url)
        for _ in range(4):
            if not current or not await self._safe_public_url(current):
                return None, current
            try:
                async with self.http.stream("GET", current) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        current = _canonical_url(urljoin(current, response.headers.get("location", "")))
                        continue
                    if response.status_code >= 400 or (
                        require_html and "html" not in response.headers.get("content-type", "").lower()
                    ):
                        return None, current
                    chunks = []
                    size = 0
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > max_bytes:
                            break
                        chunks.append(chunk)
                    return b"".join(chunks).decode(response.encoding or "utf-8", errors="replace"), current
            except httpx.HTTPError:
                return None, current
        return None, current

    async def _robots_allowed(self, url):
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin in self.robots_cache:
            parser = self.robots_cache[origin]
            return parser.can_fetch(USER_AGENT, url) if parser else True
        robots_text, _ = await self._download(f"{origin}/robots.txt", max_bytes=131072, require_html=False)
        if not robots_text:
            self.robots_cache[origin] = None
            return True
        parser = RobotFileParser()
        parser.set_url(f"{origin}/robots.txt")
        parser.parse(robots_text.splitlines())
        self.robots_cache[origin] = parser
        return parser.can_fetch(USER_AGENT, url)

    async def _crawl(self, url):
        if not await self._robots_allowed(url):
            return {"text": "", "links": [], "blocked": True}
        html, final_url = await self._download(url)
        if not html:
            return {"text": "", "links": [], "blocked": False, "final_url": final_url}
        soup = BeautifulSoup(html, "html.parser")
        identity = extract_site_identity(soup)
        for node in soup(["script", "style", "noscript", "svg"]):
            node.decompose()
        text = " ".join(soup.get_text(" ", strip=True).split())[:100000]
        links = []
        for anchor in soup.select("a[href]"):
            link = _canonical_url(urljoin(final_url or url, anchor.get("href")))
            if link and link not in links:
                links.append(link)
        title = soup.title.get_text(" ", strip=True)[:300] if soup.title else ""
        return {
            "text": text,
            "links": links[:100],
            "title": title,
            "identity": identity,
            "blocked": False,
            "final_url": final_url,
        }

    def _support_urls(self, root_url, links):
        host = _host(root_url)
        selected = []
        groups = (
            {"contact", "contact-us", "kontak", "hubungi"},
            {"about", "about-us", "tentang", "profil", "company-profile"},
        )
        for markers in groups:
            for link in links:
                if _host(link) != host:
                    continue
                path_tokens = set(_normalize_text(urlsplit(link).path).split())
                if path_tokens & markers:
                    selected.append(link)
                    break
        return list(dict.fromkeys(selected))[:2]

    async def _analyze_domain(self, prospect, candidate, social_links, linked_from_social=False):
        root_url = _origin_url(candidate.get("url"))
        if not root_url:
            return {
                "root_url": candidate.get("url"), "ownership_score": 0,
                "ownership_verified": False, "strong_signals": [], "signals": {},
                "hard_reject": True, "reject_reason": "invalid_root_url",
                "site_type": "UNKNOWN", "root_brand": [], "path_article_risk": False,
            }
        root_page = await self._crawl(root_url)
        if not root_page.get("text") and not root_page.get("identity"):
            return {
                "root_url": root_url, "ownership_score": 0,
                "ownership_verified": False, "strong_signals": [], "signals": {},
                "hard_reject": False, "reject_reason": "root_unavailable",
                "site_type": "UNKNOWN", "root_brand": [],
                "path_article_risk": _path_has_article_risk(candidate.get("url")),
            }
        support_pages = []
        for support_url in self._support_urls(root_url, root_page.get("links", [])):
            support_pages.append(await self._crawl(support_url))
        return verify_domain_ownership(
            prospect,
            candidate,
            root_page,
            support_pages,
            social_links,
            linked_from_social=linked_from_social,
        )

    def _queries(self, prospect):
        name = str(prospect.get("name") or "").strip()
        phone = str(prospect.get("phone") or "").strip()
        location = " ".join(sorted(_location_terms(prospect.get("address")))[:3])
        web_queries = [f'"{name}" {location}'.strip()]
        if phone:
            web_queries.append(f'"{name}" "{phone}"')
        web_queries.append(f'"{name}" website {location}'.strip())
        social_query = f'"{name}" (site:instagram.com OR site:facebook.com OR site:tiktok.com OR site:youtube.com)'
        link_query = f'"{name}" (site:linktr.ee OR site:lynk.id OR site:beacons.ai OR site:carrd.co OR site:s.id)'
        return web_queries, social_query, link_query

    async def check(self, prospect, progress_callback=None):
        web_queries, social_query, link_query = self._queries(prospect)
        raw_results = []
        successful_queries = 0
        errors = []
        max_queries = len(web_queries) + 2
        executed_queries = 0
        # Search results are discovery only. They never trigger WEBSITE_FOUND
        # before the candidate host passes root-domain ownership verification.
        for query in web_queries:
            index = executed_queries
            if progress_callback:
                progress_callback(index, max_queries, query)
            executed_queries += 1
            try:
                results = await self.search.search(query)
                successful_queries += 1
                for item in results:
                    item["origin"] = "search"
                    item["query"] = query
                    raw_results.append(item)
            except Exception as exc:
                errors.append(str(exc))

        for query, origin in ((social_query, "social"), (link_query, "link_bio")):
            index = executed_queries
            if progress_callback:
                progress_callback(index, max_queries, query)
            executed_queries += 1
            try:
                results = await self.search.search(query)
                successful_queries += 1
                for item in results:
                    item["origin"] = origin
                    item["query"] = query
                    raw_results.append(item)
            except Exception as exc:
                errors.append(str(exc))

        deduped = {}
        for item in raw_results:
            url = _canonical_url(item.get("url"))
            if url and url not in deduped:
                item["url"] = url
                deduped[url] = item

        social_links = {}
        link_bio_items = []
        website_items = []
        evidences = []
        for item in deduped.values():
            kind, label = classify_url(item["url"])
            base_score, breakdown = score_candidate(prospect, item)
            if kind == "social":
                if base_score >= 15 and label not in social_links:
                    social_links[label] = item["url"]
                evidences.append({**item, "source": label, "confidence": base_score, "breakdown": breakdown})
            elif kind == "link_bio":
                item["relevance_score"] = base_score
                item["relevance_breakdown"] = breakdown
                link_bio_items.append(item)
                if base_score >= 15 and "link_bio" not in social_links:
                    social_links["link_bio"] = item["url"]
                evidences.append({**item, "source": "link_bio", "confidence": base_score, "breakdown": breakdown})
            elif kind == "directory":
                evidences.append({
                    **item,
                    "source": "third_party_mention",
                    "confidence": 0,
                    "breakdown": {
                        "relevance_score": base_score,
                        "ownership_score": 0,
                        "site_type": "DIRECTORY",
                        "hard_reject": True,
                        "reject_reason": "known_directory",
                    },
                })
            else:
                item["relevance_score"] = base_score
                item["relevance_breakdown"] = breakdown
                website_items.append(item)

        domain_candidates = {}
        for item in website_items:
            host = _host(item["url"])
            previous = domain_candidates.get(host)
            if not previous or item["relevance_score"] > previous["relevance_score"]:
                domain_candidates[host] = item

        analyzed_websites = []
        ordered_candidates = sorted(
            domain_candidates.values(), key=lambda value: value.get("relevance_score", 0), reverse=True
        )[: self.max_candidates]
        for item in ordered_candidates:
            ownership = await self._analyze_domain(prospect, item, social_links)
            analyzed = {**item, **ownership, "origin": "search"}
            analyzed_websites.append(analyzed)
            breakdown = {
                "relevance_score": item.get("relevance_score", 0),
                "ownership_score": ownership["ownership_score"],
                "ownership_verified": ownership["ownership_verified"],
                "strong_signals": ownership["strong_signals"],
                "site_type": ownership["site_type"],
                "hard_reject": ownership["hard_reject"],
                "reject_reason": ownership.get("reject_reason"),
                "root_url": ownership["root_url"],
                "root_brand": ownership.get("root_brand", []),
                "path_article_risk": ownership.get("path_article_risk", False),
                **ownership.get("signals", {}),
            }
            source = "official_website" if ownership["ownership_verified"] else (
                "third_party_mention" if ownership["hard_reject"] else "ownership_candidate"
            )
            evidence_url = ownership["root_url"] if ownership["ownership_verified"] else item["url"]
            evidences.append({
                **item,
                "url": evidence_url,
                "source": source,
                "confidence": ownership["ownership_score"],
                "breakdown": breakdown,
            })

        for item in link_bio_items[:2]:
            if item.get("relevance_score", 0) < 25:
                continue
            page = await self._crawl(item["url"])
            analyzed_links = 0
            for link in page.get("links", []):
                kind, _ = classify_url(link)
                if kind != "website" or _host(link) == _host(item["url"]):
                    continue
                if analyzed_links >= 3:
                    break
                analyzed_links += 1
                linked_item = {"url": link, "title": item.get("title", ""), "snippet": item.get("snippet", ""), "origin": "social"}
                ownership = await self._analyze_domain(prospect, linked_item, social_links, linked_from_social=True)
                analyzed = {**linked_item, **ownership}
                analyzed_websites.append(analyzed)
                breakdown = {
                    "relevance_score": item.get("relevance_score", 0),
                    "ownership_score": ownership["ownership_score"],
                    "ownership_verified": ownership["ownership_verified"],
                    "strong_signals": ownership["strong_signals"],
                    "site_type": ownership["site_type"],
                    "hard_reject": ownership["hard_reject"],
                    "reject_reason": ownership.get("reject_reason"),
                    "root_url": ownership["root_url"],
                    "root_brand": ownership.get("root_brand", []),
                    **ownership.get("signals", {}),
                }
                source = "official_website" if ownership["ownership_verified"] else (
                    "third_party_mention" if ownership["hard_reject"] else "ownership_candidate"
                )
                evidences.append({
                    **linked_item,
                    "url": ownership["root_url"] if ownership["ownership_verified"] else link,
                    "source": source,
                    "confidence": ownership["ownership_score"],
                    "breakdown": breakdown,
                })

        verified = [item for item in analyzed_websites if item.get("ownership_verified")]
        best = max(verified, key=lambda item: item["ownership_score"], default=None)
        uncertain_candidate = max(
            (item for item in analyzed_websites if not item.get("hard_reject")),
            key=lambda item: item.get("ownership_score", 0),
            default=None,
        )
        third_party_found = any(item.get("source") == "third_party_mention" for item in evidences)
        social_confidence = max((item["confidence"] for item in evidences if item["source"] in {*SOCIAL_HOSTS.values(), "link_bio"}), default=0)
        if best:
            presence_status = "WEBSITE_FOUND_SOCIAL" if best.get("origin") == "social" else "WEBSITE_FOUND_SEARCH"
            official_website = best["root_url"]
            website_source = "social" if presence_status == "WEBSITE_FOUND_SOCIAL" else "search"
            confidence = best["ownership_score"]
        elif social_links and social_confidence >= 25:
            presence_status = "SOCIAL_ONLY"
            official_website = None
            website_source = "social"
            confidence = social_confidence
        elif uncertain_candidate and uncertain_candidate.get("ownership_score", 0) >= 45:
            presence_status = "UNCERTAIN"
            official_website = None
            website_source = None
            confidence = uncertain_candidate["ownership_score"]
        elif social_links:
            presence_status = "UNCERTAIN"
            official_website = None
            website_source = "social"
            confidence = social_confidence
        elif third_party_found:
            presence_status = "THIRD_PARTY_MENTION"
            official_website = None
            website_source = None
            confidence = 0
        elif executed_queries == max_queries and successful_queries == executed_queries:
            presence_status = "NO_WEBSITE_CONFIRMED"
            official_website = None
            website_source = None
            confidence = 80
        else:
            presence_status = "UNCERTAIN"
            official_website = None
            website_source = None
            confidence = uncertain_candidate.get("ownership_score", 0) if uncertain_candidate else 0

        compact_evidence = []
        seen_evidence = set()
        for item in sorted(evidences, key=lambda value: value.get("confidence", 0), reverse=True):
            key = (item.get("source"), item.get("url"))
            if key in seen_evidence:
                continue
            seen_evidence.add(key)
            compact_evidence.append({
                "source": item.get("source") or "search",
                "url": item.get("url"),
                "title": str(item.get("title") or "")[:500],
                "snippet": str(item.get("snippet") or "")[:1000],
                "confidence": int(item.get("confidence") or 0),
                "breakdown": item.get("breakdown") or {},
            })

        return {
            "presence_status": presence_status,
            "official_website": official_website,
            "website_source": website_source,
            "website_confidence": int(confidence),
            "social_links": social_links,
            "evidence": compact_evidence[:20],
            "successful_queries": successful_queries,
            "total_queries": executed_queries,
            "provider": self.provider,
            "errors": errors[:3],
        }

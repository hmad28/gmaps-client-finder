import asyncio
import inspect
import logging
import random
import re
from urllib.parse import parse_qs, quote, urlparse

from playwright.async_api import async_playwright

import config

logger = logging.getLogger(__name__)


THIRD_PARTY_DOMAINS = {
    "facebook.com", "instagram.com", "linktr.ee", "tiktok.com", "wa.me",
    "whatsapp.com", "gofood.co.id", "grab.com", "shopee.co.id", "zomato.com",
    "tripadvisor.com", "tokopedia.com",
}


class GoogleMapsScraper:
    """Google Maps browser scraper with bounded work and observable progress."""

    def __init__(self, progress_callback=None, result_callback=None):
        self.results = []
        self.seen_places = set()
        self.processed_cards = set()
        self.progress_callback = progress_callback
        self.result_callback = result_callback

    async def _emit(self, stage, progress, message, **extra):
        if not self.progress_callback:
            return
        payload = {
            "stage": stage,
            "progress": max(0, min(100, int(progress))),
            "message": message,
            "found": len(self.results),
            **extra,
        }
        result = self.progress_callback(payload)
        if inspect.isawaitable(result):
            await result

    async def _record_result(self, result):
        self.results.append(result)
        if not self.result_callback:
            return
        callback_result = self.result_callback(result)
        if inspect.isawaitable(callback_result):
            await callback_result

    def clean_phone(self, raw):
        if not raw:
            return None
        cleaned = re.sub(r"[^\d+]", "", raw)
        if not cleaned or len(cleaned) < 8:
            return None
        if cleaned.startswith("0"):
            cleaned = "62" + cleaned[1:]
        elif cleaned.startswith("+"):
            cleaned = cleaned[1:]
        elif not cleaned.startswith("62"):
            cleaned = "62" + cleaned
        return cleaned

    def make_wa_link(self, phone):
        cleaned = self.clean_phone(phone)
        return f"https://wa.me/{cleaned}" if cleaned else None

    def is_dedicated_website(self, url):
        if not url:
            return False
        try:
            parsed = urlparse(url)
            host = parsed.netloc.lower().split(":", 1)[0]
            host = host.removeprefix("www.")
        except ValueError:
            return False
        if host.endswith("google.com") or host.endswith("google.co.id"):
            redirect_target = (parse_qs(parsed.query).get("q") or parse_qs(parsed.query).get("url") or [None])[0]
            return self.is_dedicated_website(redirect_target) if redirect_target else False
        if not host:
            return False
        return not any(host == domain or host.endswith(f".{domain}") for domain in THIRD_PARTY_DOMAINS)

    def place_key(self, name, phone=None, address=None):
        if phone:
            return f"phone:{self.clean_phone(phone)}"
        normalized_name = re.sub(r"\s+", " ", (name or "").strip().lower())
        normalized_address = re.sub(r"\s+", " ", (address or "").strip().lower())
        return f"place:{normalized_name}|{normalized_address}"

    def parse_listing_card(self, text, maps_url):
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if not lines or any(line.lower() in {"situs web", "website"} for line in lines):
            return None
        phone = None
        for line in lines:
            match = re.search(r"(?<![\d.])(?:\+62|62|0)[\d\s().-]{7,}\d", line)
            if match:
                phone = match.group(0)
                break
        cleaned_phone = self.clean_phone(phone)
        if not cleaned_phone:
            return None
        rating = None
        reviews = None
        for line in lines:
            rating_match = re.fullmatch(r"(\d(?:[,.]\d)?)", line)
            if rating_match and rating is None:
                rating = float(rating_match.group(1).replace(",", "."))
            review_match = re.search(r"\(([\d.,]+)\)", line)
            if review_match:
                reviews = int(re.sub(r"\D", "", review_match.group(1)) or 0)
        name = lines[0]
        address = None
        category = None
        for line in lines[1:]:
            lower = line.lower()
            if lower in {"rute", "directions"} or lower.startswith(("buka", "tutup", "open", "closed")) or phone and phone in line:
                continue
            if re.fullmatch(r"\d(?:[,.]\d)?", line) or re.fullmatch(r"\([\d.,]+\)", line):
                continue
            if " - " in line:
                category, address = [part.strip() for part in line.split(" - ", 1)]
            elif address is None:
                address = line
            break
        return {
            "name": name,
            "phone": cleaned_phone,
            "address": address,
            "rating": rating,
            "reviews": reviews,
            "category": category,
            "wa_link": self.make_wa_link(cleaned_phone),
            "maps_url": maps_url,
        }

    def proxy_config(self):
        if not config.PROXY_SERVER:
            return None
        proxy = {"server": config.PROXY_SERVER}
        if config.PROXY_USERNAME:
            proxy["username"] = config.PROXY_USERNAME
        if config.PROXY_PASSWORD:
            proxy["password"] = config.PROXY_PASSWORD
        return proxy

    def search_url(self, query):
        return f"https://www.google.com/maps/search/{quote(query.strip())}"

    async def search(self, query, max_results=50, progress_callback=None, result_callback=None):
        if progress_callback is not None:
            self.progress_callback = progress_callback
        if result_callback is not None:
            self.result_callback = result_callback
        self.results = []
        self.seen_places = set()
        self.processed_cards = set()
        await self._emit("browser", 2, "Menyiapkan Chromium.")
        try:
            async with asyncio.timeout(config.SCRAPE_TIMEOUT):
                async with async_playwright() as playwright:
                    browser = await playwright.chromium.launch(headless=config.HEADLESS, proxy=self.proxy_config())
                    try:
                        context = await browser.new_context(
                            viewport={"width": 1280, "height": 900},
                            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                            locale="id-ID",
                        )

                        async def filter_resources(route):
                            if route.request.resource_type in {"image", "media", "font"}:
                                await route.abort()
                            else:
                                await route.continue_()

                        await context.route("**/*", filter_resources)
                        page = await context.new_page()
                        await self._do_search(page, query, max_results)
                    finally:
                        await browser.close()
        except TimeoutError as exc:
            raise RuntimeError(f"scan melewati batas {config.SCRAPE_TIMEOUT} detik") from exc
        except Exception as exc:
            logger.exception("Google Maps scrape failed")
            if isinstance(exc, RuntimeError):
                raise
            raise RuntimeError(f"browser gagal: {exc}") from exc
        await self._emit("maps", 88, f"Ekstraksi selesai: {len(self.results)} prospek ditemukan.")
        return self.results

    async def _goto_with_retry(self, page, url, attempts=2):
        last_error = None
        for attempt in range(1, attempts + 1):
            try:
                await page.goto(url, timeout=config.PAGE_TIMEOUT, wait_until="domcontentloaded")
                return
            except Exception as exc:
                last_error = exc
                if attempt < attempts:
                    await self._emit("browser", 5, f"Navigasi gagal, mencoba ulang ({attempt + 1}/{attempts}).")
                    await page.wait_for_timeout(700 * attempt)
        raise RuntimeError(f"Google Maps tidak dapat dibuka: {last_error}")

    async def _do_search(self, page, query, max_results):
        await self._goto_with_retry(page, self.search_url(query))
        await self._accept_consent_if_present(page)
        await self._emit("browser", 10, "Google Maps terbuka; menunggu hasil pencarian.")
        await page.wait_for_timeout(1200)
        await self._raise_if_blocked(page)

        results_panel = page.locator('div[role="feed"], div.m6QErb[aria-label]').first
        try:
            await results_panel.wait_for(timeout=10000)
        except Exception:
            if "/maps/place/" in getattr(page, "url", ""):
                await self._extract_details(page)
                return
            await self._emit("maps", 85, "Google Maps tidak menampilkan daftar hasil.")
            return

        stagnant_rounds = 0
        last_height = -1
        last_card_count = -1
        for scroll_index in range(config.MAX_SCROLL):
            listings = page.locator("div.Nv2PK")
            card_count = await listings.count()
            if card_count == 0:
                listings = page.locator("a.hfpxzc")
                card_count = await listings.count()

            new_cards = 0
            for index in range(card_count):
                if len(self.results) >= max_results:
                    return
                item = listings.nth(index)
                card_key = await self._card_identifier(item, index)
                if card_key in self.processed_cards:
                    continue
                self.processed_cards.add(card_key)
                new_cards += 1
                try:
                    await item.scroll_into_view_if_needed(timeout=1800)
                    handled = await self._extract_listing_card(item)
                    if not handled:
                        await item.click(timeout=config.DETAIL_TIMEOUT)
                        await self._wait_for_detail(page)
                        await self._extract_details(page)
                except Exception as exc:
                    logger.debug("Skipping listing %s: %s", card_key, exc)

                completed = scroll_index / max(config.MAX_SCROLL, 1)
                result_ratio = len(self.results) / max(max_results, 1)
                progress = 15 + int(min(68, max(completed, result_ratio) * 68))
                await self._emit(
                    "maps", progress,
                    f"Memeriksa listing {len(self.processed_cards)}; {len(self.results)} prospek cocok.",
                    scanned=len(self.processed_cards), total_visible=card_count,
                )

            scroll_state = await self._scroll_state(results_panel)
            height = int(scroll_state.get("scrollHeight") or 0)
            at_bottom = bool(scroll_state.get("atBottom"))
            end_detected = bool(scroll_state.get("endDetected"))
            height_stable = height == last_height
            cards_stable = card_count == last_card_count
            if new_cards == 0 and height_stable and cards_stable:
                stagnant_rounds += 1
            else:
                stagnant_rounds = 0
            if end_detected or (at_bottom and stagnant_rounds >= 2) or stagnant_rounds >= 3:
                break
            last_height, last_card_count = height, card_count
            await results_panel.evaluate("el => { el.scrollTop = el.scrollHeight; }")
            await page.wait_for_timeout(700 + random.randint(0, 350))

    async def _scroll_state(self, panel):
        try:
            state = await panel.evaluate("""el => {
                const text = (el.textContent || '').toLowerCase();
                const endPhrases = ['reached the end', "you've reached the end", 'akhir daftar', 'tidak ada hasil lagi'];
                return {
                    scrollHeight: el.scrollHeight,
                    atBottom: el.scrollHeight - el.scrollTop - el.clientHeight < 60,
                    endDetected: endPhrases.some(phrase => text.includes(phrase)) || Boolean(el.querySelector('.HlvSq'))
                };
            }""")
            return state or {}
        except Exception:
            return {}

    async def _card_identifier(self, item, index):
        href = None
        try:
            href = await item.get_attribute("href", timeout=500)
        except Exception:
            pass
        if not href:
            try:
                href = await item.locator("a.hfpxzc").first.get_attribute("href", timeout=500)
            except Exception:
                pass
        if href:
            return f"url:{href.split('&', 1)[0]}"
        try:
            text = await item.inner_text(timeout=700)
            first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
            if first_line:
                return f"text:{first_line.lower()}"
        except Exception:
            pass
        return f"index:{index}"

    async def _extract_listing_card(self, item):
        try:
            text = await item.inner_text(timeout=900)
        except Exception:
            return False
        lower = text.lower()
        if "situs web" in lower or "\nwebsite\n" in lower:
            return True
        maps_url = None
        try:
            maps_url = await item.get_attribute("href", timeout=400)
        except Exception:
            pass
        if not maps_url:
            try:
                maps_url = await item.locator("a.hfpxzc").first.get_attribute("href", timeout=400)
            except Exception:
                pass
        parsed = self.parse_listing_card(text, maps_url)
        if not parsed:
            return False
        key = self.place_key(parsed["name"], parsed["phone"], parsed["address"])
        if key not in self.seen_places:
            self.seen_places.add(key)
            await self._record_result(parsed)
        return True

    async def _wait_for_detail(self, page):
        try:
            await page.locator("h1.DUwDvf, h1.fontHeadlineLarge").first.wait_for(timeout=config.DETAIL_TIMEOUT)
        except Exception:
            pass

    async def _accept_consent_if_present(self, page):
        selectors = [
            "button:has-text('Accept all')", "button:has-text('Reject all')",
            "button:has-text('Saya setuju')", "button:has-text('Tolak semua')",
            "button:has-text('Terima semua')", "button:has-text('Setuju')",
        ]
        for selector in selectors:
            try:
                button = page.locator(selector).first
                if await button.count():
                    await button.click(timeout=1500)
                    await page.wait_for_timeout(500)
                    return
            except Exception:
                continue

    async def _raise_if_blocked(self, page):
        try:
            body = (await page.locator("body").inner_text(timeout=1200)).lower()
        except Exception:
            return
        markers = ("unusual traffic", "aktivitas tidak biasa", "our systems have detected", "captcha")
        if any(marker in body for marker in markers):
            raise RuntimeError("Google mendeteksi traffic tidak biasa; tunggu sebentar atau gunakan proxy lain")

    async def _extract_details(self, page):
        try:
            data = await page.evaluate("""() => {
                const text = (...selectors) => {
                    for (const selector of selectors) {
                        const el = document.querySelector(selector);
                        const value = (el?.innerText || el?.textContent || '').trim();
                        if (value) return value;
                    }
                    return null;
                };
                const attr = (name, ...selectors) => {
                    for (const selector of selectors) {
                        const value = document.querySelector(selector)?.getAttribute(name);
                        if (value) return value;
                    }
                    return null;
                };
                return {
                    name: text('h1.DUwDvf', 'h1.fontHeadlineLarge'),
                    ratingLabel: attr('aria-label', 'span[aria-label*="star"]', 'span[aria-label*="bintang"]'),
                    reviewsLabel: attr('aria-label', 'button[aria-label*="review"]', 'button[aria-label*="ulasan"]'),
                    reviewsText: text('button[aria-label*="review"] span', 'button[aria-label*="ulasan"] span'),
                    address: text('button[data-item-id="address"] .Io6YTe', '[data-item-id="address"] .Io6YTe', 'div[data-attrid="address"] span'),
                    website: attr('href', 'a[data-item-id="authority"]', 'a[aria-label*="website" i]', 'a[aria-label*="situs web" i]'),
                    phone: text('button[data-item-id*="phone"] .Io6YTe', 'div[data-item-id*="phone"] .Io6YTe', 'a[data-item-id*="phone"]'),
                    phoneHref: attr('href', 'a[href^="tel:"]'),
                    category: text('button[jsaction*="category"]', 'span.DkEaL'),
                };
            }""")
        except Exception:
            return
        name = (data or {}).get("name")
        if not name or self.is_dedicated_website(data.get("website")):
            return
        phone = data.get("phone") or (data.get("phoneHref") or "").removeprefix("tel:")
        cleaned_phone = self.clean_phone(phone)
        if not cleaned_phone:
            return
        key = self.place_key(name, cleaned_phone, data.get("address"))
        if key in self.seen_places:
            return
        rating = None
        rating_match = re.search(r"(\d(?:[.,]\d)?)", data.get("ratingLabel") or "")
        if rating_match:
            rating = float(rating_match.group(1).replace(",", "."))
        reviews = None
        review_source = data.get("reviewsLabel") or data.get("reviewsText") or ""
        review_match = re.search(r"([\d.,]+)", review_source)
        if review_match:
            reviews = int(re.sub(r"\D", "", review_match.group(1)) or 0)
        self.seen_places.add(key)
        await self._record_result({
            "name": name.strip(), "phone": cleaned_phone, "address": data.get("address"),
            "rating": rating, "reviews": reviews, "category": data.get("category"),
            "wa_link": self.make_wa_link(cleaned_phone), "maps_url": page.url,
        })

import asyncio
import logging
import re
from urllib.parse import quote
from playwright.async_api import async_playwright
import config

logger = logging.getLogger(__name__)


class GoogleMapsScraper:

    def __init__(self):
        self.results = []
        self.seen_names = set()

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
        if not cleaned:
            return None
        return f"https://wa.me/{cleaned}"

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
        for line in lines:
            match = re.fullmatch(r"(\d(?:[,.]\d)?)", line)
            if match:
                rating = float(match.group(1).replace(",", "."))
                break
        name = lines[0]
        address = None
        category = None
        for line in lines[1:]:
            if line == "Rute" or line.startswith("Buka") or line.startswith("Tutup") or phone and phone in line:
                continue
            if re.fullmatch(r"\d(?:[,.]\d)?", line):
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
            "reviews": None,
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

    async def search(self, query, max_results=50):
        self.results = []
        self.seen_names = set()
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=config.HEADLESS, proxy=self.proxy_config())
                context = await browser.new_context(
                    viewport={"width": 1280, "height": 900},
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                    locale="id-ID",
                )
                await context.route(
                    "**/*",
                    lambda route: route.abort() if route.request.resource_type in ("image", "media", "font") else route.continue_(),
                )
                page = await context.new_page()
                try:
                    await self._do_search(page, query, max_results)
                except Exception as e:
                    logger.exception("Scrape error")
                    raise RuntimeError(f"scrape failed: {e}") from e
                finally:
                    await browser.close()
        except Exception as e:
            logger.exception("Browser error")
            if str(e).startswith("scrape failed:"):
                raise RuntimeError(f"browser failed: {e}") from e
            raise RuntimeError(f"browser failed: {e}") from e
        return self.results

    async def _do_search(self, page, query, max_results):
        await page.goto(self.search_url(query), timeout=config.PAGE_TIMEOUT, wait_until="domcontentloaded")
        await self._accept_consent_if_present(page)
        await page.wait_for_timeout(3000)

        results_panel = page.locator('div[role="feed"], div.m6QErb[aria-label]').first
        try:
            await results_panel.wait_for(timeout=10000)
        except Exception:
            return

        no_new_count = 0
        for _ in range(config.MAX_SCROLL):
            prev_count = len(self.results)
            listings = page.locator("div.Nv2PK")
            count = await listings.count()
            if count == 0:
                listings = page.locator("a.hfpxzc")
                count = await listings.count()

            for i in range(count):
                if len(self.results) >= max_results:
                    return
                try:
                    item = listings.nth(i)
                    await item.scroll_into_view_if_needed(timeout=5000)
                    if await self._extract_listing_card(item, query):
                        if len(self.results) >= max_results:
                            return
                        continue
                    await item.click(timeout=5000)
                    await page.wait_for_timeout(1500)
                    await self._extract_details(page, query)
                except Exception:
                    continue

            if len(self.results) == prev_count:
                no_new_count += 1
                if no_new_count >= 2:
                    break
            else:
                no_new_count = 0

            await results_panel.evaluate("el => el.scrollTop = el.scrollTop + 800")
            await page.wait_for_timeout(1500)

    async def _extract_listing_card(self, item, query):
        try:
            text = await item.inner_text(timeout=1500)
        except Exception:
            return False
        if "situs web" in text.lower() or "\nwebsite\n" in text.lower():
            return True
        maps_url = None
        try:
            link = item.locator("a.hfpxzc").first
            maps_url = await link.get_attribute("href", timeout=1000)
        except Exception:
            pass
        parsed = self.parse_listing_card(text, maps_url)
        if not parsed or parsed["name"] in self.seen_names:
            return False
        self.seen_names.add(parsed["name"])
        self.results.append(parsed)
        return True

    async def _accept_consent_if_present(self, page):
        selectors = [
            "button:has-text('Accept all')",
            "button:has-text('Saya setuju')",
            "button:has-text('Terima semua')",
            "button:has-text('Setuju')",
        ]
        for selector in selectors:
            try:
                button = page.locator(selector).first
                if await button.count():
                    await button.click(timeout=2000)
                    await page.wait_for_timeout(1000)
                    return
            except Exception:
                continue

    async def _extract_details(self, page, query):
        name_el = page.locator("h1.DUwDvf, h1.fontHeadlineLarge").first
        try:
            name = await name_el.inner_text(timeout=5000)
            name = name.strip()
        except Exception:
            return

        if not name or name in self.seen_names:
            return

        rating = None
        reviews = None
        try:
            rating_el = page.locator('span[aria-label*="star"], span[aria-label*="bintang"]').first
            rating_text = await rating_el.get_attribute("aria-label", timeout=3000)
            if rating_text:
                m = re.search(r"([\d.]+)", rating_text)
                if m:
                    rating = float(m.group(1))
        except Exception:
            pass

        try:
            reviews_el = page.locator('span span[aria-label*="review"], span span[aria-label*="ulasan"], button[aria-label*="review"] span').first
            reviews_text = await reviews_el.inner_text(timeout=3000)
            m = re.search(r"([\d.,]+)", reviews_text.replace(".", "").replace(",", ""))
            if m:
                reviews = int(m.group(1))
        except Exception:
            pass

        address = None
        try:
            addr_el = page.locator('button[data-item-id="address"] div.Io6YTe, div[data-attrid="address"] span').first
            address = await addr_el.inner_text(timeout=3000)
        except Exception:
            pass

        website = None
        try:
            web_el = page.locator('a[data-item-id="authority"] div.Io6YTe, a[data-item-id="authority"]').first
            website = await web_el.inner_text(timeout=3000)
        except Exception:
            pass

        if website:
            return

        phone = None
        try:
            phone_el = page.locator('button[data-item-id*="phone"] div.Io6YTe, div[data-item-id*="phone"] div.Io6YTe, a[data-item-id*="phone"]').first
            phone = await phone_el.inner_text(timeout=3000)
        except Exception:
            pass

        if not phone:
            try:
                phone_link = page.locator('a[href^="tel:"]').first
                href = await phone_link.get_attribute("href", timeout=3000)
                if href:
                    phone = href.replace("tel:", "")
            except Exception:
                pass

        if not phone:
            return

        maps_url = page.url
        category = None
        try:
            cat_el = page.locator('button[jsaction*="category"], span.DkEaL').first
            category = await cat_el.inner_text(timeout=2000)
        except Exception:
            pass

        wa_link = self.make_wa_link(phone)

        self.seen_names.add(name)
        self.results.append({
            "name": name,
            "phone": self.clean_phone(phone),
            "address": address,
            "rating": rating,
            "reviews": reviews,
            "category": category,
            "wa_link": wa_link,
            "maps_url": maps_url,
        })

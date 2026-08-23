import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scraper import GoogleMapsScraper


class FakeLocator:
    def __init__(self, count=0):
        self._count = count
        self.first = self

    async def wait_for(self, timeout=None):
        return None

    async def count(self):
        return self._count

    async def evaluate(self, script):
        return None


class FakePage:
    def __init__(self):
        self.urls = []
        self.selectors = []

    async def goto(self, url, timeout=None, wait_until=None):
        self.urls.append(url)

    async def wait_for_timeout(self, timeout):
        return None

    def locator(self, selector):
        self.selectors.append(selector)
        if selector == 'div[role="feed"], div.m6QErb[aria-label]':
            return FakeLocator(count=0)
        if selector in {"div.Nv2PK", "a.hfpxzc"}:
            return FakeLocator(count=0)
        raise AssertionError(f"unexpected selector: {selector}")


@pytest.mark.asyncio
async def test_do_search_navigates_directly_to_maps_search_url():
    scraper = GoogleMapsScraper()
    page = FakePage()

    await scraper._do_search(page, "dokter gigi di bekasi", 10)

    assert page.urls == ["https://www.google.com/maps/search/dokter%20gigi%20di%20bekasi"]
    assert all("#searchboxinput" not in selector for selector in page.selectors)


def test_parse_listing_card_skips_websites_and_extracts_phone():
    scraper = GoogleMapsScraper()
    with_website = """Klinik Gigi Bekasi - FDC
5,0
Klinik Gigi - Jl. KH. Noer Ali
0811-1918-0732
Situs Web
Rute"""
    without_website = """Dokter Gigi Bekasi Sanafa Dental Clinic
4,8
Klinik Gigi - Jl. Raya Bekasi
Buka - Tutup pukul 21.00 - 0812-3456-7890
Rute"""

    assert scraper.parse_listing_card(with_website, "maps-url") is None
    parsed = scraper.parse_listing_card(without_website, "maps-url")

    assert parsed["name"] == "Dokter Gigi Bekasi Sanafa Dental Clinic"
    assert parsed["phone"] == "6281234567890"
    assert parsed["rating"] == 4.8
    assert parsed["maps_url"] == "maps-url"


def test_third_party_profile_is_not_treated_as_dedicated_website():
    scraper = GoogleMapsScraper()

    assert scraper.is_dedicated_website("https://example-clinic.id") is True
    assert scraper.is_dedicated_website("https://instagram.com/example-clinic") is False
    assert scraper.is_dedicated_website("https://wa.me/628123456789") is False

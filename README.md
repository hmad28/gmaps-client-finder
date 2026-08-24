# GMaps Client Finder

GMaps Client Finder adalah aplikasi lokal untuk mencari, memprioritaskan, dan mengelola prospek bisnis dari Google Maps yang belum memiliki website. Aplikasi ini ditujukan untuk penyedia jasa pembuatan website, local SEO, dan tim prospeksi UMKM.

Backend berjalan dengan FastAPI, penyimpanan memakai SQLite, dan proses ekstraksi Google Maps memakai Playwright. UI disediakan sebagai dashboard operasional untuk single search, bulk scan wilayah, scoring prospek, dan pipeline outreach.

## Fitur Utama

- Single search Google Maps untuk riset cepat.
- Bulk scan berbasis kombinasi `niche + area`, cocok untuk daftar kelurahan atau kecamatan.
- Filter otomatis untuk bisnis tanpa website.
- Normalisasi nomor telepon Indonesia dan pembuatan link WhatsApp.
- Skor prospek berdasarkan nomor telepon, alamat, rating, dan jumlah ulasan.
- Pipeline outreach: `Baru`, `Qualified`, `Kontak 1`, `Audit dikirim`, `Call`, `Proposal`, `Won`, dan `Lost`.
- Dashboard responsif bergaya TailAdmin dengan dark mode, filter pipeline, drawer detail, dan progress scan bertahap.
- Setiap prospek langsung disimpan ke SQLite dan ditampilkan di tabel saat ditemukan, tanpa menunggu scan selesai.
- Scan aktif otomatis disambungkan kembali setelah halaman di-refresh; hasil parsial yang sudah ditemukan tetap aman di database.
- Digital Presence Crosscheck via DDGS in-process: pencarian website eksternal, social discovery, link-in-bio, identity confidence, dan evidence per prospek tanpa biaya API atau Docker.
- Query crosscheck berjenjang dengan retry/backoff, throttle, serta cache in-memory agar tidak membombardir upstream search engine.
- Verifikasi ownership root domain: homepage/contact/about branding, telepon, alamat, JSON-LD, dan relasi sosial dipisahkan dari relevansi halaman hasil pencarian.
- Status qualification terpisah: `No website confirmed`, `Social only`, `Website found`, dan `Uncertain`.
- Artikel, media, directory, dan halaman pihak ketiga disimpan sebagai `Third-party mention`, bukan dianggap official website.
- Template WhatsApp value-first yang bisa disalin dari tabel prospek.
- Progress console saat scraping agar proses panjang tidak terlihat seperti stuck.
- Dukungan proxy Playwright melalui environment variable.
- Test suite untuk API auth, bulk search, scoring, outreach, dan navigasi scraper.

## Tech Stack

- Python 3.12+
- FastAPI
- Uvicorn
- SQLAlchemy
- SQLite
- Playwright Chromium
- Jinja2
- Pytest

## Struktur Proyek

```text
.
├── main.py                 # FastAPI app dan endpoint API
├── scraper.py              # Google Maps scraper berbasis Playwright
├── database.py             # Model SQLAlchemy dan migrasi SQLite ringan
├── config.py               # Konfigurasi berbasis environment variable
├── crosscheck.py           # Resolver website/social dan identity scoring
├── templates/index.html    # Dashboard web
├── tests/                  # Test API dan scraper
├── requirements.txt        # Dependency Python
├── start.bat               # Setup dan startup aplikasi Windows
└── README.md
```

## Prasyarat

- Python 3.12 atau lebih baru
- Git
- Koneksi internet
- Playwright browser runtime

## Instalasi

```powershell
pip install -r requirements.txt
python -m playwright install chromium
```

Atau gunakan helper Windows:

```powershell
start.bat
```

`start.bat` memasang dependency Python, menyiapkan Chromium, lalu menjalankan dashboard. Search crosscheck berjalan langsung di proses aplikasi; tidak ada service atau port tambahan.

## Konfigurasi

Konfigurasi dibaca dari environment variable.

| Variable | Default | Keterangan |
| --- | --- | --- |
| `ADMIN_TOKEN` | `change-me` | Token untuk endpoint mutasi dan scraping. Ganti sebelum dipakai serius. |
| `ACCESS_PASSCODE` | kosong | Passcode bersama untuk membuka dashboard. Jika kosong, halaman login dinonaktifkan. |
| `SESSION_SECRET` | mengikuti `ADMIN_TOKEN` | Secret penandatangan session cookie. Gunakan nilai acak yang berbeda di production. |
| `ACCESS_SESSION_HOURS` | `12` | Durasi login tim sebelum diminta memasukkan passcode lagi. |
| `ACCESS_COOKIE_SECURE` | `false` | Set `true` saat aplikasi hanya dilayani melalui HTTPS. |
| `DB_PATH` | `data.db` | Lokasi SQLite database lokal. |
| `HOST` | `127.0.0.1` | Host Uvicorn. Default aman untuk lokal. |
| `PORT` | `8080` | Port aplikasi. |
| `HEADLESS` | `true` | Mode browser Playwright. |
| `MAX_SCROLL` | `10` | Batas scroll panel hasil Google Maps. |
| `PAGE_TIMEOUT` | `30000` | Timeout Playwright dalam milidetik. |
| `SCRAPE_TIMEOUT` | `180` | Batas total satu query dalam detik agar job tidak berjalan tanpa akhir. |
| `DETAIL_TIMEOUT` | `2500` | Batas tunggu panel detail tiap listing dalam milidetik. |
| `PROXY_SERVER` | kosong | Proxy Playwright, contoh `http://p.webshare.io:80`. |
| `PROXY_USERNAME` | kosong | Username proxy jika provider memakai auth terpisah. |
| `PROXY_PASSWORD` | kosong | Password proxy jika provider memakai auth terpisah. |
| `SEARCH_PROVIDER` | `ddgs` | Provider crosscheck: `ddgs` (gratis/in-process) atau `serper` (fallback opsional). |
| `DDGS_REGION` | `id-id` | Region pencarian untuk hasil Indonesia. |
| `DDGS_BACKEND` | `auto` | Backend metasearch. `auto` memilih engine yang tersedia. |
| `DDGS_PROXY` | kosong | Proxy khusus DDGS bila diperlukan. |
| `SERPER_API_KEY` | kosong | Hanya dibutuhkan bila `SEARCH_PROVIDER=serper`. |
| `SERPER_ENDPOINT` | `https://google.serper.dev/search` | Endpoint fallback Serper. |
| `CROSSCHECK_TIMEOUT` | `12` | Timeout request crosscheck dalam detik. |
| `CROSSCHECK_DELAY` | `0.75` | Jeda minimal antar-request agar tidak menembak upstream terlalu cepat. |
| `CROSSCHECK_CACHE_TTL` | `86400` | TTL cache query dalam detik selama worker crosscheck hidup. |
| `CROSSCHECK_MAX_CANDIDATES` | `3` | Maksimum kandidat website yang dicrawl per prospek. |

Contoh menjalankan dengan token sendiri:

```powershell
$env:ADMIN_TOKEN="your-secret-token"
$env:SEARCH_PROVIDER="ddgs"
python main.py
```

## Menjalankan Aplikasi

```powershell
python main.py
```

Buka:

```text
http://127.0.0.1:8080
```

Secara default aplikasi hanya bind ke `127.0.0.1`. Jangan gunakan `HOST=0.0.0.0` tanpa proteksi jaringan tambahan.

## Workflow Prospeksi

1. Pilih mode `Single` untuk query cepat seperti `dokter gigi bekasi`.
2. Pilih mode `Bulk` untuk kombinasi banyak niche dan area, misalnya `dokter gigi`, `klinik kecantikan`, dan daftar kelurahan.
3. Jalankan scan dan pantau progress console. Prospek yang cocok akan langsung masuk ke database dan tabel.
4. Buka panel `Digital Presence Crosscheck`, pilih ukuran batch, lalu jalankan crosscheck untuk data pending.
5. Filter hasil menjadi `No website confirmed`, `Social only`, `Website via search`, atau `Perlu review`.
6. Buka detail prospek untuk melihat official website, social profile, confidence, dan evidence URL.
7. Urutkan tabel berdasarkan `Skor prospek`, update pipeline, lalu tandai prospek yang sudah dihubungi.

Crosscheck menjalankan pencarian berjenjang: nama + lokasi, nama + telepon, nama + `website`, social profile, dan link-in-bio. Hasil search hanya dianggap discovery candidate. Aplikasi kemudian membuka root domain serta maksimal dua halaman support (`contact/about`) dan memisahkan relevance score dari ownership score.

Website hanya dinyatakan resmi jika `ownership_score >= 70`, memiliki minimal satu strong ownership signal, dan tidak terkena hard reject. Strong signal mencakup nomor telepon pada homepage/contact, identitas JSON-LD bisnis, kecocokan alamat kuat, atau domain yang berasal dari profil sosial terverifikasi. Domain media/directory, root brand berbeda, serta article-only mention disimpan sebagai `THIRD_PARTY_MENTION`. Kegagalan/timeout provider menghasilkan `UNCERTAIN`; aplikasi hanya memberi status `NO_WEBSITE_CONFIRMED` bila seluruh discovery selesai tanpa error.

Gunakan scope `Crosscheck ulang semua` untuk memproses kembali data completed dari versi algoritma sebelumnya. Scope `Pending saja` hanya mengambil prospek baru atau crosscheck yang pernah gagal.

DDGS berjalan sebagai library Python di worker thread sehingga pencarian tidak memblokir dashboard. Tidak ada daemon, container, atau API key yang harus disiapkan. Search engine upstream tetap dapat melakukan rate-limit; karena itu aplikasi memakai query bertahap, jeda, cache, retry/backoff, dan status `UNCERTAIN` ketika provider sedang diblokir.

## API Ringkas

Semua endpoint mutasi membutuhkan header:

```text
X-Admin-Token: <ADMIN_TOKEN>
```

Endpoint utama:

- `GET /` - Dashboard web.
- `POST /api/search?query=...&max_results=...` - Single search.
- `POST /api/search/bulk` - Bulk search dari daftar niche dan lokasi.
- `POST /api/jobs/search` - Mulai single search sebagai background job.
- `POST /api/jobs/search/bulk` - Mulai bulk search sebagai background job.
- `POST /api/jobs/crosscheck` - Crosscheck prospek pending atau ID tertentu sebagai background job.
- `GET /api/jobs/{job_id}` - Progress aktual, tahap, jumlah listing, dan hasil job.
- `DELETE /api/jobs/{job_id}` - Batalkan job yang masih berjalan.
- `GET /api/prospects` - List prospek dengan filter, search, sort, dan pagination.
- `GET /api/prospects/{id}/crosscheck` - Detail hasil crosscheck dan evidence terurut berdasarkan confidence.
- `PUT /api/prospects/{id}/contacted` - Toggle status sudah dihubungi.
- `PUT /api/prospects/{id}/outreach` - Update pipeline outreach.
- `DELETE /api/prospects/{id}` - Hapus prospek.
- `GET /api/stats` - Ringkasan statistik.
- `GET /api/history` - Riwayat pencarian.

Contoh bulk search:

```powershell
Invoke-WebRequest `
  -Method POST `
  -Uri "http://127.0.0.1:8080/api/search/bulk" `
  -Headers @{ "X-Admin-Token" = "your-secret-token" } `
  -ContentType "application/json" `
  -Body '{"niches":["dokter gigi"],"locations":["Lebak Bulus","Pondok Labu"],"max_results_per_query":10}'
```

## Testing

```powershell
pytest
python -m py_compile main.py scraper.py database.py config.py
python -m pip check
```

Test memakai SQLite temporary agar tidak mengotori `data.db` lokal.

## Data Lokal

`data.db` berisi data prospek lokal dan tidak ikut commit karena sudah masuk `.gitignore`. Path default database selalu di-resolve ke folder proyek, jadi data yang sama tetap digunakan meskipun aplikasi dijalankan dari working directory berbeda. File cache Python, cache pytest, dan `.env` juga diabaikan.

## Catatan Compliance

Pastikan penggunaan Google Maps, WhatsApp, dan data kontak mematuhi terms masing-masing platform serta hukum privasi yang berlaku. Gunakan pendekatan value-first, hormati opt-out, dan hindari spam atau pengiriman massal yang tidak relevan.

## Referensi Reliability

Implementasi scraper tetap ditulis untuk arsitektur Python/Playwright proyek ini. Strategi job lifecycle, bounded scrolling, multi-signal completion, selector fallback, dan deduplikasi diinformasikan oleh proyek open-source [MapReach AI Lead Finder](https://github.com/sahilchavan751/Lead-finder-extension), [GhostMap](https://github.com/uppifyagency/ghostmap), [GeoLeadScraper](https://github.com/ozhehkovski/geoleadscraper), dan [gosom/google-maps-scraper](https://github.com/gosom/google-maps-scraper).

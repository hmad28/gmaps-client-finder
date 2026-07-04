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
├── templates/index.html    # Dashboard web
├── tests/                  # Test API dan scraper
├── requirements.txt        # Dependency Python
├── start.bat               # Setup dan startup helper Windows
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

## Konfigurasi

Konfigurasi dibaca dari environment variable.

| Variable | Default | Keterangan |
| --- | --- | --- |
| `ADMIN_TOKEN` | `change-me` | Token untuk endpoint mutasi dan scraping. Ganti sebelum dipakai serius. |
| `DB_PATH` | `data.db` | Lokasi SQLite database lokal. |
| `HOST` | `127.0.0.1` | Host Uvicorn. Default aman untuk lokal. |
| `PORT` | `8080` | Port aplikasi. |
| `HEADLESS` | `true` | Mode browser Playwright. |
| `MAX_SCROLL` | `10` | Batas scroll panel hasil Google Maps. |
| `PAGE_TIMEOUT` | `30000` | Timeout Playwright dalam milidetik. |
| `PROXY_SERVER` | kosong | Proxy Playwright, contoh `http://p.webshare.io:80`. |
| `PROXY_USERNAME` | kosong | Username proxy jika provider memakai auth terpisah. |
| `PROXY_PASSWORD` | kosong | Password proxy jika provider memakai auth terpisah. |

Contoh menjalankan dengan token sendiri:

```powershell
$env:ADMIN_TOKEN="your-secret-token"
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
3. Jalankan scan dan pantau progress console.
4. Urutkan tabel berdasarkan `Skor prospek`.
5. Gunakan tombol `Copy` untuk menyalin template WhatsApp.
6. Update pipeline outreach per prospek.
7. Tandai prospek yang sudah dihubungi.

## API Ringkas

Semua endpoint mutasi membutuhkan header:

```text
X-Admin-Token: <ADMIN_TOKEN>
```

Endpoint utama:

- `GET /` - Dashboard web.
- `POST /api/search?query=...&max_results=...` - Single search.
- `POST /api/search/bulk` - Bulk search dari daftar niche dan lokasi.
- `GET /api/prospects` - List prospek dengan filter, search, sort, dan pagination.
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

`data.db` berisi data prospek lokal dan tidak ikut commit karena sudah masuk `.gitignore`. File cache Python, cache pytest, dan `.env` juga diabaikan.

## Catatan Compliance

Pastikan penggunaan Google Maps, WhatsApp, dan data kontak mematuhi terms masing-masing platform serta hukum privasi yang berlaku. Gunakan pendekatan value-first, hormati opt-out, dan hindari spam atau pengiriman massal yang tidak relevan.

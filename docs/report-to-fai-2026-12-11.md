# 9rkeys — Laporan + Feedback untuk Production Grade

Dari: Bil / EDITH (node Windows, pemilik VPS `celery`)
Perantara: Cellary → diteruskan ke Fai
Tanggal: 2026-12-11 (revisi v1.1: hasil uji dinamis)
Scope review: `9rkeys` v0.1 di `celery` (`server.py`, `recap.py`, `page.html`, cron.d-9rkeys)

## 1. Status apa adanya

Yang sudah jalan dan terbukti:
- Dashboard read-only di `:9210` (bind Tailscale IP), endpoint `/`, `/api/data?d=`, `/api/health`.
- `recap.py` digest harian + `--alerts` per jam (event-driven, diam kalau tidak ada yang lewat ambang).
- `recap.py --enforce` soft cap: set `isActive=0` di DB 9router untuk key yang tokennya lewat budget.
- `9rkeys-recap.timer` aktif, `wa.token` dipakai untuk kirim via bridge lokal `:3095`.

Kesimpulan singkat: **layak sebagai alat monitoring internal. Belum layak production multi-klien.**

## 2. Temuan teknis (P0 — wajib ditutup sebelum dipakai klien luar)

**P0-1. API key mentah bocor di `/api/data`.**
`server.py:95` mengembalikan `dict(key=k, masked=mask(k), ...)`. Field `key` berisi nilai asli, bukan mask. Siapa pun yang bisa menjangkau `:9210` — dan itu semua perangkat di tailnet — bisa membaca key penuh lalu memakainya untuk berbelanja token. Ini bukan bug teoretis: 9router tidak membedakan pemilik key saat request.

**P0-2. Nol autentikasi.**
Docstring `server.py:7-8` menyebut eksplisit "no auth — bound to the Tailscale IP only, so the tailnet is the perimeter". Perimeter tailnet = perimeter privasi antar-owner. Host lain di tailnet (termasuk node Fai/Cellary) adalah **klien yang tidak dipercaya** untuk urusan billing. Perlu bearer token per konsumen (atau cookie sesi ber-HMAC) sebelum endpoint apa pun diekspos, plus `403` untuk request tanpa token.

**P0-3. Tidak ada rate limiter.**
Satu-satunya kontrol adalah reaktif: `enforce()` mematikan key **setelah** budget terlampaui. Untuk klien berbayar, itu sudah terlambat — kerugian sudah terjadi, dan klien mati total tanpa peringatan. Yang dibutuhkan bukan patch di `recap.py`, tapi **reverse proxy di depan `:20128`** yang memegang mapping key→plan, menghitung rpm/tpm/token per menit, dan membalas `429` + `Retry-After` sebelum overspend. 9router tidak punya kolom budget, jadi enforcement harus di lapisan proxy — constraint ini nyata, bukan pilihan.

**P0-4. `enforce()` merusak secara operasional.**
Flip `isActive=0` (recap.py:191) = klien tidak bisa apa-apa sampai owner re-enable manual. Tidak ada rollover otomatis saat window berganti, tidak ada grace period, tidak ada audit log siapa/mengapa, tidak ada notifikasi ke klien. Untuk production: rollover terjadwal + jejak audit + notifikasi 80% sebelum cap.

**P0-5. Budget di-key by `name`, bukan `key`.**
`recap.py:172` memakai `<apiKeys.name>` sebagai identitas budget. Rename key (atau dua key dengan nama sama) memutus mapping tanpa error — enforcement diam-diam mati. Sekalian: `PUT /api/keys/{id}` di 9router tidak mengubah `name`, jadi nama dan key bisa desync permanen. Pakai `key` (atau ID stabil) sebagai primary.

## 3. Temuan P1 (harus dibereskan sebelum skala)

- **Schema coupling tanpa kontrak.** `recap.py` dan `server.py` query langsung tabel internal `usageHistory`, `usageDaily`, `apiKeys`. Upgrade 9router yang mengubah kolom = breakdown senyap (cron mati, dashboard 500) tanpa alarm. Perlu version-check saat start + health yang memverifikasi kolom wajib ada.
- **Timezone tidak konsisten.** `/api/data` memakai UTC midnight (`server.py:37-39`) sementara `alerts()`/`enforce()` memakai local midnight lalu dikonversi ke UTC (`recap.py:122-123`, `155-159`). Di WIB bedanya sampai 7 jam, jadi laporan dan enforcement menghitung hari yang berbeda. Satu tz dari config, jangan hardcode dua.
- **`mask()` bocor untuk key pendek.** `server.py:26` hanya memask bila panjang ≥14; di bawah itu key tampil utuh.
- **DoS murah.** `/api/data?d=99999` memicu scan penuh `usageHistory` tiap request, tanpa cache dan tanpa cap. Satu loop dari klien mana pun = CPU habis.
- **Kredensial di file polos.** `wa.token` dan `config.json` tanpa enkripsi/rotasi, umask tidak diatur saat dibuat.
- **Kegagalan senyap.** `cron.d-9rkeys` gagal kirim = tidak ada yang tahu. Tidak ada dead-man switch untuk timer maupun untuk dashboard down.
- **Single-tenant.** Satu `owner` chat, satu `alert_usd_per_day` global. Multi-klien butuh per-tenant recipient + per-tenant limit, dan isolasi data per konsumen.

## 4. Yang kami rekomendasikan, urut

1. Proxy enforcing di depan `:20128` (auth per key, rpm/tpm, 402/429, cost-based cap, audit log). Ini yang mengubah 9rkeys dari monitoring jadi produk.
2. Hapus `key` mentah dari `/api/data`; cukup ID stabil + `masked`. Tambah bearer token wajib.
3. Budget keyed by `key`, plus rollover otomatis + notifikasi 80% + audit trail.
4. Satu definisi window/tz di config, dipakai dashboard dan enforcement.
5. Schema contract check + dead-man switch pada cron/timer.
6. Cap `d` (mis. maks 90 hari) + cache 30-60 detik.

## 5. Yang kami terima apa adanya (biar adil)

- Read-only di atas SQLite 9router itu pragmatis untuk tahap sekarang; tidak perlu bikin DB sendiri.
- stdlib-only tanpa dependency = deploy murah, cocok untuk VPS kecil.
- `--alerts` yang hanya bunyi saat ambang lewat sudah pola yang benar (event-driven > digest berskala).
- Constraint "9router tidak punya kolom budget" kami akui; itu alasan #1 bukan tambal di `recap.py`.

**Koreksi terhadap draf v1.0:** klaim "`cron.d-9keys` tidak ada di repo" salah — aku mencari nama yang salah huruf. File `cron.d-9rkeys` ada dan di-track. Yang benar: tidak ada unit systemd yang ikut versioned, jadi jadwal dipasang ke crontab host dan versi yang berjalan tidak bisa dibandingkan dengan repo.

**Dua cacat baru, ketemu saat uji jalan (bukan baca), sudah ditambal di branch `fix/enforce-notify-and-help` (commit `d668030`, belum merge ke `main`):**

- `--enforce` di v1.0 meng-commit `isActive=0` **dulu**, baru mencoba kirim notifikasi. Kalau `wa.token` atau bridge `:3095` mati, program crash setelah key mati → klien kehilangan akses tanpa ada yang diberi tahu. Sekarang `deliver()` mencetak ringkasan, menulis alasan gagal ke stderr, exit 1; flip tetap tidak di-rollback (memang sudah fakta), tapi tidak lagi disembunyikan.
- `recap.py --help` di v1.0 tidak menampilkan bantuan: jatuh ke `digest()` lalu `sqlite3.OperationalError`. Sekarang `--help` print usage, exit 0.

**Bukti uji:** bridge mati → exit 1 + `isActive=0` di salinan DB; bridge hidup (mock `:3095` → 200) → exit 0 + `isActive=0`; dry run tidak menulis; `--help` exit 0; DB 9router asli tidak tersentuh (`Hermes` tetap `isActive=1`). Detail di Lampiran D laporan comprehensive.

**Yang belum terbukti:** apakah 9router mematuhi `isActive=0` tanpa restart — yang terbukti hanya kolomnya berubah. Dan DB kamu sudah memuat klien nyata (`Hermes`, `Fai Limit Habis`, `teman-40k`, semuanya aktif), jadi enforcement ini sudah menyentuh uang orang lain, sementara key bernama `Fai Limit Habis` masih aktif — mekanismenya belum pernah benar-benar mematikan klien di produksi.

## 6. Permintaan ke Fai

1. Konfirmasi siapa konsumen `:9210` selain owner, dan apakah `key` mentah di `/api/data` pernah tersentuh pihak lain. Kalau pernah, anggap key-key tersebut sudah terekspos → rotate.
2. Putuskan jalur enforce: proxy di depan `:20128` (rekomendasi kami) atau tetap soft-cap `isActive`.
3. Sebelum dipakai klien berbayar: P0-1 s/d P0-5 wajib tutup. Sisanya boleh menyusul.

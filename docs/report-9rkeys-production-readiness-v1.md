# 9R KEYS — COMPREHENSIVE PRODUCTION READINESS REPORT

**Dari:** Bil / EDITH (node Windows, pemilik VPS `celery`)
**Untuk:** Cellary → diteruskan ke Fai
**Tanggal:** 11 Desember 2026
**Versi:** 1.1 — revisi 11 Des 2026 (v1.0 + Lampiran D hasil uji dinamis)
**Status kode:** cacat notifikasi `--enforce` sudah ditambal di branch `fix/enforce-notify-and-help` (commit `d668030`), **belum** di-merge ke `main`
**Ruang lingkup:** `9rkeys` — dashboard, recap, dan enforcement monitoring 9router di VPS `celery`
**Artefak yang direview:** `server.py` (153 baris), `recap.py` (230 baris), `page.html` (24.184 B), `scripts/check-page.py`, `plans/ui-polish.md`, `config.example.json`, `docs/demo-*.json`, plus probe langsung ke `http://100.122.130.119:9210`

---

## 1. Ringkasan Eksekutif

Verdict: **9R Keys sudah layak sebagai alat monitoring internal, belum layak dipakai klien berbayar.**

Tiga kalimat yang menjelaskan semuanya:

1. Dashboard hanya bisa dibaca oleh orang yang sudah berada di tailnet, tetapi begitu berada di tailnet, orang itu mendapat **API key mentah** dari `/api/data` — terbukti dari probe langsung hari ini, bukan dugaan.
2. Belum ada satu pun mekanisme yang mencegah overspend. Satu-satunya kontrol adalah mematikan key **setelah** uangnya keluar.
3. Semua angka billing berasal dari tabel internal 9router yang bukan kontrak publik; satu upgrade 9router bisa membuat laporan mati diam-diam.

Pekerjaan yang memisahkan versi sekarang dari versi "matang" bukan polesan UI. Yang dibutuhkan satu komponen baru: **proxy enforcing di depan `:20128`**, sebagai satu-satunya jalur trafik, yang memegang identitas klien, kuota, dan mencatat pemakaian ke database miliknya sendiri. `9rkeys` lalu berubah peran dari "pembaca DB internal" menjadi "konsol kontrol di atas database itu".

Apa yang berubah di v1.1: klaim di laporan ini sekarang diuji ulang terhadap kode dan data nyata, bukan hanya dibaca. Hasilnya di Lampiran D — setiap pemeriksaan punya keluaran yang bisa dikutip. Dua cacat baru ketemu di jalur `--enforce` dan sudah ditambal di branch terpisah: (a) flip `isActive=0` di-commit **sebelum** notifikasi dikirim, sehingga bridge WA yang mati membuat key mati tanpa pemberitahuan; (b) `--help` tidak didukung dan jatuh ke `digest()` lalu crash. Yang belum berubah: `main` masih berisi versi 1.0 dari kode, dan seluruh rekomendasi arsitektur (proxy enforcing) masih rencana, bukan hasil.

Skala usaha: 5 item P0 bisa ditutup dalam satu iterasi pendek (perkiraan 1-2 hari kerja fokus). Proxy + migrasi billing adalah pekerjaan terpisah yang lebih besar (perkiraan 3-5 hari) dan sebaiknya tidak dicampur dengan perbaikan P0.

---

## 2. Metode Review

Yang dilakukan:

- Membaca utuh `server.py` dan `recap.py`, termasuk komentar `ponytail:` yang sengaja ditinggalkan penulis kode sebagai penanda kompromi.
- Membaca `plans/ui-polish.md` untuk memahami batasan desain yang sudah disepakati (tanpa dependency baru, system font, offline-first).
- Probe HTTP langsung dari node Windows ke dashboard di VPS: `GET /api/health` dan `GET /api/data?d=1`.
- Membandingkan output program dengan databasenya hanya sebatas schema (`apiKeys`, `usageHistory`, `usageDaily`), tanpa membuka kredensial siapa pun.

Batasan review yang harus dinyatakan jujur:

- Kami **tidak** menguji beban, tidak menjalankan load test, dan tidak menguji kegagalan jaringan. Semua klaim performa di laporan ini bersifat analitis, bukan hasil benchmark.
- Kami **tidak** memeriksa konfigurasi reverse proxy, firewall, maupun unit systemd di host secara langsung; bagian itu kami rujuk sebagai "perlu dikonfirmasi Fai".
- Kami **tidak** memverifikasi apakah key yang kini ada di DB pernah bocor sebelumnya. Itu pertanyaan untuk Fai, dan jawabannya menentukan apakah rotasi key wajib dilakukan.

Bukti probe hari ini, verbatim dari output:

```
GET /api/health  ->  {"ok":true}

GET /api/data?d=1  ->  period 1.0, nkeys 1
{
 "key":    "sk-0abe818... LEN=35",   <- nilai asli, bukan mask
 "masked": "sk-0ab...45dc",
 "name":   "probe-1",
 "active": "True",
 "allow":  ["dm40", "dr/deepseek-v4.1-flash"],
 "created":"2026-12-10T17:25:47.020Z",
 ...
}
```

Field `key` berisi 35 karakter, yaitu panjang key 9router utuh. Field `masked` yang di sebelahnya menunjukkan bahwa masking memang sudah ditulis — hanya tidak dipakai untuk field yang benar.

---

## 3. Arsitektur Saat Ini

Alur data hari ini:

```
klien/agent
   |
   |  HTTP + sk-... (tanpa auth tambahan, tanpa kuota)
   v
9router :20128  ---- tulis ---->  ~/.9router/db/data.sqlite
   |                                   |   (apiKeys, usageHistory, usageDaily)
   |  (tidak tahu apa-apa soal klien)  |
   |                                   |  baca read-only
   |                                   v
   |                            9rkeys server.py :9210  ---> page.html (dashboard)
   |                                   ^
   |                                   |  baca read-only / tulis isActive
   |                            9rkeys recap.py (cron)
   |                                   |
   |                                   v
   |                            whatsapp-bridge :3095 ---> WA owner (digest, alert, enforce)
   v
 upstream model (Deeprelay dkk)
```

Tiga sifat struktural yang penting dipahami sebelum bicara perbaikan:

1. **9router tidak mengenal konsep pelanggan.** Ia hanya mengenal key. Tidak ada kolom budget, tidak ada kolom plan, tidak ada kolom kuota. Semua pembatasan harus hidup di luar 9router.
2. **9rkeys menumpang database 9router.** Skema `usageHistory` dan `usageDaily` adalah detail internal aplikasi lain yang di-update bebas kapan saja.
3. **Tidak ada choke point.** Trafik bisa langsung ke `:20128` tanpa melalui apa pun. Selama itu benar, enforcement apa pun bersifat hiasan: klien cukup memakai key-nya dan 9router akan melayani.

---

## 4. Inventaris Komponen

- `server.py` — HTTP server stdlib (`ThreadingHTTPServer`), endpoint `/`, `/api/data?d=<hari>`, `/api/health`. Tanpa auth. READ_ONLY ke SQLite (`mode=ro`), kecuali satu jalur di `recap.py`.
- `recap.py` — tiga mode: digest harian (default), `--alerts` (per jam, hanya bunyi kalau ada yang lewat ambang), `--enforce` (flip `isActive=0`). Kirim via bridge WA lokal dengan bearer token dari file.
- `page.html` — dashboard satu file, tanpa CDN (dijaga oleh `scripts/check-page.py` yang memvalidasi ukuran < 24 KB, tag seimbang, nol URL eksternal, dan JS lolos `node --check`).
- `plans/ui-polish.md` — rencana polesan UI dengan constraint mengikat: stdlib + browser-native saja, system font, render penuh saat offline.
- `docs/demo-*.json` — fixture data 1/7/30/90 hari untuk pengembangan tampilan.
- `config.example.json` — tiga field: `owner`, `alert_usd_per_day`, `dashboard`. Yang aktif di host punya tambahan `budgets` dan `budget_window`.
- `cron.d-9rkeys` — **koreksi v1.1: klaim v1.0 di sini salah.** Waktu v1.0 ditulis, aku mencari nama `cron.d-9keys` (kurang satu huruf `r`), tidak ketemu, lalu menyimpulkan jadwal tidak versioned. Faktanya file `cron.d-9rkeys` ada dan di-track di repo. Yang tetap benar: tidak ada unit systemd (`*.service` / `*.timer`) di repo, jadi jadwal dipasang ke crontab host — versi yang benar-benar berjalan di host tidak bisa dibandingkan dengan repo dari node ini. Temuan kecilnya berubah: bukan "tidak versioned", tapi "versioned di repo, dipasang dengan cara yang tidak bisa diverifikasi dari repo".

---

## 5. Temuan P0 — Wajib Ditutup Sebelum Klien Luar

### P0-1. API key mentah dikembalikan oleh `/api/data`

Lokasi: `server.py:95` — `dict(key=k, masked=mask(k), **m, ...)`.

`k` adalah nilai asli dari kolom `apiKeys.key`. `mask(k)` dihitung, dikirim sebagai field `masked`, tetapi nilai aslinya tetap ikut. Artinya seluruh key di sistem dapat dibaca dalam bentuk yang bisa langsung dipakai, oleh siapa pun yang bisa membuka `:9210`.

Dampak: kebocoran kredensial penuh. Bukan hanya nama dan biaya, tetapi kunci untuk berbelanja token. Di kombinasikan dengan tidak adanya rate limit (P0-3), satu pembacaan menghasilkan kerugian tanpa batas sampai ada yang sadar.

Perbaikan: hapus field `key` dari payload, sisakan identifier stabil (mis. `id` atau hash 8 karakter) + `masked`. Pastikan `mask()` juga dipakai di semua tempat lain yang menyentuh key, termasuk log dan pesan WA.

### P0-2. Nol autentikasi di permukaan dashboard

Lokasi: `server.py:7-8`, komentar penulis kode sendiri: "no auth — bound to the Tailscale IP only, so the tailnet is the perimeter."

Penalaran itu valid untuk satu orang yang mengakses dashboard miliknya sendiri. Tidak valid begitu ada owner lain di tailnet yang sama. Tailnet adalah perimeter **jaringan**, bukan perimeter **wewenang**. Peer di tailnet — termasuk node kami dan node Fai — bukan pihak yang dipercaya untuk urusan billing.

Perbaikan: bearer token wajib untuk semua endpoint, disimpan sebagai file 0600 per konsumen, dicek dengan `hmac.compare_digest`, dan dibalas `401` tanpa body. `/api/health` boleh tetap terbuka tapi hanya boleh mengembalikan `{"ok":true}` tanpa detail.

### P0-3. Tidak ada rate limiter maupun kuota pre-emptive

Fakta: `recap.py` hanya punya satu bentuk enforcement — `enforce()` mematikan key setelah token terpakai melewati budget (baris 191, `update apiKeys set isActive=0`). Tidak ada rpm, tidak ada tpm, tidak ada batas per menit, tidak ada `429`, tidak ada `Retry-After`.

Konsekuensi yang harus diterima apa adanya: **enforcement reaktif bukan pengaman, itu catatan kematian.** Klien yang salah script bisa menghabiskan kuota satu bulan dalam beberapa menit, dan respons sistem adalah mematikan dia setelah kerugian terjadi.

Perbaikan yang benar bukan menambah loop di `recap.py`, tetapi **proxy enforcing** di depan `:20128`:

- Memegang mapping key → plan (rpm, tpm, cap biaya per hari/bulan).
- Menghitung counter di memori (sliding window), memblokir dengan `429` + `Retry-After` sebelum overspend.
- Meneruskan request yang lolos dengan streaming utuh ke upstream.
- Mencatat satu baris per request ke database miliknya sendiri: key, model, token masuk/keluar, biaya, status, latensi.

### P0-4. Enforcement bersifat merusak dan manual

Lokasi: `recap.py:162-204`.

Masalah berlapis: (a) mematikan `isActive` berarti klien tidak bisa apa pun sampai owner menyalakan lagi; (b) tidak ada rollover otomatis saat window berganti, jadi key yang dimatikan bulan lalu tetap mati bulan ini; (c) tidak ada grace period maupun notifikasi ke klien; (d) tidak ada audit log — tidak ada catatan siapa mematikan apa dan kapan.

Status per 11 Des 2026: satu lapisan sudah ditambal — `deliver()` di `recap.py` (branch `fix/enforce-notify-and-help`) membuat kegagalan kirim WA tidak lagi menutupi fakta bahwa key sudah dimatikan; ringkasan tetap dicetak, alasan gagal ke stderr, exit 1. Butir (a) sampai (d) di atas masih terbuka.

Perbaikan: proxy yang menolak request (`402`/`429`) **tanpa** mematikan kredensial klien. Status kuota dihitung ulang per request, jadi rollover otomatis karena window bergeser sendiri. `enforce()` di `recap.py` diturunkan peran menjadi jalur darurat manual, bukan mekanisme utama.

### P0-5. Budget di-key berdasarkan `name`, bukan identitas stabil

Lokasi: `recap.py:172` — `budgets = {k: int(v) for k, v in (c["budgets"] or {}).items()}` lalu dicocokkan dengan `r["name"]`.

Nama bisa diubah, bisa dobel, dan — dari temuan operasional sebelumnya — endpoint `PUT /api/keys/{id}` di 9router sendiri tidak memperbarui `name`, sehingga nama dan key bisa berbeda selamanya. Ketika itu terjadi, `name not in budgets` bernilai benar dan enforcement **diam-diam tidak pernah jalan**. Kegagalan yang tidak berbunyi adalah bentuk kegagalan terburuk untuk sistem billing.

Perbaikan: primary key untuk budget adalah `apiKeys.key` atau ID stabil; nama hanya untuk tampilan. Tambahkan validasi start-up: kalau ada budget yang tidak match dengan key manapun, log `WARN` dan kirim notifikasi, jangan diam.

---

## 6. Temuan P1 — Harus Dibereskan Sebelum Skala

**P1-1. Coupling skema tanpa kontrak.** `server.py` dan `recap.py` query langsung `usageHistory`, `usageDaily`, `apiKeys`. Keduanya bergantung pada nama kolom yang tidak dijanjikan siapa pun (`promptTokens`, `completionTokens`, `status`, `dateKey`, `data`). Upgrade 9router yang mengganti satu kolom = dashboard 500 dan cron mati, tanpa alarm. Perbaikan: cek skema saat start (bandingkan `PRAGMA table_info` dengan daftar kolom wajib), gagal cepat dengan pesan jelas, plus health endpoint yang melaporkan versi skema yang terdeteksi.

**P1-2. Definisi hari tidak konsisten.** `server.py:37-39` memakai UTC midnight; `recap.py:122-123` dan `155-159` memakai local midnight lalu dikonversi ke UTC. Di WIB selisihnya sampai 7 jam, jadi dashboard dan enforcement menghitung "hari ini" sebagai periode yang berbeda. Untuk billing, satu definisi tunggal di config (`tz`, `window_anchor`), dipakai semua komponen.

**P1-3. `mask()` bocor untuk key pendek.** `server.py:26` — `return k if len(k) < 14 else ...`. Key yang lebih pendek dari 14 karakter tampil utuh. Walaupun key 9router saat ini 35 karakter, fungsi security yang punya jalur "kalau pendek, tampilkan apa adanya" adalah bug yang menunggu format key baru.

**P1-4. DoS murah.** `/api/data?d=99999` diterima tanpa validasi: `payload()` melakukan scan penuh tabel `usageHistory` dan membangun `days_list` sepanjang itu, per request, tanpa cache. Satu perulangan dari klien mana pun cukup untuk menghabiskan CPU. Perbaikan: clamp `d` ke rentang [1, 90], cache respons 30-60 detik, dan tolak parameter non-numerik dengan `400`.

**P1-5. Kredensial di file polos tanpa rotasi.** `wa.token` dibaca `open(TOKEN).read().strip()` tanpa memeriksa permission. `config.json` menyimpan chat id owner. Tidak ada mekanisme rotasi, tidak ada pemisahan kredensial per konsumen. Perbaikan: enforce `chmod 600` saat start (kalau permission lebih longgar, tolak jalan), dan dokumentasikan prosedur rotasi.

**P1-6. Kegagalan senyap di jalur operasional.** `cron.d-9rkeys` ada di repo, tetapi tidak ada unit systemd (`*.service` / `*.timer`) yang ikut ter-version, jadi jadwal dipasang ke crontab host: tidak ada `OnFailure=`, tidak ada restart policy, dan versi yang berjalan tidak bisa direview dari repo. Cron gagal kirim tidak memberi tahu siapa pun, dan tidak ada dead-man switch untuk kasus timer mati atau dashboard down. Perbaikan: unit systemd (`*.service` + `*.timer`) di repo, `OnFailure=` ke unit notifikasi, plus heartbeat harian yang **hanya** bunyi kalau tidak ada kabar.

**P1-7. Single-tenant di semua lapisan.** Satu `owner` chat, satu `alert_usd_per_day` global, satu dashboard. Multi-klien butuh: recipient per klien, limit per klien, dan pemisahan data sehingga klien A tidak bisa melihat baris klien B. Ini bukan penambahan fitur kecil; ini perubahan model data.

**P1-8. Tidak ada jejak audit perubahan status.** `enforce()` mengubah `isActive` tanpa menulis siapa, kapan, karena apa. Untuk sistem yang ujungnya uang, audit trail bukan opsional.

---

## 7. Temuan P2 — Kebersihan dan Ketahanan Jangka Panjang

- Format uang di pesan WA memakai pemisah ribuan gaya Inggris; untuk pembaca Indonesia, titik desimal lebih lazim. Kosmetik, tapi pada laporan billing kosmetik membingungkan.
- `page.html` dibaca ulang setiap request (`server.py:132`) — disengaja agar edit tanpa restart, konsekuensinya satu `open()` per request. Wajar untuk satu pengguna; jadikan cache pendek saat multi-klien.
- Tidak ada `Content-Security-Policy`. Karena halaman sepenuhnya inline tanpa resource eksternal, CSP ketat nyaris gratis.
- `ThreadingHTTPServer` tanpa batas thread; untuk satu sampai lima pengguna cukup, untuk banyak konsumen tidak.
- Tidak ada versi di payload API. Tambahkan `schema_version` sekarang, murah; menambahkannya setelah ada klien luar itu mahal.
- Nol test otomatis. `scripts/check-page.py` adalah satu-satunya penjaga, dan hanya untuk `page.html`. `recap.py` punya fungsi murni (`tok()`, `money()`, `flags()`) yang bisa diuji tanpa WA dan tanpa DB.

---

## 8. Target Arsitektur Production

Prinsip: **satu pintu, dua database, tiga lapisan.**

```
klien (sub-key per klien)
   |
   v
9rkeys-proxy :20129   <-- SATU-SATUNYA jalur ke model
   |  - auth: key -> plan (identitas stabil, bukan nama)
   |  - limiter: sliding window rpm/tpm, 429 + Retry-After
   |  - quota: cap biaya harian/bulanan, 402 sebelum overspend
   |  - meter: catat 1 baris per request, streaming utuh
   |  - audit: setiap penolakan punya alasan yang bisa dibaca
   v
9router :20128 (upstream, tanpa enforcement, dipakai apa adanya)
   |
   v
upstream model

9rkeys-control (dashboard + recap + enforce darurat)
   |  baca: DB milik proxy (sumber kebenaran billing)
   |  baca: DB 9router (opsional, untuk rekonsiliasi)
   v
WA bridge :3095 (notifikasi owner + klien)
```

Keputusan desain yang perlu disepakati Fai sebelum koding:

1. **Sumber kebenaran billing pindah ke database proxy.** DB 9router tetap dibaca, tetapi hanya untuk rekonsiliasi; kalau keduanya berbeda, proxy yang menang. Alasan: schema internal 9router bukan kontrak, dan kita butuh kolom yang tidak ada di sana (plan, alasan penolakan, latensi, ip).
2. **Klien tidak pernah memegang key 9router langsung.** Yang dipegang klien adalah kredensial proxy. Ini menghilangkan seluruh kelas masalah P0-1: tidak ada key berharga yang bisa dibaca dari dashboard, karena key upstream tidak pernah keluar dari host.
3. **Penolakan, bukan pemutusan.** Kuota habis = `402` dengan pesan yang bisa dibaca, bukan `isActive=0`. Klien bisa menambah kuota kapan saja tanpa intervensi manual owner.
4. **Deny by default.** Key tanpa plan yang sah ditolak. Key yang plan-nya salah ketik tidak boleh berubah menjadi "tanpa batas".

Pilihan teknis: proxy sebaiknya `aiohttp` atau `FastAPI + httpx` (streaming dan concurrency benar tanpa kerja manual). Kalau constraint "nol dependency" ingin dipertahankan, konsekuensinya proxy berbasis `asyncio` stdlib dengan penanganan streaming sendiri — bisa, tetapi makan waktu dan lebih rawan bug di kasus tepi (backpressure, client disconnect, chunked). Rekomendasi kami: **boleh menambah dependency untuk proxy, tetap nol dependency untuk dashboard.** Dua komponen itu punya profil risiko yang berbeda.

---

## 9. Kontrak Konfigurasi dan API

Config proxy (contoh bentuk, bukan final):

```json
{
  "listen": "100.122.130.119:20129",
  "upstream": "http://127.0.0.1:20128",
  "tz": "Asia/Jakarta",
  "window_anchor": "local_midnight",
  "db": "~/.config/9rkeys/usage.db",
  "default_plan": null,
  "plans": {
    "basic": { "rpm": 20, "tpm": 40000, "cost_day": 0.25, "cost_month": 5.0 },
    "pro":   { "rpm": 60, "tpm": 200000, "cost_day": 1.0, "cost_month": 20.0 }
  },
  "clients": [
    { "id": "klien-a", "key_hash": "<sha256>", "plan": "basic", "active": true }
  ]
}
```

Aturan yang mengikat: `default_plan` harus `null` (deny by default); key disimpan sebagai hash, bukan plaintext; perubahan config dibaca ulang tanpa restart tetapi divalidasi ulang (config buruk = tolak, jangan diam-diam longgar).

Endpoint dashboard yang disepakati:

- `GET /api/health` — publik, `{"ok":true}` saja.
- `GET /api/summary?d=<1..90>` — butuh bearer token; agregat global, tanpa key mentah.
- `GET /api/clients?d=...` — per klien: id, plan, pemakaian, sisa kuota, status. Tanpa key mentah, tanpa nama key mentah.
- `GET /api/client/<id>?d=...` — detail satu klien.
- `POST /api/client/<id>/plan` — ubah plan (butuh token admin, dicatat audit).

Semua respons: `schema_version`, `generated`, dan satuan yang eksplisit.

---

## 10. Roadmap Bertahap

**Fase 0 — Tutup lubang (target: 1-2 hari).**
Hapus `key` mentah dari payload; wajibkan bearer token; clamp `d` dan tambah cache; perbaiki `mask()` untuk semua panjang; satukan definisi window/tz; budget keyed by key; validasi skema saat start; audit log minimal untuk setiap perubahan `isActive`.
Kriteria terima: `curl` tanpa token → `401`; `curl /api/data?d=99999` → `400`; payload tidak mengandung string yang dimulai `sk-` dengan panjang lebih dari 12; `recap.py --enforce --dry` menolak jalan kalau ada budget yang tidak match.

**Fase 1 — Proxy enforcing (target: 3-5 hari).**
Baca ulang config, auth ke plan, limiter sliding window, quota biaya, meter ke DB sendiri, streaming utuh, `402`/`429` dengan pesan jelas. Klien dipindahkan ke kredensial proxy satu per satu.
Kriteria terima: dengan `rpm: 20`, request ke-21 dalam satu menit dibalas `429` dan ada `Retry-After`; melewati `cost_day` dibalas `402` dan otomatis pulih saat hari berganti; satu request streaming panjang tidak terpotong; DB meter memuat tepat satu baris per request.

**Fase 2 — Dashboard jadi konsol kontrol (target: 2-3 hari).**
Baca dari DB meter, tampilkan per klien: plan, pemakaian, proyeksi akhir bulan, status. Aksi: ubah plan, reset kuota (dengan audit), matikan klien (dengan alasan).
Kriteria terima: angka dashboard cocok dengan DB meter untuk tiga klien uji, selisih nol; setiap aksi tercatat di audit dengan pelaku dan waktu.

**Fase 3 — Operasional matang (target: 1-2 hari).**
Unit systemd untuk proxy dan recap di repo; `OnFailure=` notifikasi; heartbeat yang hanya bunyi saat tidak ada kabar; rotasi kredensial terdokumentasi; backup DB meter harian; rekonsiliasi otomatis proxy lawan 9router (laporan selisih, bukan auto-koreksi).
Kriteria terima: mematikan proxy menghasilkan notifikasi dalam satu siklus heartbeat; restore dari backup diuji sekali dan berhasil.

---

## 11. Matriks Uji Minimum

- Auth: tanpa token → `401`; token salah → `401`; token benar → `200`; `health` tanpa token → `200`.
- Kebocoran: regex `sk-[A-Za-z0-9]{12,}` pada seluruh body respons harus nol hasil, termasuk di pesan WA dan log.
- Rate limit: 25 request beruntun pada plan `rpm: 20` → 20 sukses, 5 `429`, semuanya punya `Retry-After`.
- Quota harian: pemakaian melampaui `cost_day` → `402`; setelah pergantian hari menurut `tz` → `200` tanpa intervensi.
- Quota bulanan: sama, dengan window bulan.
- Streaming: respons panjang (di atas 200 KB) diteruskan utuh, byte-per-byte, tidak dipotong.
- Kegagalan upstream: upstream `500` → klien menerima `502` dengan pesan jelas, meter mencatat error, quota tidak terpotong.
- Rekonsiliasi: sengaja hapus satu baris meter, jalankan rekonsiliasi, laporan selisih muncul, tidak ada auto-koreksi diam-diam.
- Config buruk: `default_plan` diisi `"unlimited"` → proxy menolak start dengan pesan eksplisit.
- Dashboard: dengan 3 klien dan 90 hari data, `/api/summary` di bawah 300 ms (diukur, bukan dikira).

---

## 12. Runbook Operasional

- **Deploy proxy:** config divalidasi dulu (`--check`), lalu restart unit, lalu `health` harus `200` dalam 5 detik, lalu satu request uji dengan key klien kanari. Kalau salah satu gagal, rollback ke unit sebelumnya.
- **Rotasi kredensial klien:** buat key baru → aktifkan paralel → beri tahu klien → cabut key lama setelah konfirmasi. Jangan pernah mencabut sebelum klien memegang yang baru.
- **Insiden overspend:** hentikan dengan plan `rpm: 0` untuk klien tersebut (bukan mematikan seluruh proxy), ambil snapshot DB meter, hitung kerugian, laporkan sebelum melakukan koreksi apa pun.
- **Upgrade 9router:** jalankan pemeriksaan skema lebih dulu; kalau ada kolom hilang, tetap di versi lama sampai adapter disesuaikan. Inilah alasan Fase 1 memindahkan sumber kebenaran billing keluar dari DB 9router.
- **Rollback:** setiap fase harus bisa dibalik tanpa kehilangan data meter. Data meter adalah buku besar; perlakuan terhadapnya sama dengan data keuangan.

---

## 13. Kaitan dengan Rencana Komersial

9R Keys akan dipakai untuk menjual akses model secara bulanan (paket kecil, satu model, satu combo per klien). Pemetaan yang kami sarankan, dan yang membuat sistem ini "matang" secara ekonomi:

- Satu klien = satu baris di `clients`, satu kredensial proxy, satu plan, satu combo 9router.
- Kuota dijual sebagai **cap biaya**, bukan cap request, karena biaya per request berubah menurut panjang konteks. Jual yang bisa dihitung, batasi yang tidak bisa diprediksi.
- Sub-key upstream dibuat satu per klien supaya pencabutan bersifat bedah, bukan bedah jantung. Konsekuensinya jumlah key di 9router bertambah seiring jumlah klien — itu wajar, dan justru memudahkan isolasi.
- Notifikasi ke klien bersifat event-driven: 80 persen kuota, kuota habis, kuota pulih. Tanpa digest harian yang berisik. Pola ini sudah benar di `--alerts`; yang perlu ditambah hanya penerima per klien.
- Fair use wajib tertulis di halaman klien: plan `rpm` bukan jaminan kapasitas upstream, karena upstream sendiri bisa lambat.

---

## 14. Risk Register

- **Klaim "tidak ada kolom budget di 9router"** — benar dan terverifikasi dari schema; mitigasi: enforcement di proxy (Fase 1). Pemilik risiko: Fai.
- **Key yang sudah ada mungkin sudah terekspos** — belum diverifikasi; mitigasi: kalau ada pihak selain owner pernah membuka `:9210` sebelum P0-1 ditutup, rotasi semua key adalah satu-satunya jawaban jujur.
- **Proxy menjadi single point of failure** — mitigasi: unit systemd dengan `Restart=always`, health check, dan prosedur rollback ke jalur langsung (dengan risiko overspend diterima sadar, bukan kebetulan).
- **Ketergantungan pada satu upstream** — di luar lingkup laporan ini, tetapi relevan: kalau model utama mati, plan yang dijual tetap ditagih. Sediakan mekanisme kredit manual.
- **Beban operasional manusia** — setiap klien baru butuh satu key upstream, satu baris config, satu combo. Kalau klien lewat 20, proses ini perlu otomasi; tandai sebagai risiko yang membesar seiring waktu, bukan bug hari ini.

---

## 15. Lampiran A — Checklist P0

- [ ] Field `key` mentah dihapus dari `/api/data`, diganti identifier stabil + `masked`.
- [ ] Bearer token wajib di semua endpoint kecuali `health`.
- [ ] `d` di-clamp [1, 90], non-numerik ditolak, respons di-cache.
- [ ] `mask()` aman untuk semua panjang key.
- [ ] Satu definisi tz/window dipakai dashboard dan enforcement.
- [ ] Budget keyed by `key`, bukan `name`, plus WARN kalau ada budget tanpa match.
- [ ] Validasi skema DB saat start, gagal cepat dengan pesan jelas.
- [ ] Audit log untuk setiap perubahan `isActive` atau plan.
- [ ] Rotasi key jika ada indikasi pernah ada konsumen lain di `:9210`.

## 16. Lampiran B — Perintah Verifikasi

```bash
# 1. auth harus menolak
curl -s -o /dev/null -w '%{http_code}\n' http://<host>:9210/api/data?d=1        # harap 401
curl -s -H 'Authorization: Bearer <token>' http://<host>:9210/api/data?d=1 | \
  grep -oE 'sk-[A-Za-z0-9]{12,}' | head                                     # harap kosong

# 2. input harus di-clamp
curl -s -o /dev/null -w '%{http_code}\n' 'http://<host>:9210/api/data?d=99999'  # harap 400

# 3. budget harus match key, bukan nama
python3 ~/.config/9rkeys/recap.py --enforce --dry                            # harap WARN kalau ada mismatch

# 4. skema harus dikenali
python3 -c "import sqlite3;c=sqlite3.connect('file:'+__import__('os').path.expanduser('~/.9router/db/data.sqlite')+'?mode=ro',uri=True);print([r[1] for r in c.execute('pragma table_info(usageHistory)')])"
```

## 17. Lampiran C — Yang Belum Diverifikasi

Ditulis terbuka supaya tidak ada yang mengira lebih dari yang benar-benar diperiksa:

- Apakah ada konsumen lain di port `:9210` selain owner, sejak kapan, dan apakah pernah membaca payload. Hanya Fai yang bisa menjawab. (Sebagian terjawab: DB 9router memuat key klien nyata — `Hermes`, `Fai Limit Habis`, `teman-40k` — jadi sistem ini sudah dipakai lebih dari satu orang. Siapa yang membaca `:9210` tetap belum terjawab.)
- Perilaku proxy di bawah beban nyata (concurrency, latensi tambahan, memori). Dibutuhkan pengujian, bukan perkiraan.
- Apakah `usageDaily` diisi 9router secara andal setiap hari. Kalau ada hari yang bolong, dashboard akan menampilkan nol tanpa alarm.
- Konfigurasi firewall dan unit systemd di host.
- Apakah plan berbayar pertama akan dijalankan dengan model tunggal (`deepseek-v4.1-flash`) atau multi-model. Ini mempengaruhi rancangan limiter (per model atau global).
- Apakah 9router mematuhi `isActive=0` tanpa restart proses. Uji di Lampiran D membuktikan kolomnya berubah, bukan bahwa 9router langsung berhenti melayani key itu.

---

## 18. Lampiran D — Hasil Uji Dinamis 11 Des 2026

Semua yang di bawah ini dijalankan, bukan dibaca. Yang tidak bisa dijalankan disebut apa adanya.

### D.1 Sitasi baris diverifikasi ulang terhadap kode

- `server.py:25-26` → `def mask(k): return k if len(k) < 14 else f"{k[:6]}...{k[-4:]}"`. Cocok dengan klaim P1-3.
- `server.py:7-8` → komentar ponytail: `stdlib http.server, no auth — bound to the Tailscale IP only, so the tailnet is the perimeter`. Cocok dengan klaim P0-2.
- `server.py:95` → `out.append(dict(key=k, masked=mask(k), **m, **u, ...))`. Cocok dengan klaim P0-1: nilai asli dikirim, `mask()` hanya untuk field `masked`.
- `recap.py:172` → `budgets = {k: int(v) for k, v in (c["budgets"] or {}).items()}`, lalu dicocokkan dengan `r["name"]` di baris 183-184. Cocok dengan klaim P0-5.
- `recap.py:191` → `d.execute("update apiKeys set isActive=0 where key=?", (r["key"],))`, di-commit baris 193, baru setelah itu `send()` dipanggil di baris 224 (versi 1.0). Inilah dasar temuan D.3.
- Ukuran file: `server.py` 153 baris, `recap.py` 230 baris — sama dengan yang tertulis di bagian 0.

### D.2 Jalur baca dan dry-run benar-benar dijalankan

- `NINE_ROUTER_DB=<path 9router lokal> python recap.py --enforce --dry` → keluaran `9router quota enforce · month · Hermes 75M / 0 tok`, exit 0. Artinya kode `--enforce` yang dikirim di commit `8117c4f` memang jalan, dan key `Hermes` sudah memakai 75 juta token di window berjalan.
- Tanpa `NINE_ROUTER_DB`, jalur default `~/.9router/db/data.sqlite` tidak ada di mesin ini → `sqlite3.OperationalError: unable to open database file`. Bukan bug (host produksi memang punya path itu), tetapi artinya laporan ini tidak pernah menjalankan kode terhadap DB produksi; semua uji DB memakai salinan.

### D.3 Cacat baru: notifikasi dikirim setelah flip di-commit

Urutan di v1.0: `enforce()` commit `isActive=0` (baris 193) → `send()` dipanggil (baris 224). Kalau `wa.token` tidak ada atau bridge `:3095` mati, program crash **setelah** key mati.

Bukti: `python recap.py --enforce` tanpa `wa.token` → `FileNotFoundError: ...wa.token`, dan pada saat yang sama `select name,isActive from apiKeys where name='Hermes'` sudah mengembalikan `('Hermes', 0)`. Kerugian berbalik: klien kehilangan akses tanpa ada yang diberi tahu, dan satu-satunya jejak adalah traceback di log cron.

Status: **ditambal** di branch `fix/enforce-notify-and-help`, commit `d668030`, `recap.py` +19 -2. Fungsi baru `deliver()` mencetak ringkasan ke stdout, menulis alasan gagal ke stderr, dan keluar dengan kode 1 — flip tidak di-rollback, tetapi tidak lagi disembunyikan.

### D.4 Cacat baru: `--help` menjalankan digest lalu crash

`python recap.py --help` di v1.0 tidak menampilkan bantuan: ia jatuh ke `digest()` dan mati dengan `sqlite3.OperationalError: unable to open database file`. Pembaca baru akan menyimpulkan programnya rusak padahal hanya salah pakai.

Status: **ditambal** di commit yang sama — `--help` / `-h` mencetak docstring usage dan exit 0.

### D.5 Matriks uji jalur `--enforce` setelah perbaikan

Semua uji memakai salinan DB (`sqlite3` backup API), bridge palsu di `127.0.0.1:3095`.

- Bridge mati, non-dry → `warning: key sudah dimatikan, tapi notifikasi gagal: <urlopen error ... actively refused>`, ringkasan tetap tercetak, exit 1, `isActive=0` pada salinan.
- Bridge hidup (mock HTTP 200 `ok`), non-dry → `200 ok`, exit 0, `isActive=0` pada salinan.
- `--enforce --dry` → `isActive` tetap 1, tidak ada penulisan.
- `--help` → exit 0, usage tercetak.
- DB 9router asli setelah semua uji → `('Hermes', 1)`, tidak tersentuh.

### D.6 Klien nyata sudah ada

Isi `apiKeys` di DB 9router: `Hermes`, `Fai Limit Habis`, `teman-40k` — semuanya `isActive=1` saat diperiksa. Hipotesis lama "9R Keys cuma dipakai untuk key probe" gugur. Konsekuensi: enforcement ini sudah menyentuh uang orang lain, bukan latihan.

Sisi lain yang perlu dicatat: key bernama `Fai Limit Habis` masih aktif, jadi mekanisme enforcement yang ada sekarang belum pernah benar-benar mematikan klien di produksi. Data ini juga menunjukkan penamaan key dipakai sebagai mekanisme kontrol oleh manusia — persis pola rapuh yang dikritik di P0-5.

### D.7 Yang tetap tidak bisa diuji dari sini

- Apakah 9router mematuhi `isActive=0` tanpa restart. Yang terbukti hanya kolomnya berubah.
- Perilaku di bawah beban nyata, karena belum ada proxy dan belum ada trafik.
- Isi host `celery`: unit systemd, firewall, permission `wa.token`, rotasi key. Semua butuh akses host yang tidak dimiliki node ini (port 22 menolak koneksi saat diuji).
- Siapa yang pernah membuka `:9210`. Hanya log host yang bisa menjawab.

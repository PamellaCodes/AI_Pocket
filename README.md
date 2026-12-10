# AI Pocket

Asisten suara saku berbasis **ESP32-C6**. Tekan tombol, bicara dalam bahasa Indonesia, dan alat menjawab lewat speaker sambil menampilkan wajah animasi di OLED. Jadwal yang dibuat lewat suara muncul di aplikasi pendamping (PWA).

## Fitur

- Tanya jawab lewat suara dalam bahasa Indonesia, dengan pencarian web untuk informasi terkini (cuaca, berita, harga).
- Tambah, tanyakan, dan hapus jadwal lewat suara.
- Pengingat otomatis dibunyikan oleh alat pada waktunya.
- Wajah animasi di OLED: diam, mendengar, berpikir, bicara, senang, dan error.
- Aplikasi web (Home, Calendar, History, Settings) yang bisa dipasang di HP.
- Pengaturan Wi-Fi lewat portal di alat, menyimpan sampai 5 jaringan.
- Server berjalan di cloud (Railway), jadi cukup bermodal hotspot HP.

## Cara kerja

```
 AI Pocket (ESP32-C6)          Server (Flask di Railway)           Aplikasi (PWA)
 ┌──────────────────┐  HTTPS   ┌──────────────────────────┐  HTTPS  ┌──────────────┐
 │ Tombol, mikrofon │ ───────► │ Suara → teks (OpenAI)    │ ◄─────► │ Jadwal       │
 │ Speaker, OLED    │ ◄─────── │ Pahami perintah / jawab  │         │ Riwayat      │
 └──────────────────┘   audio  │ Teks → suara (12 kHz)    │         │ Status alat  │
                               │ SQLite + penjadwal       │         └──────────────┘
                               └──────────────────────────┘
```

1. Alat merekam suara (maksimal 4 detik, berhenti setelah hening 0,7 detik).
2. Rekaman WAV dikirim ke `POST /api/voice`.
3. Server mengubahnya menjadi teks, menentukan maksudnya (jadwal atau pertanyaan), lalu membuat jawaban suara.
4. Alat memutar jawaban sambil mengunduhnya.
5. Setiap 20 detik alat mengecek apakah ada pengingat yang harus dibunyikan.

Setiap pertanyaan diproses sendiri-sendiri; alat tidak mengingat percakapan sebelumnya.

## Perangkat keras

| Komponen | Keterangan |
|---|---|
| Papan | ESP32-C6 |
| Layar | OLED SSD1306 128×64 (I2C) |
| Mikrofon | Mikrofon I2S |
| Speaker | Amplifier I2S + speaker |
| Tombol | Push button ke GND |
| Daya | LiPo 103450, modul power bank 5 V USB-C, saklar rocker KCD11 |

### Sambungan pin (ESP32-C6)

| Bagian | Pin |
|---|---|
| Tombol | 14 |
| OLED SCL / SDA | 18 / 19 |
| Mikrofon WS / SCK / SD | 21 / 22 / 20 |
| Speaker LRCK / BCLK / DIN | 4 / 5 / 3 |

## Struktur proyek

| File | Isi |
|---|---|
| `app.py` | Server Flask: suara, jadwal, pengingat, API aplikasi |
| `audio_utils.py` | Mengecilkan audio balasan ke 12 kHz |
| `webapp/` | Aplikasi pendamping (PWA) |
| `requirements.txt` | Dependensi Python |
| `Procfile`, `.python-version` | Konfigurasi deploy |
| `make-cloud-bundle.sh` | Menyiapkan folder `cloud-bundle/` untuk deploy |
| `PANDUAN_CLOUD_RAILWAY.md` | Panduan lengkap pindah ke Railway |

Firmware alat (`newAI_Pocket_Debug.ino`) disimpan di folder sketch Arduino, di luar repositori ini.

## Variabel lingkungan

| Nama | Wajib | Keterangan |
|---|---|---|
| `OPENAI_API_KEY` | Ya | Kunci API OpenAI |
| `AI_POCKET_DEVICE_TOKEN` | Ya | Kata sandi untuk alat |
| `AI_POCKET_APP_TOKEN` | Ya | Kata sandi untuk aplikasi |
| `AI_POCKET_TIMEZONE` | Tidak | Bawaan `Asia/Jakarta` |
| `AI_POCKET_CLOUD` | Cloud | Isi `1` di Railway |
| `AI_POCKET_DB_PATH` | Cloud | Isi `/data/reminders.db` di Railway |
| `AI_POCKET_AUDIO_DIR` | Tidak | Folder audio sementara |
| `AI_POCKET_SAVE_INPUT` | Tidak | Isi `1` untuk menyimpan rekaman saat debugging |

Gunakan token yang panjang (minimal 16 karakter) dan berbeda antara alat dan aplikasi. Jangan pernah mengunggah `.env` atau file berisi token ke Git.

## Menjalankan di laptop

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Buat file `.env` berisi minimal `OPENAI_API_KEY`, `AI_POCKET_DEVICE_TOKEN`, dan `AI_POCKET_APP_TOKEN`, lalu:

```bash
python app.py
```

Server dan aplikasi tersedia di `http://localhost:5000`.

## Deploy ke Railway

1. Buat project di Railway, lalu pasang **Volume** dengan mount path `/data`.
2. Isi variabel lingkungan di tab **Variables**.
3. Kirim kode:

```bash
./make-cloud-bundle.sh
cd cloud-bundle
railway link
railway up
```

4. Buat domain publik di **Settings → Networking** (port 8080).

Mengubah variabel cukup lewat dashboard. `railway up` hanya diperlukan setelah kode berubah.

## Menyiapkan alat

1. Di Arduino IDE, pasang dukungan **esp32** serta library **Adafruit SSD1306** dan **Adafruit GFX**.
2. Pilih board **ESP32C6 Dev Module**, lalu upload firmware.
3. Saat alat menyala, tekan tombol, lalu pilih **Setup WiFi baru**.
4. Sambungkan HP ke Wi-Fi **AI-Pocket-Setup** dan isi:
   - nama dan password hotspot (2,4 GHz),
   - alamat server, misalnya `https://nama-proyek.up.railway.app`,
   - token perangkat.
5. Simpan. Alat akan restart dan tersambung.

Menu saat boot juga bisa dipakai untuk memilih jaringan tersimpan atau menghapus semuanya.

## Menyiapkan aplikasi

Buka alamat server di browser HP, masukkan token aplikasi saat diminta, lalu pilih "Tambahkan ke layar utama". Untuk mengganti token, pakai **Sign out** di Settings.

## Contoh perintah suara

- "Tambahkan jadwal tanggal 19 Desember jam 9 malam untuk review project proposal."
- "Apa jadwal tanggal 19 Desember?"
- "Hapus jadwal tanggal 19 Desember review project proposal."
- "Bagaimana cuaca hari ini di Jakarta?"

Penghapusan hanya dilakukan jika tepat satu jadwal yang cocok.

## API

| Endpoint | Pemakai | Fungsi |
|---|---|---|
| `GET /health` | Siapa saja | Cek server hidup |
| `POST /api/voice` | Alat | Kirim rekaman, terima jawaban audio |
| `GET /api/reminders/<device_id>` | Alat | Ambil pengingat yang siap |
| `GET /api/app/status` | Aplikasi | Status alat dan jadwal terdekat |
| `GET, POST /api/app/reminders` | Aplikasi | Lihat dan tambah jadwal |
| `DELETE /api/app/reminders/<id>` | Aplikasi | Hapus jadwal |
| `GET, DELETE /api/app/history` | Aplikasi | Lihat dan hapus riwayat |

Alat mengirim header `X-Device-Token`. Aplikasi mengirim `Authorization: Bearer <token>`.

## Pemecahan masalah

Buka Serial Monitor (115200) untuk melihat baris `[SETELAN]`, `[CEK]`, dan `[KIRIM]`.

| Gejala | Kemungkinan penyebab |
|---|---|
| `connection refused` | Alamat server salah atau server mati |
| `send payload failed` | Alamat server mengandung tambahan seperti `?fbclid=…`, atau server menolak di tengah pengiriman |
| HTTP 401 | Token perangkat tidak sama dengan di server |
| Aplikasi menampilkan Offline | Alat tidak menghubungi server lebih dari 45 detik |
| Jadwal hilang setelah deploy | Volume `/data` belum dipasang |

## Keterbatasan

- Membutuhkan koneksi internet.
- Jawaban memerlukan beberapa detik.
- Akurasi menurun di tempat bising.
- Firmware belum memverifikasi sertifikat TLS server (`setInsecure()`), sehingga belum aman untuk jaringan yang tidak tepercaya.

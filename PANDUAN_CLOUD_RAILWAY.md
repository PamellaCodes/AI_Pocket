# Pindah server AI Pocket ke Railway

Tampilan dan harga Railway bisa berubah. Kalau ada langkah yang beda, ikuti petunjuk di layar
dan cek harga terbaru di railway.com.

## Persiapan (sudah dikerjakan)
- `cloud-bundle/` berisi hanya file yang dibutuhkan server (tanpa `.env`, database, atau rekaman).
  Buat ulang kapan saja dengan `./make-cloud-bundle.sh`.
- `cloud-variables.txt` berisi variabel untuk Railway beserta **token baru** (rahasia).

## Langkah 1: isi kunci OpenAI
1. Buka `cloud-variables.txt` di VS Code.
2. Ganti `TEMPEL_DARI_FILE_.env_ANDA` dengan nilai `OPENAI_API_KEY` dari file `.env`.
3. Jangan kirim file ini ke siapa pun.

## Langkah 2: akun dan CLI Railway
1. Daftar di https://railway.com dan pilih paket berbayar kecil (Hobby).
2. Di Terminal:
   ```bash
   brew install railway
   ```
   ```bash
   railway login
   ```

## Langkah 3: buat proyek
```bash
cd "/Users/pamellazahara/Documents/AI_Pocket_New _Debug/cloud-bundle"
```
```bash
railway init
```
Beri nama proyek, misalnya `ai-pocket`.

## Langkah 4: variabel, volume, lalu deploy
1. Di dashboard Railway, buka proyek, lalu service-nya (buat service kosong bila belum ada).
2. **Variables → Raw Editor**: tempel seluruh isi `cloud-variables.txt`, lalu simpan.
3. **Volume**: tambahkan volume dengan **Mount path `/data`** (untuk database).
4. Deploy dari Terminal:
   ```bash
   railway up
   ```
5. **Settings → Networking → Generate Domain**. Catat alamat `https://....up.railway.app`.

## Langkah 5: cek
Buka `https://ALAMAT-ANDA/health`. Harus tampil `ok`.

## Langkah 6: sambungkan alat dan aplikasi
- **Alat:** restart, tekan tombol saat "pilih WiFi", pilih **Setup WiFi baru**, lalu isi
  **Alamat server** dengan alamat Railway dan **Token perangkat** dengan `AI_POCKET_DEVICE_TOKEN`
  dari `cloud-variables.txt`.
- **Aplikasi:** buka alamat Railway di Chrome, masukkan `AI_POCKET_APP_TOKEN`, lalu pasang
  ulang ke layar utama.

## Langkah 7: matikan yang lama (setelah semuanya jalan)
```bash
/Applications/Tailscale.app/Contents/MacOS/Tailscale funnel --https=443 off
```
Lalu hentikan server di laptop.

## Catatan
- Data tes di laptop tidak ikut dipindah; server cloud mulai kosong.
- Database ada di volume `/data`, jadi tetap ada saat server di-deploy ulang.
- Hanya satu worker yang boleh jalan (sudah diatur di `Procfile`), karena penjadwal pengingat
  berjalan di dalam proses server.
- Update kode: jalankan `./make-cloud-bundle.sh`, masuk ke `cloud-bundle/`, lalu `railway up`.

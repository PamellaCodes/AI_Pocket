import json
import os
import re
import sqlite3
import tempfile
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from apscheduler.jobstores.base import JobLookupError
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv
from flask import (
    Flask, Response, abort, jsonify, request, send_file, send_from_directory
)
from openai import OpenAI

from audio_utils import downsample_wav_to_12k

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
# Keep runtime audio local: cloud-backed Documents files can block on open().
AUDIO_DIR = Path(os.getenv(
    "AI_POCKET_AUDIO_DIR",
    str(Path.home() / "Library" / "Caches" / "PocketAI" / "generated_audio"),
)).expanduser()
AUDIO_DIR.mkdir(parents=True, exist_ok=True)

# Di cloud, arahkan ke volume permanen (mis. /data/reminders.db).
DB_PATH = Path(os.getenv("AI_POCKET_DB_PATH", str(BASE_DIR / "reminders.db"))).expanduser()
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
# Salinan rekaman suara hanya disimpan jika diminta (privasi dan hemat disk).
SAVE_INPUT_AUDIO = os.getenv("AI_POCKET_SAVE_INPUT", "0") == "1"
# File audio hasil/sementara yang lebih lama dari ini dihapus otomatis.
AUDIO_MAX_AGE_SECONDS = 6 * 3600
TZ = ZoneInfo(os.getenv("AI_POCKET_TIMEZONE", "Asia/Jakarta"))
DEVICE_TOKEN = os.getenv("AI_POCKET_DEVICE_TOKEN", "pocket-123")
# Token terpisah untuk aplikasi (webapp). Tanpa nilai ini, API aplikasi ditolak.
APP_TOKEN = os.getenv("AI_POCKET_APP_TOKEN", "")
WEB_DIR = BASE_DIR / "webapp"
# Perangkat dianggap terhubung jika terakhir kontak kurang dari ini (polling 15 dtk).
ONLINE_WINDOW_SECONDS = 45

app = Flask(__name__, static_folder=str(WEB_DIR), static_url_path="")
client = OpenAI()
scheduler = BackgroundScheduler(timezone=TZ)


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reminders (
                id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL,
                due_at TEXT NOT NULL,
                message TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                audio_path TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL,
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                created_at TEXT NOT NULL,
                favorite INTEGER NOT NULL DEFAULT 0
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS device_status (
                device_id TEXT PRIMARY KEY,
                last_seen TEXT NOT NULL,
                ip TEXT
            )
        """)


def touch_device(device_id):
    with db() as conn:
        conn.execute(
            """
            INSERT INTO device_status (device_id, last_seen, ip)
            VALUES (?, ?, ?)
            ON CONFLICT(device_id) DO UPDATE
            SET last_seen = excluded.last_seen, ip = excluded.ip
            """,
            (device_id, datetime.now(TZ).isoformat(), request.remote_addr)
        )


def save_conversation(device_id, question, answer):
    with db() as conn:
        conn.execute(
            """
            INSERT INTO conversations (id, device_id, question, answer, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                uuid.uuid4().hex,
                device_id,
                question,
                answer,
                datetime.now(TZ).isoformat()
            )
        )


def require_app_token():
    if not APP_TOKEN:
        abort(503, description="AI_POCKET_APP_TOKEN belum diatur di .env")

    auth = request.headers.get("Authorization", "")

    if auth != f"Bearer {APP_TOKEN}":
        abort(401)


def require_device_token():
    if DEVICE_TOKEN:
        token_dari_esp = request.headers.get("X-Device-Token")

        if token_dari_esp != DEVICE_TOKEN:
            abort(401)


def prune_audio_dir():
    """Hapus file audio lama supaya disk tidak penuh."""
    cutoff = datetime.now().timestamp() - AUDIO_MAX_AGE_SECONDS

    try:
        for f in AUDIO_DIR.glob("*.wav"):
            if f.stat().st_mtime < cutoff:
                f.unlink(missing_ok=True)
    except OSError as exc:
        app.logger.warning("Gagal membersihkan audio lama: %s", exc)


def speak_to_wav(text, output_path):
    with client.audio.speech.with_streaming_response.create(
        model="gpt-4o-mini-tts",
        voice="coral",
        input=text[:700],
        instructions="Bicara dalam Bahasa Indonesia dengan tempo cepat, jelas, dan natural.",
        response_format="wav",
    ) as response:
        response.stream_to_file(output_path)

    # Perkecil ke 12 kHz agar muat di jalur hotspot ke ESP32 (lihat audio_utils.py).
    try:
        downsample_wav_to_12k(Path(output_path))
    except (ValueError, OSError) as exc:
        app.logger.warning("Gagal mengecilkan audio, dikirim apa adanya: %s", exc)


def transcribe(wav_path):
    with open(wav_path, "rb") as audio:
        result = client.audio.transcriptions.create(
            model="gpt-4o-mini-transcribe",
            file=audio,
            language="id",
        )

    return result.text.strip()


BULAN_ID = [
    "Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli",
    "Agustus", "September", "Oktober", "November", "Desember",
]
HARI_ID = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
DEFAULT_EVENT_HOUR = 9


def format_tanggal_id(dt):
    return f"{HARI_ID[dt.weekday()]}, {dt.day} {BULAN_ID[dt.month - 1]} {dt.year}"


def build_reminder(data, now=None):
    """Ubah keluaran model menjadi data pengingat, atau None bila tidak valid."""
    now = now or datetime.now(TZ)

    if not data.get("is_reminder") or not data.get("due_at"):
        return None

    try:
        waktu = datetime.fromisoformat(data["due_at"])
    except ValueError:
        return None

    if waktu.tzinfo is None:
        waktu = waktu.replace(tzinfo=TZ)

    has_time = bool(data.get("has_time"))

    if not has_time:
        waktu = waktu.replace(hour=DEFAULT_EVENT_HOUR, minute=0, second=0, microsecond=0)

    if waktu <= now:
        return None

    message = (data.get("message") or "").strip()
    if not message:
        return None

    return {"due_at": waktu, "message": message, "has_time": has_time}


def build_query(data):
    """Kembalikan (tanggal_awal, tanggal_akhir) bila model mengenali pertanyaan jadwal."""
    if not data.get("is_query"):
        return None

    try:
        start = date.fromisoformat(data["query_start"])
        end = date.fromisoformat(data.get("query_end") or data["query_start"])
    except (TypeError, ValueError):
        return None

    if end < start:
        start, end = end, start

    if (end - start).days > 31:
        end = start + timedelta(days=31)

    return start, end


def _label_tanggal(d, today):
    nama = f"{d.day} {BULAN_ID[d.month - 1]}"
    if d == today:
        return f"hari ini, {nama}"
    if d == today + timedelta(days=1):
        return f"besok, {nama}"
    return nama


def describe_schedule(device_id, start, end, now=None):
    """Susun jawaban lisan dari jadwal yang sama dengan yang tampil di kalender aplikasi."""
    now = now or datetime.now(TZ)
    today = now.date()

    with db() as conn:
        rows = conn.execute(
            "SELECT due_at, message, status FROM reminders WHERE device_id = ? ORDER BY due_at",
            (device_id,),
        ).fetchall()

    items = []
    for row in rows:
        due = datetime.fromisoformat(row["due_at"]).astimezone(TZ)
        if start <= due.date() <= end:
            items.append((due, row["message"], row["status"]))

    if start == end:
        kapan = _label_tanggal(start, today)
    else:
        kapan = f"{_label_tanggal(start, today)} sampai {_label_tanggal(end, today)}"

    if not items:
        return f"Tidak ada jadwal untuk {kapan}."

    batas = 5
    potongan = []
    for due, message, status in items[:batas]:
        waktu = due.strftime("%H.%M")
        prefix = f"{due.day} {BULAN_ID[due.month - 1]} " if start != end else ""
        selesai = ", sudah selesai" if status == "completed" else ""
        potongan.append(f"{prefix}pukul {waktu}, {message}{selesai}")

    jawaban = f"Untuk {kapan} ada {len(items)} jadwal. " + ". ".join(potongan) + "."
    if len(items) > batas:
        jawaban += f" Dan {len(items) - batas} jadwal lainnya."

    return jawaban


def build_delete_target(data, today=None):
    """Tanggal sasaran (opsional) dan kata kunci untuk perintah hapus jadwal."""
    today = today or datetime.now(TZ).date()

    start = end = None
    try:
        if data.get("query_start"):
            start = date.fromisoformat(data["query_start"])
            end = date.fromisoformat(data.get("query_end") or data["query_start"])
    except ValueError:
        start = end = None

    if start is not None and end < start:
        start, end = end, start

    keyword = (data.get("delete_keyword") or "").strip() or None

    return {"start": start, "end": end, "keyword": keyword, "today": today}


def _tokens(text):
    return [t for t in re.findall(r"\w+", text.lower()) if len(t) >= 3]


def keyword_matches(keyword, message):
    """Cocok bila kata kunci ada di pesan (atau sebaliknya), atau >= 60% kata kunci muncul."""
    k, m = keyword.lower().strip(), message.lower().strip()
    if not k:
        return True
    if k in m or m in k:
        return True

    k_tokens = _tokens(k)
    if not k_tokens:
        return False

    m_tokens = set(_tokens(m))
    hit = sum(1 for t in k_tokens if t in m_tokens)
    return hit / len(k_tokens) >= 0.6


def delete_schedule(device_id, start, end, keyword, today=None, now=None):
    """Hapus jadwal lewat suara. Hanya menghapus bila TEPAT SATU jadwal cocok."""
    now = now or datetime.now(TZ)
    today = today or now.date()

    if start is None and not keyword:
        return "Sebutkan tanggal atau nama jadwal yang ingin dihapus."

    if start is None:
        start, end = today, today + timedelta(days=365)

    with db() as conn:
        rows = conn.execute(
            "SELECT id, due_at, message, audio_path FROM reminders WHERE device_id = ? ORDER BY due_at",
            (device_id,),
        ).fetchall()

    matches = []
    for row in rows:
        due = datetime.fromisoformat(row["due_at"]).astimezone(TZ)
        if start <= due.date() <= end and (not keyword or keyword_matches(keyword, row["message"])):
            matches.append((row, due))

    if start == end:
        kapan = _label_tanggal(start, today)
    else:
        kapan = "rentang itu"

    if not matches:
        if keyword:
            return f"Tidak ada jadwal {keyword} yang ditemukan untuk dihapus."
        return f"Tidak ada jadwal untuk {kapan}."

    if len(matches) > 1:
        nama = ", ".join(r["message"] for r, _ in matches[:3])
        return (
            f"Ada {len(matches)} jadwal yang cocok: {nama}. "
            "Sebutkan nama jadwal dan tanggalnya dengan lebih jelas supaya tidak salah hapus."
        )

    row, due = matches[0]

    with db() as conn:
        conn.execute("DELETE FROM reminders WHERE id = ?", (row["id"],))

    remove_reminder_job(row["id"])

    if row["audio_path"]:
        Path(row["audio_path"]).unlink(missing_ok=True)

    return f"Jadwal {row['message']} pada {due.day} {BULAN_ID[due.month - 1]} sudah dihapus."


def parse_command(text):
    """Kenali perintah suara. Mengembalikan:
    {"type": "reminder", "reminder": {...}}  -> tambah jadwal
    {"type": "query", "start": date, "end": date} -> tanya jadwal yang sudah ada
    None -> pertanyaan biasa
    """
    waktu_sekarang = datetime.now(TZ).isoformat()

    response = client.responses.create(
        model="gpt-4o-mini",
        input=(
            f"Waktu sekarang: {waktu_sekarang}. "
            "Analisis ucapan pengguna dalam Bahasa Indonesia. "
            "Perintah menambah jadwal, agenda, acara, atau pengingat "
            "(misalnya 'tambahkan jadwal', 'catat', 'ingatkan saya', 'buat pengingat') "
            "dianggap membuat entri kalender: is_reminder = true. "
            "due_at adalah tanggal dan jam dalam format ISO 8601 dengan zona waktu +07:00. "
            "Jika pengguna hanya menyebut tanggal tanpa jam, isi has_time = false "
            "dan due_at dengan tanggal itu (jam apa saja); jika jam disebut, has_time = true. "
            "Pahami keterangan waktu Indonesia: 'jam 9 pagi' = 09:00, 'jam 2 siang' = 14:00, "
            "'jam 5 sore' = 17:00, 'jam 9 malam' = 21:00, 'jam 12 siang' = 12:00. "
            "Jika tahun tidak disebut, pakai kemunculan berikutnya dari tanggal itu "
            "(tahun ini, atau tahun depan bila tanggalnya sudah lewat). "
            "message adalah isi kegiatannya saja, singkat, tanpa kata perintah "
            "(misalnya 'Review project proposal'). "
            "Jika pengguna BERTANYA tentang jadwal yang sudah ada "
            "(misalnya 'apa jadwal tanggal 8 Desember', 'ada acara apa besok', 'jadwalku hari ini', "
            "'agenda minggu ini'), isi is_query = true dan is_reminder = false, lalu isi "
            "query_start dan query_end dengan tanggal YYYY-MM-DD (sama untuk satu hari; "
            "rentang untuk 'minggu ini' dsb). Untuk pertanyaan jadwal, jika tahun tidak disebut "
            "pakai tahun ini. "
            "Jika pengguna meminta MENGHAPUS atau MEMBATALKAN jadwal "
            "(misalnya 'hapus jadwal tanggal 19 Desember review project proposal', "
            "'batalkan rapat besok'), isi is_delete = true, is_reminder = false, is_query = false. "
            "Untuk is_delete: query_start dan query_end = tanggal jadwal itu (YYYY-MM-DD) bila "
            "disebut, jika tidak disebut isi null; delete_keyword = nama kegiatan yang disebut "
            "(singkat, tanpa kata perintah), null bila tidak disebut. "
            "Jika bukan perintah menambah jadwal, pengingat, pertanyaan jadwal, atau hapus jadwal, "
            "is_reminder, is_query, dan is_delete harus false. "
            f"Ucapan pengguna: {text}"
        ),
        text={
            "format": {
                "type": "json_schema",
                "name": "reminder_command",
                "strict": True,
                "schema": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "is_reminder": {"type": "boolean"},
                        "due_at": {"type": ["string", "null"]},
                        "has_time": {"type": "boolean"},
                        "message": {"type": ["string", "null"]},
                        "is_query": {"type": "boolean"},
                        "query_start": {"type": ["string", "null"]},
                        "query_end": {"type": ["string", "null"]},
                        "is_delete": {"type": "boolean"},
                        "delete_keyword": {"type": ["string", "null"]},
                    },
                    "required": [
                        "is_reminder", "due_at", "has_time", "message",
                        "is_query", "query_start", "query_end",
                        "is_delete", "delete_keyword",
                    ],
                },
            }
        },
    )

    data = json.loads(response.output_text)

    reminder = build_reminder(data)
    if reminder:
        return {"type": "reminder", "reminder": reminder}

    query = build_query(data)
    if query:
        return {"type": "query", "start": query[0], "end": query[1]}

    if data.get("is_delete"):
        return {"type": "delete", **build_delete_target(data)}

    return None


def make_reminder_ready(reminder_id):
    with db() as conn:
        reminder = conn.execute(
            "SELECT * FROM reminders WHERE id = ?",
            (reminder_id,)
        ).fetchone()

        if reminder is None or reminder["status"] != "pending":
            return

        wav_path = AUDIO_DIR / f"reminder-{reminder_id}.wav"

        speak_to_wav(
            f"Pengingat. {reminder['message']}",
            wav_path
        )

        conn.execute(
            "UPDATE reminders SET status = 'ready', audio_path = ? WHERE id = ?",
            (str(wav_path), reminder_id)
        )


def create_reminder(device_id, reminder_data):
    reminder_id = uuid.uuid4().hex

    with db() as conn:
        conn.execute(
            """
            INSERT INTO reminders (id, device_id, due_at, message)
            VALUES (?, ?, ?, ?)
            """,
            (
                reminder_id,
                device_id,
                reminder_data["due_at"].isoformat(),
                reminder_data["message"]
            )
        )

    scheduler.add_job(
        make_reminder_ready,
        "date",
        run_date=reminder_data["due_at"],
        args=[reminder_id],
        id=reminder_id,
        replace_existing=True
    )

    return reminder_id


def restore_pending_reminders():
    with db() as conn:
        reminders = conn.execute(
            "SELECT id, due_at FROM reminders WHERE status = 'pending'"
        ).fetchall()

    for reminder in reminders:
        waktu = datetime.fromisoformat(reminder["due_at"])

        scheduler.add_job(
            make_reminder_ready,
            "date",
            run_date=waktu,
            args=[reminder["id"]],
            id=reminder["id"],
            replace_existing=True
        )


# Panggilan model untuk mengenali jadwal hanya dilakukan bila ucapan terdengar
# seperti perintah jadwal/pengingat. Pertanyaan biasa melewatinya (lebih cepat).
REMINDER_HINTS = re.compile(
    r"(ingat|jadwal|agenda|acara|catat|alarm|pengingat|reminder|bangunkan|hapus|batalkan|batal|hilangkan|buang|cancel|"
    r"tanggal|besok|lusa|nanti|pukul|jam\s*\d|jam\s+\w+\s+(pagi|siang|sore|malam)|"
    r"\bpagi\b|\bsiang\b|\bsore\b|\bmalam\b)",
    re.IGNORECASE,
)


# Web search menambah beberapa detik; hanya dipakai bila pertanyaan butuh info terbaru.
FRESH_HINTS = re.compile(
    r"(hari ini|terbaru|terkini|sekarang|saat ini|berita|cuaca|harga|kurs|skor|"
    r"saham|trending|viral|tahun ini|bulan ini|minggu ini|baru-baru|"
    r"siapa (presiden|menteri|gubernur|juara|pemenang)|jadwal (film|pertandingan|sholat|salat))",
    re.IGNORECASE,
)


def answer_question(text):
    extra = {"tools": [{"type": "web_search"}]} if FRESH_HINTS.search(text) else {}

    response = client.responses.create(
        model="gpt-4o-mini",
        **extra,
        input=(
            "Jawab dalam Bahasa Indonesia yang natural, MAKSIMAL dua kalimat pendek "
            "(sekitar 30 kata) karena jawaban dibacakan speaker dan harus cepat. "
            "Langsung ke inti, tanpa basa-basi atau pengulangan pertanyaan. "
            "Gunakan web search hanya jika pertanyaan benar-benar membutuhkan informasi terbaru. "
            "Jangan bacakan link atau sitasi. "
            f"Pertanyaan pengguna: {text}"
        ),
        max_output_tokens=200,
    )

    return response.output_text.strip()


@app.post("/api/voice")
def voice():
    require_device_token()

    device_id = request.headers.get("X-Device-Id", "ai-pocket-1")
    touch_device(device_id)
    app.logger.warning("VOICE masuk: device=%s bytes=%s", device_id, request.content_length)

    if not request.content_type or not request.content_type.startswith("audio/wav"):
        return jsonify({"error": "Audio harus WAV"}), 400

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as temp:
        temp.write(request.get_data())
        input_path = Path(temp.name)

    try:
        # Folder cache bisa terhapus oleh macOS saat server berjalan; buat ulang bila perlu.
        AUDIO_DIR.mkdir(parents=True, exist_ok=True)

        prune_audio_dir()

        # Salinan rekaman hanya untuk debug; kegagalan menyimpannya tidak boleh menggagalkan permintaan.
        if SAVE_INPUT_AUDIO:
            try:
                debug_audio = AUDIO_DIR / f"input-{uuid.uuid4().hex}.wav"
                debug_audio.write_bytes(input_path.read_bytes())
                print("FILE AUDIO:", debug_audio)
            except OSError as exc:
                app.logger.warning("Gagal menyimpan salinan rekaman: %s", exc)

        t_start = time.perf_counter()
        print("STT DIMULAI", flush=True)
        text = transcribe(input_path)
        t_stt = time.perf_counter()
        print("HASIL STT:", repr(text))

        if not text:
            return jsonify({"error": "Suara tidak terbaca"}), 422

        print("ANALISIS DIMULAI", flush=True)
        command = parse_command(text) if REMINDER_HINTS.search(text) else None
        t_parse = time.perf_counter()

        if command and command["type"] == "query":
            jawaban = describe_schedule(device_id, command["start"], command["end"])
        elif command and command["type"] == "delete":
            jawaban = delete_schedule(
                device_id, command["start"], command["end"], command["keyword"],
                today=command["today"],
            )
        elif command:
            reminder_data = command["reminder"]
            create_reminder(device_id, reminder_data)

            due = reminder_data["due_at"]
            kapan = f"{due.day} {BULAN_ID[due.month - 1]}"
            if reminder_data["has_time"]:
                kapan += f" pukul {due.strftime('%H.%M')}"
            jawaban = (
                f"Baik. Jadwal sudah ditambahkan pada {kapan}. "
                f"Pesannya: {reminder_data['message']}"
            )
        else:
            jawaban = answer_question(text)

        t_answer = time.perf_counter()
        save_conversation(device_id, text, jawaban)

        AUDIO_DIR.mkdir(parents=True, exist_ok=True)
        output_path = AUDIO_DIR / f"reply-{uuid.uuid4().hex}.wav"
        print("TTS DIMULAI", flush=True)
        speak_to_wav(jawaban, output_path)
        t_tts = time.perf_counter()
        app.logger.warning(
            "WAKTU stt=%.1fs parse=%.1fs jawab=%.1fs tts=%.1fs total=%.1fs | kata=%d",
            t_stt - t_start, t_parse - t_stt, t_answer - t_parse,
            t_tts - t_answer, t_tts - t_start, len(jawaban.split()),
        )
        print("AUDIO SIAP", flush=True)

        return send_file(output_path, mimetype="audio/wav")

    finally:
        input_path.unlink(missing_ok=True)


@app.get("/api/reminders/<device_id>")
def get_reminder(device_id):
    require_device_token()
    touch_device(device_id)

    with db() as conn:
        reminder = conn.execute(
            """
            SELECT * FROM reminders
            WHERE device_id = ? AND status = 'ready'
            ORDER BY due_at
            LIMIT 1
            """,
            (device_id,)
        ).fetchone()

        if reminder is None:
            return Response(status=204)

        conn.execute(
            "UPDATE reminders SET status = 'delivered' WHERE id = ?",
            (reminder["id"],)
        )

    return send_file(reminder["audio_path"], mimetype="audio/wav")


@app.get("/health")
def health():
    return jsonify({
        "status": "ok",
        "time": datetime.now(TZ).isoformat()
    })


# ========================
# API UNTUK APLIKASI (WEBAPP)
# ========================
DEFAULT_DEVICE_ID = "ai-pocket-1"


@app.get("/")
def index():
    return send_from_directory(WEB_DIR, "index.html")


@app.get("/api/app/status")
def app_status():
    require_app_token()

    device_id = request.args.get("device_id", DEFAULT_DEVICE_ID)
    now = datetime.now(TZ)

    with db() as conn:
        device = conn.execute(
            "SELECT * FROM device_status WHERE device_id = ?",
            (device_id,)
        ).fetchone()

        today = now.date().isoformat()
        questions_today = conn.execute(
            """
            SELECT COUNT(*) FROM conversations
            WHERE device_id = ? AND substr(created_at, 1, 10) = ?
            """,
            (device_id, today)
        ).fetchone()[0]

        upcoming = conn.execute(
            """
            SELECT id, due_at, message, status FROM reminders
            WHERE device_id = ? AND status IN ('pending', 'ready')
            ORDER BY due_at LIMIT 3
            """,
            (device_id,)
        ).fetchall()

    last_seen = device["last_seen"] if device else None
    connected = False

    if last_seen:
        age = now - datetime.fromisoformat(last_seen)
        connected = age <= timedelta(seconds=ONLINE_WINDOW_SECONDS)

    return jsonify({
        "device_id": device_id,
        "connected": connected,
        "last_seen": last_seen,
        "ip": device["ip"] if device else None,
        "questions_today": questions_today,
        "upcoming_reminders": [dict(row) for row in upcoming],
        "server_time": now.isoformat(),
    })


@app.get("/api/app/reminders")
def app_list_reminders():
    require_app_token()

    device_id = request.args.get("device_id", DEFAULT_DEVICE_ID)

    with db() as conn:
        rows = conn.execute(
            """
            SELECT id, device_id, due_at, message, status FROM reminders
            WHERE device_id = ? ORDER BY due_at
            """,
            (device_id,)
        ).fetchall()

    return jsonify([dict(row) for row in rows])


@app.post("/api/app/reminders")
def app_create_reminder():
    require_app_token()

    body = request.get_json(silent=True) or {}
    message = (body.get("message") or "").strip()
    device_id = body.get("device_id") or DEFAULT_DEVICE_ID

    if not message:
        return jsonify({"error": "Pesan wajib diisi"}), 400

    try:
        due_at = datetime.fromisoformat(body.get("due_at") or "")
    except ValueError:
        return jsonify({"error": "Format waktu tidak valid"}), 400

    if due_at.tzinfo is None:
        due_at = due_at.replace(tzinfo=TZ)

    if due_at <= datetime.now(TZ):
        return jsonify({"error": "Waktu harus di masa depan"}), 400

    reminder_id = create_reminder(
        device_id,
        {"due_at": due_at, "message": message[:300]}
    )

    return jsonify({"id": reminder_id}), 201


@app.patch("/api/app/reminders/<reminder_id>")
def app_update_reminder(reminder_id):
    require_app_token()

    body = request.get_json(silent=True) or {}

    if body.get("status") != "completed":
        return jsonify({"error": "Hanya status 'completed' yang didukung"}), 400

    with db() as conn:
        updated = conn.execute(
            "UPDATE reminders SET status = 'completed' WHERE id = ?",
            (reminder_id,)
        ).rowcount

    if not updated:
        return jsonify({"error": "Pengingat tidak ditemukan"}), 404

    remove_reminder_job(reminder_id)

    return jsonify({"ok": True})


@app.delete("/api/app/reminders/<reminder_id>")
def app_delete_reminder(reminder_id):
    require_app_token()

    with db() as conn:
        reminder = conn.execute(
            "SELECT audio_path FROM reminders WHERE id = ?",
            (reminder_id,)
        ).fetchone()

        if reminder is None:
            return jsonify({"error": "Pengingat tidak ditemukan"}), 404

        conn.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))

    remove_reminder_job(reminder_id)

    if reminder["audio_path"]:
        Path(reminder["audio_path"]).unlink(missing_ok=True)

    return jsonify({"ok": True})


@app.get("/api/app/history")
def app_history():
    require_app_token()

    device_id = request.args.get("device_id", DEFAULT_DEVICE_ID)
    query = (request.args.get("q") or "").strip()
    only_favorites = request.args.get("favorites") == "1"

    sql = "SELECT * FROM conversations WHERE device_id = ?"
    params = [device_id]

    if query:
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        sql += " AND (question LIKE ? ESCAPE '\\' OR answer LIKE ? ESCAPE '\\')"
        params += [f"%{escaped}%", f"%{escaped}%"]

    if only_favorites:
        sql += " AND favorite = 1"

    sql += " ORDER BY created_at DESC LIMIT 200"

    with db() as conn:
        rows = conn.execute(sql, params).fetchall()

    return jsonify([
        {**dict(row), "favorite": bool(row["favorite"])} for row in rows
    ])


@app.patch("/api/app/history/<conversation_id>")
def app_favorite(conversation_id):
    require_app_token()

    body = request.get_json(silent=True) or {}

    if "favorite" not in body:
        return jsonify({"error": "Field 'favorite' wajib"}), 400

    with db() as conn:
        updated = conn.execute(
            "UPDATE conversations SET favorite = ? WHERE id = ?",
            (1 if body["favorite"] else 0, conversation_id)
        ).rowcount

    if not updated:
        return jsonify({"error": "Percakapan tidak ditemukan"}), 404

    return jsonify({"ok": True})


@app.delete("/api/app/history")
def app_clear_history():
    require_app_token()

    device_id = request.args.get("device_id", DEFAULT_DEVICE_ID)

    with db() as conn:
        conn.execute(
            "DELETE FROM conversations WHERE device_id = ?",
            (device_id,)
        )

    return jsonify({"ok": True})


def remove_reminder_job(reminder_id):
    try:
        scheduler.remove_job(reminder_id)
    except JobLookupError:
        pass


_services_started = False


def start_services():
    """Siapkan database, jadwal pengingat, dan scheduler (sekali saja)."""
    global _services_started
    if _services_started:
        return
    _services_started = True

    init_db()
    restore_pending_reminders()
    scheduler.start()


# Di cloud server dijalankan gunicorn (bukan `python app.py`), jadi mulai saat import.
# Gunakan SATU worker saja: scheduler berjalan di dalam proses ini.
if os.getenv("AI_POCKET_CLOUD") == "1":
    start_services()


if __name__ == "__main__":
    start_services()
    print("SERVER DIMULAI — port 5000, tanpa auto-reload", flush=True)

    app.run(
        host="0.0.0.0",
        port=5000,
        debug=False,
        use_reloader=False,
        threaded=True
    )
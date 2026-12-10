"""Utilitas audio untuk AI Pocket.

TTS OpenAI menghasilkan WAV 24 kHz (48 KB/s). Lewat hotspot + HTTPS, ESP32 hanya
menerima sekitar 34 KB/s sehingga suara tersendat. Fungsi di sini mengecilkan WAV
menjadi 12 kHz (24 KB/s) tanpa library tambahan.
"""

import array
import struct
import sys
from pathlib import Path


def _read_pcm16_mono(raw: bytes):
    """Mengembalikan (sample_rate, samples) dari WAV PCM 16-bit mono."""
    if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError("Bukan file WAV")

    pos = 12
    rate = None

    while pos + 8 <= len(raw):
        chunk_id = raw[pos:pos + 4]
        chunk_size = struct.unpack("<I", raw[pos + 4:pos + 8])[0]

        if chunk_id == b"fmt ":
            fmt, channels, rate, _, _, bits = struct.unpack("<HHIIHH", raw[pos + 8:pos + 24])
            if fmt != 1 or channels != 1 or bits != 16:
                raise ValueError("WAV harus PCM 16-bit mono")

        if chunk_id == b"data":
            if rate is None:
                raise ValueError("Header fmt tidak ditemukan")
            # Panjang data bisa 0xFFFFFFFF pada WAV streaming: pakai sisa file.
            data = raw[pos + 8:]
            if chunk_size != 0xFFFFFFFF and chunk_size <= len(data):
                data = data[:chunk_size]
            data = data[: len(data) - (len(data) % 2)]

            samples = array.array("h")
            samples.frombytes(data)
            if sys.byteorder == "big":
                samples.byteswap()
            return rate, samples

        pos += 8 + chunk_size + (chunk_size % 2)

    raise ValueError("Chunk data tidak ditemukan")


def _build_wav(rate: int, samples: array.array) -> bytes:
    if sys.byteorder == "big":
        samples = array.array("h", samples)
        samples.byteswap()

    data = samples.tobytes()
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + len(data), b"WAVE",
        b"fmt ", 16, 1, 1, rate, rate * 2, 2, 16,
        b"data", len(data),
    )
    return header + data


def downsample_wav_to_12k(path: Path) -> None:
    """Ganti file WAV 24 kHz mono 16-bit dengan versi 12 kHz (filter [1,2,1]/4 lalu ambil tiap sampel ke-2)."""
    rate, s = _read_pcm16_mono(path.read_bytes())

    if rate != 24000 or len(s) < 4:
        return  # format tak terduga: biarkan apa adanya

    out = array.array("h", (
        (s[i - 1] + 2 * s[i] + s[i + 1]) // 4
        for i in range(1, len(s) - 1, 2)
    ))

    path.write_bytes(_build_wav(12000, out))

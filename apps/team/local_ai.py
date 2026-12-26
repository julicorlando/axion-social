"""IA de áudio rodando no próprio servidor do Axion Social (sem chave, sem custo por uso).

- Legendas: Whisper (faster-whisper, CPU int8) com tempo por palavra.
- Narração: Piper (voz neural pt-BR offline).

Os modelos são baixados na primeira vez para TEAM_MODELS_DIR (volume de mídia, persistente)
e ficam em memória no processo do worker. Tudo é opcional: se faltar algo, devolve None.
"""

import logging
import threading
import wave
from pathlib import Path

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_whisper = None
_voice = None

PIPER_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/{family}/{code}/{name}/{quality}/{voice}{ext}"


def models_dir():
    d = Path(settings.TEAM_MODELS_DIR)
    d.mkdir(parents=True, exist_ok=True)
    return d


def enabled():
    return bool(settings.TEAM_LOCAL_AI)


# Whisper ------------------------------------------------------------------------

def _whisper_model():
    global _whisper
    if _whisper is None:
        with _lock:
            if _whisper is None:
                from faster_whisper import WhisperModel

                _whisper = WhisperModel(settings.TEAM_WHISPER_MODEL, device="cpu", compute_type="int8",
                                        cpu_threads=settings.TEAM_LOCAL_THREADS,
                                        download_root=str(models_dir() / "whisper"))
    return _whisper


def transcribe(audio_path):
    """[(início, fim, palavra)] ou None."""
    if not enabled():
        return None
    try:
        segments, _info = _whisper_model().transcribe(str(audio_path), language="pt", word_timestamps=True,
                                                      vad_filter=True, beam_size=1)
        words = []
        for seg in segments:
            for w in seg.words or []:
                text = (w.word or "").strip()
                if text:
                    words.append((float(w.start), float(w.end), text))
        return words or None
    except Exception as exc:  # noqa: BLE001 — legenda é opcional
        logger.warning("Whisper local falhou: %s", exc)
        return None


# Piper --------------------------------------------------------------------------

def _download(url, dest):
    tmp = dest.with_suffix(dest.suffix + ".part")
    with httpx.stream("GET", url, follow_redirects=True, timeout=httpx.Timeout(20, read=600)) as r:
        r.raise_for_status()
        with open(tmp, "wb") as fh:
            for chunk in r.iter_bytes(1 << 16):
                fh.write(chunk)
    tmp.replace(dest)


def _voice_files():
    voice = settings.TEAM_PIPER_VOICE  # ex.: pt_BR-faber-medium
    code, name, quality = voice.split("-", 2)
    folder = models_dir() / "piper"
    folder.mkdir(parents=True, exist_ok=True)
    paths = {}
    for ext in (".onnx", ".onnx.json"):
        dest = folder / f"{voice}{ext}"
        if not dest.exists():
            _download(PIPER_URL.format(family=code.split("_")[0], code=code, name=name, quality=quality,
                                       voice=voice, ext=ext), dest)
        paths[ext] = dest
    return paths[".onnx"], paths[".onnx.json"]


def _piper_voice():
    global _voice
    if _voice is None:
        with _lock:
            if _voice is None:
                from piper_tts import PiperVoice

                model, config = _voice_files()
                _voice = PiperVoice.load(model, config_path=config)
    return _voice


def speak(text, wav_path):
    """Grava a fala em WAV. True se conseguiu."""
    if not enabled() or not (text or "").strip():
        return False
    try:
        voice = _piper_voice()
        with wave.open(str(wav_path), "wb") as wf:
            voice.synthesize_wav(text.strip()[:3000], wf)
        return Path(wav_path).stat().st_size > 1000
    except Exception as exc:  # noqa: BLE001 — voz é opcional
        logger.warning("Piper local falhou: %s", exc)
        return False


def status():
    """Para a tela da Cara da TI."""
    d = Path(settings.TEAM_MODELS_DIR)
    return {
        "enabled": enabled(),
        "whisper_ready": (d / "whisper").exists() and any((d / "whisper").rglob("model.bin")),
        "voice_ready": (d / "piper" / f"{settings.TEAM_PIPER_VOICE}.onnx").exists(),
    }

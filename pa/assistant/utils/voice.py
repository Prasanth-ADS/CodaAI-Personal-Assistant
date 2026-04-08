"""Local voice input utilities using OpenAI Whisper."""

import threading
import time

from rich.live import Live
from rich.text import Text

from assistant.utils.display import console, get_config

VOICE_AVAILABLE = False

_whisper = None
_sd = None
_whisper_model = None
_listener_thread = None
_listener_stop_event = None


def _voice_config() -> dict:
    config = get_config() or {}
    return config.get("voice", {}) or {}


def init_voice() -> bool:
    """Load Whisper model and initialize voice dependencies."""
    global _whisper
    global _sd
    global _whisper_model
    global VOICE_AVAILABLE

    try:
        import whisper as whisper_module
        import sounddevice as sounddevice_module

        _whisper = whisper_module
        _sd = sounddevice_module
    except Exception as e:
        VOICE_AVAILABLE = False
        console.print(f"[bold yellow]Voice unavailable:[/bold yellow] {e}")
        return False

    cfg = _voice_config()
    model_name = str(cfg.get("model") or "base").strip() or "base"

    try:
        if _whisper_model is None:
            _whisper_model = _whisper.load_model(model_name)
        VOICE_AVAILABLE = True
        console.print(f"[bold green]Voice input ready (Whisper {model_name})[/bold green]")
        return True
    except Exception as e:
        VOICE_AVAILABLE = False
        console.print(f"[bold yellow]Voice model could not load:[/bold yellow] {e}")
        return False


def record_audio(seconds=None):
    """Record microphone audio and return numpy float32 array."""
    if not VOICE_AVAILABLE or _sd is None:
        return None

    cfg = _voice_config()
    sample_rate = int(cfg.get("sample_rate") or 16000)
    duration = int(seconds or cfg.get("record_seconds") or 10)
    duration = max(1, duration)

    frames = duration * sample_rate

    with Live(Text(f"Recording... {duration}s remaining", style="cyan"), console=console, refresh_per_second=8) as live:
        recording = _sd.rec(frames, samplerate=sample_rate, channels=1, dtype="float32")
        for remaining in range(duration, 0, -1):
            live.update(Text(f"Recording... {remaining}s remaining", style="cyan"))
            time.sleep(1)
        _sd.wait()

    try:
        return recording[:, 0]
    except Exception:
        return recording


def transcribe(audio_data):
    """Transcribe recorded audio array and return plain text."""
    if audio_data is None or _whisper_model is None:
        return None

    cfg = _voice_config()
    language = str(cfg.get("language") or "en").strip() or "en"

    try:
        result = _whisper_model.transcribe(audio_data, language=language)
        text = str((result or {}).get("text") or "").strip()
        return text or None
    except Exception:
        return None


def record_and_transcribe():
    """Record microphone audio and transcribe with Whisper."""
    try:
        audio = record_audio()
        if audio is None:
            return None

        with console.status("[bold green]Transcribing...[/bold green]"):
            return transcribe(audio)
    except Exception:
        return None


def _trigger_loop(callback):
    cfg = _voice_config()
    trigger_key = str(cfg.get("trigger_key") or "v").lower()

    try:
        import msvcrt
    except Exception:
        console.print("[bold yellow]Voice trigger listener unavailable on this platform[/bold yellow]")
        return

    while _listener_stop_event is not None and not _listener_stop_event.is_set():
        try:
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                if str(ch).lower() == trigger_key:
                    text = record_and_transcribe()
                    if text:
                        callback(text)
            time.sleep(0.05)
        except Exception:
            time.sleep(0.2)


def listen_for_trigger(callback):
    """Start background listener for trigger key and invoke callback(text)."""
    global _listener_thread
    global _listener_stop_event

    if not callable(callback):
        return None

    if _listener_thread is not None and _listener_thread.is_alive():
        return _listener_thread

    _listener_stop_event = threading.Event()
    _listener_thread = threading.Thread(target=_trigger_loop, args=(callback,), daemon=True)
    _listener_thread.start()
    return _listener_thread


def stop_trigger_listener():
    """Stop background trigger listener thread if running."""
    global _listener_stop_event
    global _listener_thread

    if _listener_stop_event is not None:
        _listener_stop_event.set()

    _listener_stop_event = None
    _listener_thread = None

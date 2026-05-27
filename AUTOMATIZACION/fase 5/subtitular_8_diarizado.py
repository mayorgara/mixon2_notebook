from __future__ import annotations

import glob
import json
import os
import re
import sys
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from faster_whisper import WhisperModel

# ==========================
# CONFIG
# ==========================
MODEL_SIZE = "large-v3-turbo"
MAX_CHARS = 15
MIN_SUB_DURATION = 1.2
MAX_GAP_SAME_SUB = 0.65
VOCAB_FILE = "vocabulario.txt"
DIARIZATION_MODEL = "pyannote/speaker-diarization-3.1"

# Si queres ver etiqueta de speaker en el .srt: [SPK_00] texto
ADD_SPEAKER_TAG = False


# ==========================
# CENSURA (igual idea que v7)
# ==========================
CENSURA_RAICES = {
    r"bolud": "b-lud",
    r"pelotud": "p-lotud",
    r"culia": "c-lia",
    r"conch": "c-nch",
    r"mierda": "m-erda",
    r"forro": "f-rro",
    r"pajero": "p-jero",
    r"pajer": "p-jer",
    r"sorete": "s-rete",
    r"soret": "s-ret",
    r"ortiv": "o-tiv",
    r"orto": "o-to",
    r"pija": "p-ja",
    r"puto": "p-to",
    r"put[aei]": "p-t",
    r"cagar": "c-gar",
    r"cagad": "c-gad",
    r"cag[oó]n": "c-gon",
    r"verga": "v-rga",
    r"chot[oae]": "ch-t",
    r"garcha": "g-rcha",
    r"garch": "g-rch",
    r"caraj": "c-raj",
}

_SUFIJOS = r"(?:it[oa]s?|az[oa]s?|cit[oa]s?|[oa]s?|e?s|on|ona|ones|isim[oa]s?)?"
_PATTERNS = [rf"({raiz}{_SUFIJOS})" for raiz in CENSURA_RAICES]
CENSURA_REGEX = re.compile("|".join(_PATTERNS), re.IGNORECASE)


def censurar_palabra_match(match: re.Match[str]) -> str:
    text = match.group(0)
    lower = text.lower()
    for raiz, reemplazo in CENSURA_RAICES.items():
        m = re.match(rf"^({raiz})(.*)", lower, re.IGNORECASE)
        if m:
            suffix = lower[len(m.group(1)) :]
            return reemplazo + suffix
    return text


def censurar_texto(texto: str) -> str:
    return CENSURA_REGEX.sub(censurar_palabra_match, texto)


def limpiar_texto(texto: str) -> str:
    t = texto.lower()
    t = (
        t.replace("ñ", "n")
        .replace("á", "a")
        .replace("é", "e")
        .replace("í", "i")
        .replace("ó", "o")
        .replace("ú", "u")
    )
    # Sin signos: ni comas, ni puntos, ni dos puntos, ni preguntas/exclamaciones, etc.
    t = re.sub(r"[^a-z0-9\s]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def limpiar_linea_srt(texto: str) -> str:
    # Doble seguridad antes de escribir cada subtitulo.
    return limpiar_texto(texto)


def format_time(seconds: float) -> str:
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    ms = int((seconds - int(seconds)) * 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def cargar_vocabulario() -> Optional[str]:
    script_dir = os.path.dirname(os.path.abspath(__file__))
    posibles = [
        VOCAB_FILE,
        os.path.join(script_dir, VOCAB_FILE),
    ]
    path = next((p for p in posibles if os.path.exists(p)), None)
    if not path:
        print(f"⚠ No encontre {VOCAB_FILE}. Sigo sin vocabulario.")
        return None

    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    tokens: List[str] = []
    for ln in lines:
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        for part in ln.split(","):
            p = part.strip()
            if p:
                tokens.append(p)
    tokens = tokens[:400]
    print(f"📖 Vocabulario cargado: {len(tokens)} terminos")
    return ", ".join(tokens) if tokens else None


@dataclass
class WordItem:
    word: str
    start: float
    end: float
    speaker: Optional[str] = None


def transcribir_words(model: WhisperModel, audio_path: str, vocab: Optional[str]) -> Tuple[List[WordItem], List[Dict[str, Any]]]:
    params: Dict[str, Any] = {
        "beam_size": 5,
        "language": "es",
        "word_timestamps": True,
    }
    if vocab:
        params["initial_prompt"] = vocab

    segments, _ = model.transcribe(audio_path, **params)
    words: List[WordItem] = []
    censuras: List[Dict[str, Any]] = []

    for seg in segments:
        if not seg.words:
            continue
        for w in seg.words:
            raw_word = (w.word or "").strip()
            if not raw_word:
                continue
            clean = limpiar_texto(censurar_texto(raw_word))
            if not clean:
                continue
            words.append(WordItem(word=clean, start=float(w.start), end=float(w.end)))

            bare = re.sub(r"[^\wáéíóúñ]", "", raw_word.lower())
            if CENSURA_REGEX.search(bare):
                censuras.append(
                    {
                        "palabra": bare,
                        "start": round(float(w.start), 3),
                        "end": round(float(w.end), 3),
                        "start_srt": format_time(float(w.start)),
                        "end_srt": format_time(float(w.end)),
                    }
                )
    return words, censuras


def diarizar(audio_path: str) -> Optional[List[Dict[str, Any]]]:
    token = (
        os.getenv("HF_TOKEN")
        or os.getenv("HUGGINGFACE_TOKEN")
        or os.getenv("HF_HUB_TOKEN")
        or os.getenv("HUGGINGFACEHUB_API_TOKEN")
    )
    if not token:
        print("⚠ No hay token HF (HF_TOKEN/HUGGINGFACE_TOKEN). Sigo sin diarizacion real.")
        return None

    try:
        from pyannote.audio import Pipeline  # type: ignore
        import torch  # type: ignore
    except Exception:
        print("⚠ No esta instalado pyannote.audio/torch. Sigo sin diarizacion real.")
        return None

    print("🧠 Corriendo diarizacion (pyannote)...")
    try:
        pipeline = Pipeline.from_pretrained(DIARIZATION_MODEL, use_auth_token=token)
        if torch.cuda.is_available():
            pipeline.to(torch.device("cuda"))
        diarization = pipeline(audio_path)
    except Exception as e:
        print(f"⚠ Fallo diarizacion: {e}")
        return None

    turns: List[Dict[str, Any]] = []
    for turn, _, speaker in diarization.itertracks(yield_label=True):
        turns.append(
            {
                "start": float(turn.start),
                "end": float(turn.end),
                "speaker": str(speaker),
            }
        )

    turns.sort(key=lambda x: (x["start"], x["end"]))
    if not turns:
        print("⚠ Diarizacion vacia. Sigo sin speaker.")
        return None
    print(f"✅ Diarizacion lista: {len(turns)} turnos")
    return turns


def overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def assign_speakers(words: List[WordItem], turns: Optional[List[Dict[str, Any]]]) -> None:
    if not turns:
        for w in words:
            w.speaker = None
        return

    idx = 0
    n = len(turns)
    for w in words:
        best_spk = None
        best_ov = 0.0

        # avanzamos indice para mantener costo bajo
        while idx + 1 < n and turns[idx + 1]["end"] <= w.start:
            idx += 1

        # probamos vecindad cercana de turnos
        for j in range(max(0, idx - 2), min(n, idx + 5)):
            t = turns[j]
            ov = overlap(w.start, w.end, t["start"], t["end"])
            if ov > best_ov:
                best_ov = ov
                best_spk = t["speaker"]

        if best_spk is None:
            mid = 0.5 * (w.start + w.end)
            best_dist = 1e9
            for j in range(max(0, idx - 3), min(n, idx + 8)):
                t = turns[j]
                if mid < t["start"]:
                    dist = t["start"] - mid
                elif mid > t["end"]:
                    dist = mid - t["end"]
                else:
                    dist = 0.0
                if dist < best_dist:
                    best_dist = dist
                    best_spk = t["speaker"]

        w.speaker = best_spk


def agrupar_subtitulos(words: List[WordItem]) -> List[Dict[str, Any]]:
    subs: List[Dict[str, Any]] = []
    if not words:
        return subs

    buf: List[WordItem] = []
    buf_text = ""
    buf_speaker = words[0].speaker

    for w in words:
        if not buf:
            buf = [w]
            buf_text = w.word
            buf_speaker = w.speaker
            continue

        prev = buf[-1]
        gap = max(0.0, w.start - prev.end)
        speaker_changed = (buf_speaker is not None and w.speaker is not None and w.speaker != buf_speaker)
        candidate = f"{buf_text} {w.word}".strip()

        if speaker_changed or gap > MAX_GAP_SAME_SUB or len(candidate) > MAX_CHARS:
            subs.append(
                {
                    "start": buf[0].start,
                    "end": buf[-1].end,
                    "text": buf_text,
                    "speaker": buf_speaker,
                }
            )
            buf = [w]
            buf_text = w.word
            buf_speaker = w.speaker
        else:
            buf.append(w)
            buf_text = candidate

    if buf:
        subs.append(
            {
                "start": buf[0].start,
                "end": buf[-1].end,
                "text": buf_text,
                "speaker": buf_speaker,
            }
        )
    return subs


def ajustar_duracion_min(subs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    for i, s in enumerate(subs):
        dur = s["end"] - s["start"]
        if dur < MIN_SUB_DURATION:
            target_end = s["start"] + MIN_SUB_DURATION
            if i + 1 < len(subs):
                target_end = min(target_end, subs[i + 1]["start"])
            s["end"] = max(s["end"], target_end)
    return subs


def write_srt(path: str, subs: List[Dict[str, Any]]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for i, s in enumerate(subs, start=1):
            line = s["text"].replace("\n", " ").strip()
            if ADD_SPEAKER_TAG and s.get("speaker"):
                line = f"[{s['speaker']}] {line}"
            line = limpiar_linea_srt(line)
            if not line:
                continue
            f.write(f"{i}\n")
            f.write(f"{format_time(s['start'])} --> {format_time(s['end'])}\n")
            f.write(f"{line}\n\n")


def detectar_inputs() -> Tuple[List[str], str]:
    files: List[str] = []
    out_dir = "."
    if len(sys.argv) > 1:
        p = sys.argv[1]
        if os.path.isdir(p):
            files = sorted(
                glob.glob(os.path.join(p, "*.mp3"))
                + glob.glob(os.path.join(p, "*.wav"))
                + glob.glob(os.path.join(p, "*.m4a"))
            )
            out_dir = p
            return files, out_dir
        if os.path.isfile(p):
            return [p], os.path.dirname(p) or "."

    if os.path.isdir("mp3"):
        files = sorted(
            glob.glob(os.path.join("mp3", "*.mp3"))
            + glob.glob(os.path.join("mp3", "*.wav"))
            + glob.glob(os.path.join("mp3", "*.m4a"))
        )
        return files, "mp3"
    if os.path.exists("audio.mp3"):
        return ["audio.mp3"], "."
    return [], "."


def procesar_archivo(
    model: WhisperModel,
    audio_path: str,
    out_dir: str,
    vocab: Optional[str],
) -> Dict[str, Any]:
    base = os.path.splitext(os.path.basename(audio_path))[0]
    srt_path = os.path.join(out_dir, base + ".srt")
    cens_path = os.path.join(out_dir, base + "_censura.json")
    spk_path = os.path.join(out_dir, base + "_speakers.json")

    print(f"\n🎙 Procesando: {os.path.basename(audio_path)}")
    words, censuras = transcribir_words(model, audio_path, vocab)
    if not words:
        raise RuntimeError("No salieron palabras de la transcripcion.")

    turns = diarizar(audio_path)
    assign_speakers(words, turns)

    subs = agrupar_subtitulos(words)
    subs = ajustar_duracion_min(subs)
    write_srt(srt_path, subs)

    speakers_used = sorted({str(s.get("speaker")) for s in subs if s.get("speaker")})
    with open(cens_path, "w", encoding="utf-8") as f:
        json.dump(censuras, f, ensure_ascii=False, indent=2)
    with open(spk_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "diarization_enabled": bool(turns),
                "speaker_turns": turns or [],
                "speakers_used_in_subs": speakers_used,
                "subtitle_count": len(subs),
            },
            f,
            ensure_ascii=False,
            indent=2,
        )

    print(f"   ✅ {srt_path}")
    print(f"   ✅ {cens_path}")
    print(f"   ✅ {spk_path}")
    print(f"   ℹ subs: {len(subs)} | censuras: {len(censuras)} | speakers: {len(speakers_used)}")

    return {
        "archivo": base,
        "subs": len(subs),
        "censuras": len(censuras),
        "speakers": len(speakers_used),
        "diarization_enabled": bool(turns),
    }


def main() -> None:
    print("=" * 70)
    print(" SUBTITULADOR v8 (DIARIZADO) - evita mezclar hablantes en una linea")
    print("=" * 70)
    files, out_dir = detectar_inputs()
    if not files:
        print("❌ No encontre audios.")
        print("Uso:")
        print("  python subtitular_8_diarizado.py <carpeta_mp3>")
        print("  python subtitular_8_diarizado.py <archivo.mp3>")
        return

    print(f"📁 Archivos: {len(files)}")
    for p in files:
        print(f"  - {os.path.basename(p)}")

    vocab = cargar_vocabulario()

    print("\n⌛ Cargando modelo Whisper...")
    model = WhisperModel(MODEL_SIZE, device="cuda", compute_type="float16")
    print("✅ Modelo cargado")

    results: List[Dict[str, Any]] = []
    for p in files:
        try:
            stats = procesar_archivo(model, p, out_dir, vocab)
            results.append(stats)
        except Exception as e:
            print(f"❌ Error en {os.path.basename(p)}: {e}")

    print("\n" + "=" * 70)
    print(" RESUMEN")
    print("=" * 70)
    ok = 0
    for r in results:
        d = "ON" if r["diarization_enabled"] else "OFF"
        print(
            f" {r['archivo']}: subs={r['subs']} | cens={r['censuras']} | speakers={r['speakers']} | diar={d}"
        )
        ok += 1
    print(f" TOTAL OK: {ok}/{len(files)}")
    print(f" SALIDA: {os.path.abspath(out_dir)}")
    print("=" * 70)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
Pipeline pasos 1-3 para Mixon (sin tocar flujo existente):
1) (Opcional) Ejecuta Fase 2 (transcripciones)
2) Lee transcripciones por clip
3) Pide plan a Claude (JSON estricto)
4) Genera .jsx listo para Premiere
5) Encola .jsx en jobs/pending para auto-ejecucion
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ANTHROPIC_ENDPOINT = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"

LAYOUT_POSITIONS: Dict[str, Dict[str, Tuple[List[int], int]]] = {
    "normal_3": {
        "V1": ([546, 962], 195),    # Pato
        "V2": ([1763, 962], 195),   # Negro
        "V3": ([-678, 962], 195),   # Gonzalo
        "V4": ([546, 962], 195),
    },
    "con_invitado": {
        "V1": ([-17, 962], 234),    # Pato
        "V2": ([1095, 962], 234),   # Negro
        "V3": ([-1168, 962], 234),  # Gonzalo
        "V4": ([2172, 962], 226),
    },
    "verticales": {
        "V1": ([1672, 962], 202),
        "V2": ([1672, 962], 202),
        "V3": ([1672, 962], 202),
        "V4": ([1672, 962], 202),
    },
    "con_imagen_der": {
        "V1": ([1525, 962], 301),   # Pato
        "V2": ([2737, 962], 301),   # Negro
        "V3": ([341, 962], 301),    # Gonzalo
        "V4": ([1525, 962], 301),
    },
    "solo_vX": {
        "V1": ([540, 960], 182),
        "V2": ([540, 960], 182),
        "V3": ([540, 960], 182),
        "V4": ([540, 960], 182),
    },
}


def remap_legacy_speakers(text: str) -> Tuple[str, int]:
    """
    Convierte convención legacy de fase 2:
      old V1=Pato, old V2=Negro, old V3=Gonzalo
    a convención nueva:
      new V1=Gonzalo, new V2=Pato, new V3=Negro

    Mapeo:
      old V1 -> new V2
      old V2 -> new V3
      old V3 -> new V1
    """
    original = text
    # Solo remapeamos tags de speaker tipo "Vx:".
    text = re.sub(r"\bV1:", "__TMP_V1__:", text)
    text = re.sub(r"\bV2:", "__TMP_V2__:", text)
    text = re.sub(r"\bV3:", "__TMP_V3__:", text)

    text = text.replace("__TMP_V1__:", "V2:")
    text = text.replace("__TMP_V2__:", "V3:")
    text = text.replace("__TMP_V3__:", "V1:")

    return text, (0 if text == original else 1)


def log(msg: str) -> None:
    now = dt.datetime.now().strftime("%H:%M:%S")
    print(f"[{now}] {msg}")


def load_json(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8-sig") as f:
        return json.load(f)


def save_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def is_enabled(raw: str) -> bool:
    return str(raw).strip().lower() in {"1", "true", "yes", "si", "y"}


def ensure_dirs(settings: Dict[str, Any]) -> None:
    for key in [
        "jobs_pending_dir",
        "jobs_done_dir",
        "jobs_error_dir",
        "output_dir",
        "logs_dir",
    ]:
        Path(settings[key]).mkdir(parents=True, exist_ok=True)


def load_manifest(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        required = {"clip_slug", "master", "offset", "tema", "fps", "enabled"}
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"Manifest invalido. Faltan columnas: {sorted(missing)}")

        for row in reader:
            if not row.get("clip_slug"):
                continue
            row["clip_slug"] = row["clip_slug"].strip()
            row["master"] = row["master"].strip()
            row["offset"] = row["offset"].strip()
            row["tema"] = row["tema"].strip()
            row["fps"] = int((row.get("fps") or "60").strip())
            row["enabled"] = is_enabled(row.get("enabled", "true"))
            row["sequence_name"] = (row.get("sequence_name") or "").strip()
            rows.append(row)
    return rows


def run_fase2(settings: Dict[str, Any]) -> None:
    py = settings.get("python_executable", "python")
    script = Path(settings["fase2_transcriptor_script"])
    analysis_dir = settings["analysis_dir"]
    log(f"Ejecutando Fase 2: {script}")

    if not script.exists():
        raise FileNotFoundError(f"No existe script de Fase 2: {script}")

    original = script.read_text(encoding="utf-8", errors="replace")
    patched = re.sub(
        r'(?m)^CARPETA_ANALISIS\s*=\s*r?".*?"\s*$',
        f'CARPETA_ANALISIS = r"{analysis_dir}"',
        original,
    )
    if patched == original:
        # Fallback si no encontro por formato distinto.
        patched += f'\nCARPETA_ANALISIS = r"{analysis_dir}"\n'

    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        suffix="_transcriptor_tmp.py",
        delete=False,
    ) as tf:
        tf.write(patched)
        temp_script = tf.name

    proc = subprocess.run(
        [py, temp_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    try:
        os.remove(temp_script)
    except OSError:
        pass
    if proc.returncode != 0:
        raise RuntimeError(
            "Fase 2 fallo.\n"
            f"STDOUT:\n{proc.stdout}\n\n"
            f"STDERR:\n{proc.stderr}"
        )
    log("Fase 2 completada.")


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def resolve_transcript_path(analysis_dir: Path, clip_slug: str) -> Path:
    expected = analysis_dir / f"{clip_slug}_transcripcion.txt"
    if expected.exists():
        return expected

    # Fallback: buscar en la carpeta padre de ANALISIS por si Fase 2 apunta a otra fecha.
    parent = analysis_dir.parent
    matches = list(parent.rglob(f"{clip_slug}_transcripcion.txt"))
    if len(matches) == 1:
        log(f"Transcript encontrado fuera de analysis_dir: {matches[0]}")
        return matches[0]

    raise FileNotFoundError(f"No existe transcripcion: {expected}")


def render_prompt(template: str, row: Dict[str, Any], transcript: str) -> str:
    prompt = template
    replacements = {
        "{{CLIP_SLUG}}": row["clip_slug"],
        "{{MASTER}}": row["master"],
        "{{OFFSET}}": row["offset"],
        "{{FPS}}": str(row["fps"]),
        "{{TEMA}}": row["tema"],
        "{{TRANSCRIPT}}": transcript,
    }
    for key, value in replacements.items():
        prompt = prompt.replace(key, value)
    return prompt


def call_claude(prompt: str, settings: Dict[str, Any], api_key: str) -> str:
    payload = {
        "model": settings["anthropic_model"],
        "max_tokens": int(settings.get("anthropic_max_tokens", 8192)),
        "temperature": float(settings.get("anthropic_temperature", 0.2)),
        "messages": [{"role": "user", "content": prompt}],
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        ANTHROPIC_ENDPOINT,
        data=data,
        headers={
            "x-api-key": api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Claude API HTTP {e.code}: {err_body}") from e

    parsed = json.loads(body)
    chunks = parsed.get("content", [])
    text_parts = [c.get("text", "") for c in chunks if c.get("type") == "text"]
    text = "\n".join(text_parts).strip()
    if not text:
        raise RuntimeError("Claude no devolvio texto util.")
    return text


def extract_json_block(text: str) -> Dict[str, Any]:
    block_match = re.search(r"```json\s*(\{.*?\})\s*```", text, flags=re.S)
    raw = block_match.group(1).strip() if block_match else text.strip()

    if not block_match:
        first = raw.find("{")
        last = raw.rfind("}")
        if first != -1 and last != -1 and last > first:
            raw = raw[first : last + 1]

    return json.loads(raw)


def extract_jsx_block(text: str) -> str:
    block = re.search(r"```(?:jsx|javascript|js)\s*(.*?)\s*```", text, flags=re.S | re.I)
    if block:
        code = block.group(1).strip()
        if "(function()" in code:
            return code

    # Fallback por si Claude responde sin fences.
    start = text.find("(function()")
    end = text.rfind("})();")
    if start != -1 and end != -1 and end > start:
        return text[start : end + len("})();")].strip()

    raise ValueError("No pude extraer bloque .jsx de la respuesta de Claude.")


def extract_analysis_text(text: str) -> str:
    block = re.search(r"```(?:jsx|javascript|js)\s*(.*?)\s*```", text, flags=re.S | re.I)
    if block:
        return text[: block.start()].strip()
    return ""


def sanitize_jsx_wrapper(jsx_text: str) -> str:
    raw = jsx_text.strip()
    start = raw.find("(function()")
    if start == -1:
        return raw
    end = raw.rfind("})();")
    if end != -1 and end > start:
        return raw[start : end + len("})();")].strip()
    return raw[start:].strip()


def normalize_direct_tcff(raw: str) -> Optional[str]:
    parts = [p.strip() for p in raw.split(":")]
    if not all(p.isdigit() for p in parts):
        return None

    if len(parts) == 4:
        hh, mm, ss, ff = [int(x) for x in parts]
    elif len(parts) == 3:
        # Claude a veces devuelve MM:SS:FF; asumimos HH=00.
        hh = 0
        mm, ss, ff = [int(x) for x in parts]
    else:
        return None

    if hh < 0 or mm < 0 or ss < 0 or ff < 0:
        return None

    # Normaliza overflow automáticamente (ej: 00:01:09:60 -> 00:01:10:00)
    total_frames = (((hh * 60) + mm) * 60 + ss) * 60 + ff
    return frames_to_tcff(total_frames, 60)


def normalize_direct_jsx_timecodes(jsx_text: str, fps: int = 60) -> Tuple[str, List[str], List[str]]:
    notes: List[str] = []
    errors: List[str] = []

    pattern = re.compile(r'("(?:(?:start)|(?:end))"\s*:\s*")([^"]+)(")')

    def repl(match: re.Match[str]) -> str:
        prefix = match.group(1)
        raw_tc = match.group(2).strip()
        suffix = match.group(3)
        normalized = normalize_direct_tcff(raw_tc)
        if normalized is None:
            errors.append(f"Timecode invalido en direct_jsx: {raw_tc}")
            return match.group(0)
        if normalized != raw_tc:
            notes.append(f"{raw_tc} -> {normalized}")
        return f"{prefix}{normalized}{suffix}"

    out = pattern.sub(repl, jsx_text)

    # Si Claude devuelve timecodes absolutos (ej 01:00:05:12), rebaseamos.
    # Caso A: todos absolutos -> restar mínimo a todos.
    # Caso B: mezcla (algunos 00:.. y otros 01:..) -> restar base solo a los que tengan hora > 0.
    tc_all = re.findall(r'"(?:start|end)"\s*:\s*"(\d{2}:\d{2}:\d{2}:\d{2})"', out)
    if tc_all:
        hours = [int(tc.split(":")[0]) for tc in tc_all]
        if any(hh > 0 for hh in hours):
            try:
                with_hour = [tc for tc in tc_all if int(tc.split(":")[0]) > 0]
                without_hour = [tc for tc in tc_all if int(tc.split(":")[0]) == 0]
                if without_hour:
                    base_frames = min(tcff_to_frames(tc, fps) for tc in with_hour)
                    only_hour_cluster = True
                else:
                    base_frames = min(tcff_to_frames(tc, fps) for tc in tc_all)
                    only_hour_cluster = False

                tc_pattern = re.compile(r'("(?:(?:start)|(?:end))"\s*:\s*")(\d{2}:\d{2}:\d{2}:\d{2})(")')

                def rebase_repl(match: re.Match[str]) -> str:
                    prefix = match.group(1)
                    raw_tc = match.group(2)
                    suffix = match.group(3)
                    hh = int(raw_tc.split(":")[0])
                    f = tcff_to_frames(raw_tc, fps)
                    if only_hour_cluster and hh == 0:
                        rebased = raw_tc
                    else:
                        rebased = frames_to_tcff(max(0, f - base_frames), fps)
                    if rebased != raw_tc:
                        notes.append(f"{raw_tc} -> {rebased} (rebase)")
                    return f"{prefix}{rebased}{suffix}"

                out = tc_pattern.sub(rebase_repl, out)
            except Exception:
                pass

    return out, notes, errors


def normalize_direct_jsx_speakers(jsx_text: str) -> Tuple[str, List[str]]:
    notes: List[str] = []
    pattern = re.compile(r'("spk"\s*:\s*")([^"]+)(")')

    def repl(match: re.Match[str]) -> str:
        prefix = match.group(1)
        raw_spk = match.group(2).strip()
        suffix = match.group(3)

        if raw_spk in {"V1", "V2", "V3", "V4"}:
            return match.group(0)

        found = re.search(r"V[1-4]", raw_spk)
        normalized = found.group(0) if found else "V1"
        notes.append(f"{raw_spk} -> {normalized}")
        return f"{prefix}{normalized}{suffix}"

    out = pattern.sub(repl, jsx_text)
    return out, notes


def infer_layout_for_direct_segment(spk: str, x: int, y: int, scale: int) -> str:
    best_layout = "normal_3"
    best_score: Optional[int] = None
    for layout_name, by_layout in LAYOUT_POSITIONS.items():
        expected_pos, expected_scale = by_layout.get(spk, by_layout["V1"])
        score = (
            abs(int(x) - int(expected_pos[0]))
            + abs(int(y) - int(expected_pos[1]))
            + (abs(int(scale) - int(expected_scale)) * 8)
        )
        if best_score is None or score < best_score:
            best_score = score
            best_layout = layout_name
    return best_layout


def normalize_direct_jsx_pos_scale(jsx_text: str) -> Tuple[str, List[str]]:
    notes: List[str] = []
    obj_pattern = re.compile(r"\{[^{}]*\}")

    def repl(match: re.Match[str]) -> str:
        obj = match.group(0)

        spk_m = re.search(r'"spk"\s*:\s*"([^"]+)"', obj)
        pos_m = re.search(r'"pos"\s*:\s*\[\s*(-?\d+)\s*,\s*(-?\d+)\s*\]', obj)
        scale_m = re.search(r'"scale"\s*:\s*(-?\d+)', obj)
        if not spk_m or not pos_m or not scale_m:
            return obj

        spk = spk_m.group(1).strip()
        if spk not in {"V1", "V2", "V3", "V4"}:
            return obj

        cur_x = int(pos_m.group(1))
        cur_y = int(pos_m.group(2))
        cur_scale = int(scale_m.group(1))

        layout_m = re.search(r'"layout"\s*:\s*"([^"]+)"', obj)
        layout_raw = layout_m.group(1).strip() if layout_m else ""
        layout = normalize_layout(layout_raw) if layout_raw else ""
        if layout not in LAYOUT_POSITIONS:
            layout = infer_layout_for_direct_segment(spk, cur_x, cur_y, cur_scale)

        expected_pos, expected_scale = resolve_pos_scale(layout, spk)
        new_x, new_y = int(expected_pos[0]), int(expected_pos[1])
        new_scale = int(expected_scale)

        if (cur_x, cur_y, cur_scale) == (new_x, new_y, new_scale):
            return obj

        fixed = re.sub(
            r'"pos"\s*:\s*\[\s*-?\d+\s*,\s*-?\d+\s*\]',
            f'"pos":[{new_x},{new_y}]',
            obj,
            count=1,
        )
        fixed = re.sub(
            r'"scale"\s*:\s*-?\d+',
            f'"scale":{new_scale}',
            fixed,
            count=1,
        )
        notes.append(
            f'{spk} ({cur_x},{cur_y},{cur_scale}) -> ({new_x},{new_y},{new_scale}) [{layout}]'
        )
        return fixed

    out = obj_pattern.sub(repl, jsx_text)
    return out, notes


def harden_direct_jsx_runtime(jsx_text: str) -> str:
    # Reemplaza búsqueda frágil de sourceFile por búsqueda recursiva robusta.
    source_block = re.compile(
        r"var sourceFile = null;\s*for\s*\(var k = 0;.*?if\s*\(!sourceFile\)\s*\{.*?return;\s*\}",
        re.S,
    )
    robust_source = """function findSourceItem(name) {
        function walk(bin) {
            for (var i = 0; i < bin.children.numItems; i++) {
                var item = bin.children[i];
                if (item.type === ProjectItemType.CLIP && item.name === name) {
                    return item;
                }
                if (item.type === 2) {
                    var nested = walk(item);
                    if (nested) return nested;
                }
            }
            return null;
        }

        var exact = walk(project.rootItem);
        if (exact) return exact;

        function walkPartial(bin) {
            for (var j = 0; j < bin.children.numItems; j++) {
                var child = bin.children[j];
                if (child.type === ProjectItemType.CLIP && child.name.indexOf(name) !== -1) {
                    return child;
                }
                if (child.type === 2) {
                    var nested2 = walkPartial(child);
                    if (nested2) return nested2;
                }
            }
            return null;
        }

        return walkPartial(project.rootItem);
    }

    function getMotionComponent(clip) {
        if (!clip || !clip.components) return null;
        for (var c = 0; c < clip.components.numItems; c++) {
            var comp = clip.components[c];
            if (comp && comp.displayName === "Motion") {
                return comp;
            }
        }
        return (clip.components.numItems > 1) ? clip.components[1] : null;
    }

    var sourceFile = findSourceItem(nombreClipMaster);
    if (!sourceFile) {
        alert("No encontré '" + nombreClipMaster + "'. Sacalo de cualquier carpeta y dejalo suelto en el panel Proyecto.");
        return;
    }"""
    jsx_text = source_block.sub(robust_source, jsx_text)

    # Usa helper robusto para Motion en vez de components[1] fijo.
    jsx_text = jsx_text.replace(
        "var motion = lastClip.components[1];",
        "var motion = getMotionComponent(lastClip);",
    )
    return jsx_text


def validate_direct_jsx(jsx_text: str) -> List[str]:
    errors: List[str] = []
    required = [
        "var automationData = [",
        "sourceFile.setInPoint",
        "sourceFile.setOutPoint",
        "vTrack.overwriteClip",
        "var offsetOriginal =",
        "function tcToSec",
    ]
    for token in required:
        if token not in jsx_text:
            errors.append(f"Falta patron requerido en .jsx: {token}")

    if "setValueAtTime" in jsx_text:
        errors.append("No debe usar keyframes/setValueAtTime en este flujo.")

    tc_matches = re.findall(r'"(?:start|end)"\s*:\s*"([^"]+)"', jsx_text)
    if not tc_matches:
        errors.append("No encontre timecodes start/end en automationData.")
        return errors

    for raw_tc in tc_matches:
        if not re.fullmatch(r"\d{2}:\d{2}:\d{2}:\d{2}", raw_tc):
            errors.append(f"Timecode no cumple HH:MM:SS:FF: {raw_tc}")
            continue
        hh, mm, ss, ff = [int(x) for x in raw_tc.split(":")]
        if mm > 59 or ss > 59 or ff > 59:
            errors.append(f"Timecode fuera de rango mm/ss/ff: {raw_tc}")

    spk_matches = re.findall(r'"spk"\s*:\s*"([^"]+)"', jsx_text)
    for spk in spk_matches:
        if spk not in {"V1", "V2", "V3", "V4"}:
            errors.append(f"spk invalido (debe ser V1..V4): {spk}")

    return errors


def parse_tc_ai(tc: str) -> Tuple[int, int, int, int]:
    m = re.fullmatch(r"(\d{2}):(\d{2}):(\d{2})\.(\d{1,3})", tc.strip())
    if not m:
        raise ValueError(f"Timecode AI invalido: {tc}")
    hh, mm, ss, ms = m.groups()
    ms = ms.ljust(3, "0")
    return int(hh), int(mm), int(ss), int(ms)


def seconds_from_ai_tc(tc: str) -> float:
    hh, mm, ss, ms = parse_tc_ai(tc)
    return hh * 3600 + mm * 60 + ss + (ms / 1000.0)


def ai_tc_to_premiere(tc: str, fps: int) -> str:
    hh, mm, ss, ms = parse_tc_ai(tc)
    frame = int(round((ms / 1000.0) * fps))

    if frame >= fps:
        frame -= fps
        ss += 1
    if ss >= 60:
        ss -= 60
        mm += 1
    if mm >= 60:
        mm -= 60
        hh += 1

    return f"{hh:02d}:{mm:02d}:{ss:02d}:{frame:02d}"


def tcff_to_frames(tc: str, fps: int) -> int:
    parts = tc.split(":")
    if len(parts) != 4:
        raise ValueError(f"Timecode Premiere invalido: {tc}")
    hh, mm, ss, ff = map(int, parts)
    return (((hh * 60) + mm) * 60 + ss) * fps + ff


def frames_to_tcff(frames: int, fps: int) -> str:
    if frames < 0:
        frames = 0
    hh = frames // (3600 * fps)
    rem = frames % (3600 * fps)
    mm = rem // (60 * fps)
    rem = rem % (60 * fps)
    ss = rem // fps
    ff = rem % fps
    return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"


def add_tcff(a: str, b: str, fps: int) -> str:
    return frames_to_tcff(tcff_to_frames(a, fps) + tcff_to_frames(b, fps), fps)


def normalize_layout(layout: str) -> str:
    value = layout.strip()
    if value in {"solo_v1", "solo_v2", "solo_v3", "solo_v4"}:
        return "solo_vX"
    if value == "angular":
        return "normal_3"
    return value


def validate_plan(plan: Dict[str, Any]) -> List[str]:
    errors: List[str] = []
    if not isinstance(plan.get("segments"), list) or not plan["segments"]:
        return ["Claude devolvio segments vacio o invalido."]

    total = 0.0
    for idx, seg in enumerate(plan["segments"], start=1):
        for key in ["start_tc_ai", "end_tc_ai", "speaker", "layout", "comment", "stage"]:
            if key not in seg or not str(seg[key]).strip():
                errors.append(f"Segmento {idx} sin campo requerido: {key}")

        try:
            s = seconds_from_ai_tc(seg["start_tc_ai"])
            e = seconds_from_ai_tc(seg["end_tc_ai"])
            if e <= s:
                errors.append(f"Segmento {idx} tiene end <= start")
            total += max(0.0, e - s)
        except Exception as exc:
            errors.append(f"Segmento {idx} timecode invalido: {exc}")

        layout = normalize_layout(str(seg.get("layout", "")))
        speaker = str(seg.get("speaker", "")).strip()
        if layout not in LAYOUT_POSITIONS:
            errors.append(f"Segmento {idx} layout invalido: {layout}")
        if speaker not in {"V1", "V2", "V3", "V4"}:
            errors.append(f"Segmento {idx} speaker invalido: {speaker}")

    if total > 90.5:
        errors.append(f"Duracion estimada demasiado larga: {round(total, 2)}s")

    return errors


def resolve_pos_scale(layout: str, speaker: str) -> Tuple[List[int], int]:
    l = normalize_layout(layout)
    by_layout = LAYOUT_POSITIONS.get(l)
    if by_layout is None:
        raise ValueError(f"Layout desconocido: {layout}")
    if speaker in by_layout:
        return by_layout[speaker]
    return by_layout["V1"]


def sanitize_js(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def build_jsx(master: str, offset: str, fps: int, segments: List[Dict[str, Any]]) -> str:
    rows: List[str] = []
    current_stage = ""
    for seg in segments:
        start_pr = ai_tc_to_premiere(seg["start_tc_ai"], fps)
        end_pr = ai_tc_to_premiere(seg["end_tc_ai"], fps)
        stage = str(seg.get("stage", "")).strip().upper()
        abs_start = add_tcff(offset, start_pr, fps)
        abs_end = add_tcff(offset, end_pr, fps)
        pos, scale = resolve_pos_scale(seg["layout"], seg["speaker"])
        comment = sanitize_js(str(seg["comment"]))

        pre_lines: List[str] = []
        if stage and stage != current_stage:
            pre_lines.append(f"        // {stage}")
            current_stage = stage
        pre_lines.append(
            f'        // master: {abs_start} -> {abs_end} | {sanitize_js(str(seg.get("layout", "")))} | {seg["speaker"]}'
        )
        row = (
            "        {"
            f"\"comment\":\"{comment}\","
            f"\"start\":\"{start_pr}\","
            f"\"end\":\"{end_pr}\","
            f"\"spk\":\"{seg['speaker']}\","
            f"\"pos\":[{pos[0]},{pos[1]}],"
            f"\"scale\":{scale}"
            "}"
        )
        rows.append("\n".join(pre_lines + [row]))

    automation_data = ",\n".join(rows)

    return f'''(function() {{
    var project = app.project;
    var sequence = project.activeSequence;

    if (!sequence) {{
        alert("Abri la secuencia VERTICAL y que este vacia.");
        return;
    }}

    var fps = {fps};
    var nombreClipMaster = "{sanitize_js(master)}";
    var offsetOriginal = "{sanitize_js(offset)}";

    function tcToSec(tc, fps) {{
        var parts = tc.split(':');
        return (parseInt(parts[0], 10) * 3600) +
               (parseInt(parts[1], 10) * 60) +
               parseInt(parts[2], 10) +
               (parseInt(parts[3], 10) / fps);
    }}

    function findSourceItem(name) {{
        function walk(bin) {{
            for (var i = 0; i < bin.children.numItems; i++) {{
                var item = bin.children[i];
                if (item.type === ProjectItemType.CLIP && item.name === name) {{
                    return item;
                }}
                if (item.type === 2) {{
                    var nested = walk(item);
                    if (nested) return nested;
                }}
            }}
            return null;
        }}

        var exact = walk(project.rootItem);
        if (exact) return exact;

        function walkPartial(bin) {{
            for (var j = 0; j < bin.children.numItems; j++) {{
                var child = bin.children[j];
                if (child.type === ProjectItemType.CLIP && child.name.indexOf(name) !== -1) {{
                    return child;
                }}
                if (child.type === 2) {{
                    var nested2 = walkPartial(child);
                    if (nested2) return nested2;
                }}
            }}
            return null;
        }}

        return walkPartial(project.rootItem);
    }}

    function getMotionComponent(clip) {{
        if (!clip || !clip.components) return null;
        for (var c = 0; c < clip.components.numItems; c++) {{
            var comp = clip.components[c];
            if (comp && comp.displayName === "Motion") {{
                return comp;
            }}
        }}
        return (clip.components.numItems > 1) ? clip.components[1] : null;
    }}

    var offsetSegundos = tcToSec(offsetOriginal, fps);

    var automationData = [
{automation_data}
    ];

    var sourceFile = findSourceItem(nombreClipMaster);
    if (!sourceFile) {{
        alert("No encontre '" + nombreClipMaster + "'. Dejalo visible en Proyecto.");
        return;
    }}

    var vTrack = sequence.videoTracks[0];
    var timePointer = 0;
    var inserted = 0;
    var failed = 0;

    for (var i = 0; i < automationData.length; i++) {{
        var d = automationData[i];
        try {{
            var s = tcToSec(d.start, fps) + offsetSegundos;
            var e = tcToSec(d.end, fps) + offsetSegundos;
            if (e <= s) {{
                failed++;
                continue;
            }}

            sourceFile.setInPoint(s, 4);
            sourceFile.setOutPoint(e, 4);
            vTrack.overwriteClip(sourceFile, timePointer);

            var lastClip = vTrack.clips[vTrack.clips.numItems - 1];
            var motion = getMotionComponent(lastClip);
            if (motion) {{
                var xNorm = d.pos[0] / 1080;
                var yNorm = d.pos[1] / 1920;
                motion.properties[0].setValue([xNorm, yNorm]);
                motion.properties[1].setValue(d.scale);
            }}

            timePointer += (tcToSec(d.end, fps) - tcToSec(d.start, fps));
            inserted++;
        }} catch (err) {{
            failed++;
        }}
    }}

    alert("CLIP LISTO | segmentos: " + inserted + " | fallidos: " + failed + " | duracion aprox: " + Math.round(timePointer) + "s");
}})();
'''


def enforce_sequence_target(jsx_text: str, sequence_name: str, mode: str = "active") -> str:
    """
    mode=active   -> usa secuencia activa en Premiere.
    mode=manifest -> fuerza secuencia por nombre (sequence_name).
    """
    if mode != "manifest":
        return jsx_text
    if not sequence_name:
        return jsx_text

    sequence_name_escaped = sanitize_js(sequence_name)
    injection = f'''var sequence = project.activeSequence;
    var targetSequenceName = "{sequence_name_escaped}";
    if (targetSequenceName && targetSequenceName.length > 0) {{
        var foundSequence = null;
        for (var si = 0; si < project.sequences.numSequences; si++) {{
            try {{
                if (project.sequences[si].name === targetSequenceName) {{
                    foundSequence = project.sequences[si];
                    break;
                }}
            }} catch(e) {{}}
        }}
        if (foundSequence) {{
            sequence = foundSequence;
        }} else {{
            alert("No encontré la secuencia '" + targetSequenceName + "'.");
            return;
        }}
    }}'''

    pattern = r"var sequence = project\.activeSequence;"
    if re.search(pattern, jsx_text):
        jsx_text = re.sub(pattern, injection, jsx_text, count=1)
    return jsx_text


def strip_sequence_target_block(jsx_text: str) -> str:
    """
    Elimina cualquier bloque que fuerce secuencia por nombre y vuelve a
    comportamiento por secuencia activa.
    """
    pattern = (
        r"var sequence = project\.activeSequence;\s*"
        r"var targetSequenceName = \"[^\"]*\";\s*"
        r"if \(targetSequenceName && targetSequenceName\.length > 0\)\s*\{[\s\S]*?\}\s*"
        r"if \(!sequence\)"
    )
    replacement = "var sequence = project.activeSequence;\n\n    if (!sequence)"
    return re.sub(pattern, replacement, jsx_text, flags=re.MULTILINE)


def write_output_files(
    settings: Dict[str, Any],
    row: Dict[str, Any],
    raw_text: str,
    plan: Optional[Dict[str, Any]],
    jsx_text: str,
    queue_script: bool,
    analysis_text: Optional[str] = None,
) -> None:
    clip_dir = Path(settings["output_dir"]) / row["clip_slug"]
    clip_dir.mkdir(parents=True, exist_ok=True)

    raw_path = clip_dir / "claude_raw.txt"
    plan_path = clip_dir / "plan.json"
    analysis_path = clip_dir / "analysis.md"
    jsx_path = clip_dir / "script.jsx"
    status_path = clip_dir / "status.json"

    raw_path.write_text(raw_text, encoding="utf-8")
    if plan is not None:
        save_json(plan_path, plan)
        analysis_path.write_text(str(plan.get("analysis_markdown", "")), encoding="utf-8")
    else:
        analysis_path.write_text(str(analysis_text or ""), encoding="utf-8")
    jsx_path.write_text(jsx_text, encoding="utf-8")

    status_data = {
        "clip_slug": row["clip_slug"],
        "master": row["master"],
        "offset": row["offset"],
        "fps": row["fps"],
        "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "states": {
            "transcript_done": True,
            "claude_done": True,
            "jsx_generated": True,
            "queued_for_premiere": bool(queue_script),
        },
        "paths": {
            "raw": str(raw_path),
            "plan": str(plan_path) if plan is not None else "",
            "analysis": str(analysis_path),
            "jsx": str(jsx_path),
        },
    }
    save_json(status_path, status_data)

    if queue_script:
        pending_path = Path(settings["jobs_pending_dir"]) / f"{row['clip_slug']}.jsx"
        shutil.copy2(jsx_path, pending_path)


def process_clip(
    row: Dict[str, Any],
    settings: Dict[str, Any],
    prompt_template: str,
    api_key: str,
    dry_run: bool,
    queue_script: bool,
    sequence_mode: str,
) -> None:
    transcript_path = resolve_transcript_path(Path(settings["analysis_dir"]), row["clip_slug"])

    transcript = read_text(transcript_path)
    if bool(settings.get("remap_legacy_speakers", False)):
        transcript, changed = remap_legacy_speakers(transcript)
        if changed:
            log(f"{row['clip_slug']} | remap legacy V1/V2/V3 aplicado")
    prompt = render_prompt(prompt_template, row, transcript)

    if dry_run:
        log(f"[DRY RUN] {row['clip_slug']} listo (no se llama a Claude).")
        return

    raw_text = call_claude(prompt, settings, api_key)
    mode = str(settings.get("claude_output_mode", "json_to_jsx")).strip().lower()

    if mode == "direct_jsx":
        jsx_text = extract_jsx_block(raw_text)
        jsx_text = sanitize_jsx_wrapper(jsx_text)
        jsx_text = strip_sequence_target_block(jsx_text)
        jsx_text, tc_notes, tc_errors = normalize_direct_jsx_timecodes(jsx_text, int(row.get("fps", 60)))
        if tc_notes:
            log(f"{row['clip_slug']} | autocorrecciones timecode: {len(tc_notes)}")
        if tc_errors:
            raise ValueError("Direct_jsx timecodes invalidos:\n- " + "\n- ".join(tc_errors))
        jsx_text, spk_notes = normalize_direct_jsx_speakers(jsx_text)
        if spk_notes:
            log(f"{row['clip_slug']} | autocorrecciones speaker: {len(spk_notes)}")
        jsx_text, pos_notes = normalize_direct_jsx_pos_scale(jsx_text)
        if pos_notes:
            log(f"{row['clip_slug']} | autocorrecciones pos/scale: {len(pos_notes)}")
        jsx_text = harden_direct_jsx_runtime(jsx_text)
        jsx_errors = validate_direct_jsx(jsx_text)
        if jsx_errors:
            raise ValueError("JSX directo invalido de Claude:\n- " + "\n- ".join(jsx_errors))
        jsx_text = enforce_sequence_target(jsx_text, row.get("sequence_name", ""), sequence_mode)
        analysis = extract_analysis_text(raw_text)
        write_output_files(
            settings,
            row,
            raw_text,
            None,
            jsx_text,
            queue_script=queue_script,
            analysis_text=analysis,
        )
        log(f"Clip procesado: {row['clip_slug']} | modo direct_jsx")
        return

    plan = extract_json_block(raw_text)
    errors = validate_plan(plan)
    if errors:
        raise ValueError("Plan invalido de Claude:\n- " + "\n- ".join(errors))
    segments = plan["segments"]
    jsx_text = build_jsx(row["master"], row["offset"], row["fps"], segments)
    jsx_text = strip_sequence_target_block(jsx_text)
    jsx_text = enforce_sequence_target(jsx_text, row.get("sequence_name", ""), sequence_mode)
    write_output_files(settings, row, raw_text, plan, jsx_text, queue_script=queue_script)
    log(f"Clip procesado: {row['clip_slug']} | segmentos: {len(segments)}")


def append_log(settings: Dict[str, Any], text: str) -> None:
    day = dt.datetime.now().strftime("%Y-%m-%d")
    log_path = Path(settings["logs_dir"]) / f"pipeline_{day}.log"
    with log_path.open("a", encoding="utf-8") as f:
        f.write(text + "\n")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Pipeline Mixon2 pasos 1-3")
    p.add_argument("--settings", default="F:/mixon2_notebook/config/settings.json")
    p.add_argument("--manifest", default="F:/mixon2_notebook/config/clips_manifest.csv")
    p.add_argument("--only", default="", help="clip_slug,clip_slug")
    p.add_argument("--skip-fase2", action="store_true")
    p.add_argument("--phase2-only", action="store_true", help="Ejecuta solo Fase 2 y termina")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--no-queue", action="store_true")
    p.add_argument(
        "--sequence-mode",
        choices=["active", "manifest"],
        default="active",
        help="active=secuencia activa, manifest=sequence_name del CSV",
    )
    return p.parse_args()


def main() -> int:
    args = parse_args()

    settings_path = Path(args.settings)
    if not settings_path.exists():
        example = settings_path.parent / "settings.example.json"
        raise FileNotFoundError(
            f"Falta {settings_path}. Copia {example} como settings.json y ajusta rutas."
        )

    settings = load_json(settings_path)
    ensure_dirs(settings)

    if args.phase2_only:
        run_fase2(settings)
        log("Fase 2 only completada.")
        return 0

    manifest_path = Path(args.manifest)
    if not manifest_path.exists():
        example = manifest_path.parent / "clips_manifest.example.csv"
        raise FileNotFoundError(
            f"Falta {manifest_path}. Copia {example} como clips_manifest.csv y completa tus clips."
        )

    prompt_template = read_text(Path(settings["prompt_template"]))

    only = {x.strip() for x in args.only.split(",") if x.strip()}
    rows = [r for r in load_manifest(manifest_path) if r["enabled"]]
    if only:
        rows = [r for r in rows if r["clip_slug"] in only]

    if not rows:
        log("No hay clips habilitados para procesar.")
        return 0

    if settings.get("run_fase2_before_pipeline", True) and not args.skip_fase2:
        run_fase2(settings)

    api_key = os.getenv("ANTHROPIC_API_KEY", "")
    if not args.dry_run and not api_key:
        raise RuntimeError("Falta ANTHROPIC_API_KEY en variables de entorno.")

    processed = 0
    failed = 0
    queue_script = not args.no_queue

    for row in rows:
        try:
            process_clip(
                row=row,
                settings=settings,
                prompt_template=prompt_template,
                api_key=api_key,
                dry_run=args.dry_run,
                queue_script=queue_script,
                sequence_mode=args.sequence_mode,
            )
            processed += 1
        except Exception as exc:
            failed += 1
            err = (
                f"ERROR clip={row['clip_slug']} | {exc}\n"
                f"{traceback.format_exc()}"
            )
            append_log(settings, err)
            log(f"ERROR {row['clip_slug']}: {exc}")

    log(f"Pipeline finalizado | OK: {processed} | ERROR: {failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"FATAL: {e}")
        sys.exit(1)








#!/usr/bin/env python3
"""
Fase 1 para mixon2:
- Lee un TXT con referencias del productor (lineas con tiempo + tema)
- Recorta cada clip desde un master largo
- Guarda mp4 en carpeta ANALISIS
- Genera/actualiza clips_manifest.csv para pipeline pasos 2-3

Formato de referencias soportado (ej):
9 la gran cantidad de goles en el futbol moderno
12 puede ser un partidazo un 0 a 0?
1:24 el ascensor de los hinchas de river
1:42 colapinto no me representa
00:37:11:00 pina chila
01:07:41:00 leo nos sigue

NOTA IMPORTANTE:
- 3 bloques (ej: 1:17:20) se interpretan como HH:MM:SS.
- Si queres usar frames, usa 4 bloques: HH:MM:SS:FF.
"""

from __future__ import annotations

import argparse
import csv
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple


@dataclass
class RefItem:
    anchor_sec: int
    topic: str
    ranges: Optional[List[Tuple[int, int]]] = None


def slugify(text: str) -> str:
    s = text.lower().strip()
    # Normalizacion simple para nombres de archivo
    repl = {
        "á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ñ": "n",
    }
    for k, v in repl.items():
        s = s.replace(k, v)
    s = re.sub(r"[^a-z0-9]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_")
    return s[:60] if s else "clip"


def parse_time_token(token: str, fps: int = 60) -> Optional[int]:
    token = token.strip()

    # HH:MM:SS:FF
    m_hmsf = re.fullmatch(r"(\d{1,2}):(\d{2}):(\d{2}):(\d{2})", token)
    if m_hmsf:
        h, m, s, ff = map(int, m_hmsf.groups())
        if m > 59 or s > 59 or ff >= fps:
            return None
        return (h * 3600) + (m * 60) + s + int(round(ff / fps))

    # HH:MM:SS
    # Regla de negocio: 3 bloques SIEMPRE se leen como hora:minuto:segundo
    # para evitar ambigüedad con clips largos (ej: 1:17:20 = 1h17m20s).
    m_hms = re.fullmatch(r"(\d{1,2}):(\d{2}):(\d{2})", token)
    if m_hms:
        h, m, s = map(int, m_hms.groups())
        if m > 59 or s > 59:
            return None
        return h * 3600 + m * 60 + s

    # MM:SS
    m_ms = re.fullmatch(r"(\d{1,3}):(\d{2})", token)
    if m_ms:
        m, s = map(int, m_ms.groups())
        if s > 59:
            return None
        return m * 60 + s

    # Minutos enteros (ej: 9, 12, 34)
    m_min = re.fullmatch(r"\d{1,3}", token)
    if m_min:
        return int(token) * 60

    return None


def parse_reference_line(line: str) -> Optional[RefItem]:
    raw = line.strip()
    if not raw:
        return None

    # Modo rango explicito (opcional):
    # Ej: "01:03:26 a 01:05:06, 01:06:36 a 01:08:16 pinas en gimnasia"
    # Si existe, se respeta exacto y NO se aplica before/after.
    explicit_ranges: List[Tuple[int, int]] = []
    pos = 0
    while True:
        m_range = re.match(
            r"\s*(\d{1,3}(?::\d{2}){1,3})\s*(?:a|-|hasta)\s*(\d{1,3}(?::\d{2}){1,3})\s*",
            raw[pos:],
            flags=re.IGNORECASE,
        )
        if not m_range:
            break

        start_token = m_range.group(1)
        end_token = m_range.group(2)
        start_sec = parse_time_token(start_token)
        end_sec = parse_time_token(end_token)
        if start_sec is None or end_sec is None or end_sec <= start_sec:
            return None

        explicit_ranges.append((start_sec, end_sec))
        pos += m_range.end()

        # Permite lista de rangos separados por coma.
        m_comma = re.match(r"\s*,\s*", raw[pos:])
        if m_comma:
            pos += m_comma.end()
            continue
        break

    if explicit_ranges:
        topic = raw[pos:].strip(" -,:;()[]\t")
        if not topic:
            topic = "clip"
        return RefItem(anchor_sec=explicit_ranges[0][0], topic=topic, ranges=explicit_ranges)

    # Busca time token al principio:
    # "12 ...", "1:24 ...", "00:12:30 ...", "01:07:41:00 ..."
    m = re.match(r"^(\d{1,3}(?::\d{2}){0,3})\s+(.+)$", raw)
    if not m:
        return None

    token = m.group(1)
    topic = m.group(2).strip()
    sec = parse_time_token(token)
    if sec is None:
        return None

    return RefItem(anchor_sec=sec, topic=topic)


def sec_to_tc_ff(sec: int, fps: int = 60) -> str:
    h = sec // 3600
    rem = sec % 3600
    m = rem // 60
    s = rem % 60
    ff = 0
    return f"{h:02d}:{m:02d}:{s:02d}:{ff:02d}"


def run_ffmpeg_cut(
    ffmpeg_bin: str,
    src_video: Path,
    start_sec: int,
    end_sec: int,
    out_path: Path,
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)

    duration = max(1, end_sec - start_sec)
    cmd = [
        ffmpeg_bin,
        "-y",
        "-ss", str(start_sec),
        "-i", str(src_video),
        "-t", str(duration),
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "19",
        "-c:a", "aac",
        "-b:a", "160k",
        str(out_path),
    ]

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"ffmpeg fallo para {out_path.name}\n"
            f"STDOUT:\n{proc.stdout}\n\nSTDERR:\n{proc.stderr}"
        )


def run_ffmpeg_concat_ranges(
    ffmpeg_bin: str,
    src_video: Path,
    ranges: List[Tuple[int, int]],
    out_path: Path,
) -> None:
    if not ranges:
        raise ValueError("run_ffmpeg_concat_ranges requiere al menos un rango.")
    if len(ranges) == 1:
        run_ffmpeg_cut(ffmpeg_bin, src_video, ranges[0][0], ranges[0][1], out_path)
        return

    tmp_dir = Path(tempfile.mkdtemp(prefix="mixon2_ranges_"))
    try:
        segment_paths: List[Path] = []
        for idx, (start_sec, end_sec) in enumerate(ranges, start=1):
            seg = tmp_dir / f"seg_{idx:02d}.mp4"
            run_ffmpeg_cut(ffmpeg_bin, src_video, start_sec, end_sec, seg)
            segment_paths.append(seg)

        list_file = tmp_dir / "concat_list.txt"
        with list_file.open("w", encoding="utf-8") as f:
            for seg in segment_paths:
                p = str(seg).replace("\\", "/")
                f.write(f"file '{p}'\n")

        out_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            ffmpeg_bin,
            "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", str(list_file),
            "-c", "copy",
            str(out_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            # Fallback a recodificar en caso de incompatibilidad de copy.
            cmd_reencode = [
                ffmpeg_bin,
                "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", str(list_file),
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "19",
                "-c:a", "aac",
                "-b:a", "160k",
                str(out_path),
            ]
            proc2 = subprocess.run(cmd_reencode, capture_output=True, text=True)
            if proc2.returncode != 0:
                raise RuntimeError(
                    f"ffmpeg concat fallo para {out_path.name}\n"
                    f"STDOUT:\n{proc2.stdout}\n\nSTDERR:\n{proc2.stderr}"
                )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def load_refs(path: Path) -> List[RefItem]:
    items: List[RefItem] = []
    for ln in path.read_text(encoding="utf-8", errors="replace").splitlines():
        row = parse_reference_line(ln)
        if row:
            items.append(row)
    return items


def write_manifest(path: Path, rows: List[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["clip_slug", "master", "offset", "tema", "fps", "enabled", "sequence_name"],
        )
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    p = argparse.ArgumentParser(description="Fase 1 mixon2 desde referencias")
    p.add_argument("--master-video", required=True, help="Ruta al video master largo (2h)")
    p.add_argument("--master-name", required=True, help="Nombre del clip master en Premiere, ej: GP 24-4")
    p.add_argument("--refs", required=True, help="TXT con referencias del productor")
    p.add_argument("--analysis-dir", default="F:/Mixon/04 ABRIL/2804/ANALISIS")
    p.add_argument("--manifest", default="F:/mixon2_notebook/config/clips_manifest.csv")
    p.add_argument("--before-sec", type=int, default=12)
    p.add_argument("--after-sec", type=int, default=180)
    p.add_argument("--fps", type=int, default=60)
    p.add_argument("--ffmpeg-bin", default="ffmpeg")
    p.add_argument("--prefix", default="auto")
    p.add_argument("--sequence-prefix", default="SECUENCIA", help="Prefijo para secuencias destino (ej: SECUENCIA)")
    args = p.parse_args()

    src = Path(args.master_video)
    refs = Path(args.refs)
    analysis_dir = Path(args.analysis_dir)
    manifest = Path(args.manifest)

    if not src.exists():
        raise FileNotFoundError(f"No existe master video: {src}")
    if not refs.exists():
        raise FileNotFoundError(f"No existe refs: {refs}")

    items = load_refs(refs)
    if not items:
        raise RuntimeError("No se detectaron lineas de referencia validas con tiempo.")

    manifest_rows: List[dict] = []

    for i, it in enumerate(items, start=1):
        if it.ranges:
            # Rango explicito: se respeta tal cual.
            start = it.ranges[0][0]
            end = it.ranges[-1][1]
        else:
            # Modo ancla legacy: inicio + ventana before/after.
            start = max(0, it.anchor_sec - args.before_sec)
            end = it.anchor_sec + args.after_sec

        tema_slug = slugify(it.topic)
        clip_slug = f"{args.prefix}_clip{i:02d}_{tema_slug}"
        out_mp4 = analysis_dir / f"{clip_slug}.mp4"

        if it.ranges:
            range_preview = " + ".join([f"{a}s->{b}s" for a, b in it.ranges])
            print(f"[{i}/{len(items)}] {clip_slug} | RANGOS: {range_preview}")
            run_ffmpeg_concat_ranges(args.ffmpeg_bin, src, it.ranges, out_mp4)
        else:
            print(f"[{i}/{len(items)}] {clip_slug} | {start}s -> {end}s")
            run_ffmpeg_cut(args.ffmpeg_bin, src, start, end, out_mp4)

        manifest_master = args.master_name
        manifest_offset = sec_to_tc_ff(start, args.fps)
        if it.ranges and len(it.ranges) > 1:
            # Multi-rango en un solo clip: para conservar exactitud temporal en Fase 3,
            # el source debe ser el clip recortado concatenado (no el master largo).
            manifest_master = out_mp4.name
            manifest_offset = "00:00:00:00"

        manifest_rows.append(
            {
                "clip_slug": clip_slug,
                "master": manifest_master,
                "offset": manifest_offset,
                "tema": it.topic,
                "fps": str(args.fps),
                "enabled": "true",
                "sequence_name": f"{args.sequence_prefix} {i:02d}",
            }
        )

    write_manifest(manifest, manifest_rows)
    print("\nListo.")
    print(f"Clips exportados en: {analysis_dir}")
    print(f"Manifest generado: {manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


from faster_whisper import WhisperModel
import os
import sys
import json
import re
import glob

# ─── CONFIGURACIÓN ───────────────────────────────────────────────
model_size = "large-v3-turbo"
MAX_CHARS = 15                    # máx caracteres por subtítulo (UNA sola línea)
DURACION_MIN_SUB = 1.2            # segundos mínimos que dura un subtítulo
ARCHIVO_VOCABULARIO = "vocabulario.txt"   # prompt de contexto para Whisper

# ─── CENSURA ─────────────────────────────────────────────────────
CENSURA_RAICES = {
    r'bolud':    'b-lud',
    r'pelotud':  'p-lotud',
    r'culia':    'c-lia',
    r'conch':    'c-nch',
    r'mierda':   'm-erda',
    r'forro':    'f-rro',
    r'pajero':   'p-jero',
    r'pajer':    'p-jer',
    r'sorete':   's-rete',
    r'soret':    's-ret',
    r'ortiv':    'o-tiv',
    r'orto':     'o-to',
    r'pija':     'p-ja',
    r'puto':     'p-to',
    r'put[aei]': 'p-t',
    r'cagar':    'c-gar',
    r'cagad':    'c-gad',
    r'cagón':    'c-gon',
    r'cagon':    'c-gon',
    r'verga':    'v-rga',
    r'chot[oae]':'ch-t',
    r'garcha':   'g-rcha',
    r'garch':    'g-rch',
    r'caraj':    'c-raj',
    r'carajo':   'c-rajo',
}

_SUFIJOS = r'(?:it[oa]s?|az[oa]s?|cit[oa]s?|[oa]s?|e?s|ón|ona|ones|ísim[oa]s?)?'
_PATTERNS = [rf'({raiz}{_SUFIJOS})' for raiz in CENSURA_RAICES]
CENSURA_REGEX = re.compile('|'.join(_PATTERNS), re.IGNORECASE)


def censurar_palabra_match(match):
    texto_original = match.group(0)
    texto_lower = texto_original.lower()
    for raiz_pattern, reemplazo in CENSURA_RAICES.items():
        m = re.match(rf'^({raiz_pattern})(.*)', texto_lower, re.IGNORECASE)
        if m:
            sufijo = texto_lower[len(m.group(1)):]
            return reemplazo + sufijo
    return texto_original


def censurar_texto(texto):
    return CENSURA_REGEX.sub(censurar_palabra_match, texto)


def detectar_censura_en_palabras(words):
    rangos = []
    for w in words:
        limpia = re.sub(r'[.,\/#!$%\^&\*;:{}=\-_`~()¿?¡!]', '', w.word.lower())
        if CENSURA_REGEX.search(limpia):
            rangos.append({
                'palabra': limpia,
                'start': round(w.start, 3),
                'end': round(w.end, 3),
                'start_srt': format_time(w.start),
                'end_srt': format_time(w.end),
            })
    return rangos


# ─── NÚMEROS A LETRAS ─────────────────────────────────────────────

UNIDADES = {
    '0': 'cero', '1': 'uno', '2': 'dos', '3': 'tres', '4': 'cuatro',
    '5': 'cinco', '6': 'seis', '7': 'siete', '8': 'ocho', '9': 'nueve',
    '10': 'diez', '11': 'once', '12': 'doce', '13': 'trece',
    '14': 'catorce', '15': 'quince', '16': 'dieciseis',
    '17': 'diecisiete', '18': 'dieciocho', '19': 'diecinueve',
    '20': 'veinte', '21': 'veintiuno', '22': 'veintidos',
    '23': 'veintitres', '24': 'veinticuatro', '25': 'veinticinco',
    '26': 'veintiseis', '27': 'veintisiete', '28': 'veintiocho',
    '29': 'veintinueve',
}

DECENAS = {
    '3': 'treinta', '4': 'cuarenta', '5': 'cincuenta',
    '6': 'sesenta', '7': 'setenta', '8': 'ochenta', '9': 'noventa',
}

CENTENAS = {
    '1': 'ciento', '2': 'doscientos', '3': 'trescientos',
    '4': 'cuatrocientos', '5': 'quinientos', '6': 'seiscientos',
    '7': 'setecientos', '8': 'ochocientos', '9': 'novecientos',
}


def numero_a_letras(n):
    if n < 0:
        return 'menos ' + numero_a_letras(-n)
    if n == 0:
        return 'cero'
    if n == 100:
        return 'cien'

    s = str(n)

    if s in UNIDADES:
        return UNIDADES[s]

    if n < 100:
        dec = DECENAS.get(s[0])
        if dec:
            resto = int(s[1])
            if resto == 0:
                return dec
            return f"{dec} y {UNIDADES[s[1]]}"

    if n < 1000:
        cen = CENTENAS.get(s[0])
        resto = int(s[1:])
        if resto == 0:
            return 'cien' if n == 100 else cen
        return f"{cen} {numero_a_letras(resto)}"

    if n < 1000000:
        miles = n // 1000
        resto = n % 1000
        if miles == 1:
            parte_mil = 'mil'
        else:
            parte_mil = f"{numero_a_letras(miles)} mil"
        if resto == 0:
            return parte_mil
        return f"{parte_mil} {numero_a_letras(resto)}"

    return str(n)


def reemplazar_numeros(texto):
    def reemplazo(match):
        num_str = match.group(0)
        try:
            n = int(num_str)
            return numero_a_letras(n)
        except ValueError:
            return num_str
    return re.sub(r'\b\d+\b', reemplazo, texto)


# ─── LIMPIEZA DE TEXTO ───────────────────────────────────────────

def limpiar_texto(texto):
    texto = reemplazar_numeros(texto)
    texto = texto.lower()
    texto = texto.replace('ñ', 'n')
    texto = texto.replace(',', '')
    for signo in ['¿', '?', '¡', '!', '.', ';', ':', '...', '—', '–']:
        texto = texto.replace(signo, '')
    texto = re.sub(r'\s+', ' ', texto).strip()
    return texto


# ─── FORMATO SRT ──────────────────────────────────────────────────

def format_time(seconds):
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    mils = int((seconds - int(seconds)) * 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{mils:03}"


# ─── AGRUPAR PALABRAS → 1 LÍNEA POR SUBTÍTULO ────────────────────

def agrupar_palabras_en_subtitulos(words):
    subtitulos = []
    buf_words = []
    buf_texto = ""

    for w in words:
        palabra = w.word.strip()
        if not palabra:
            continue

        palabra_limpia = limpiar_texto(censurar_texto(palabra))
        if not palabra_limpia:
            continue

        test = f"{buf_texto} {palabra_limpia}".strip() if buf_texto else palabra_limpia

        if len(test) <= MAX_CHARS:
            buf_words.append(w)
            buf_texto = test
        else:
            if buf_words:
                subtitulos.append({
                    'start': buf_words[0].start,
                    'end': buf_words[-1].end,
                    'texto': buf_texto,
                })
            buf_words = [w]
            buf_texto = palabra_limpia

    if buf_words:
        subtitulos.append({
            'start': buf_words[0].start,
            'end': buf_words[-1].end,
            'texto': buf_texto,
        })

    return subtitulos


def ajustar_duracion_minima(subtitulos):
    for i, sub in enumerate(subtitulos):
        dur = sub['end'] - sub['start']
        if dur < DURACION_MIN_SUB:
            nuevo_end = sub['start'] + DURACION_MIN_SUB
            if i + 1 < len(subtitulos):
                nuevo_end = min(nuevo_end, subtitulos[i + 1]['start'])
            sub['end'] = nuevo_end
    return subtitulos


# ─── VOCABULARIO ──────────────────────────────────────────────────

def cargar_vocabulario():
    # Buscar vocabulario.txt en la carpeta del script o en la carpeta actual
    rutas_posibles = [
        ARCHIVO_VOCABULARIO,
        os.path.join(os.path.dirname(os.path.abspath(__file__)), ARCHIVO_VOCABULARIO),
    ]

    ruta_encontrada = None
    for ruta in rutas_posibles:
        if os.path.exists(ruta):
            ruta_encontrada = ruta
            break

    if not ruta_encontrada:
        print(f"⚠️  No se encontró '{ARCHIVO_VOCABULARIO}', transcribiendo sin vocabulario.")
        return None

    with open(ruta_encontrada, "r", encoding="utf-8") as f:
        lineas = f.readlines()

    palabras = []
    for linea in lineas:
        linea = linea.strip()
        if not linea or linea.startswith('#'):
            continue
        for parte in linea.split(','):
            parte = parte.strip()
            if parte:
                palabras.append(parte)

    prompt = ", ".join(palabras[:400])
    print(f"📖 Vocabulario cargado: {len(palabras[:400])} términos")
    return prompt


# ─── PROCESAR UN ARCHIVO ─────────────────────────────────────────

def procesar_archivo(model, archivo_input, carpeta_salida, vocabulario):
    """
    Procesa un solo archivo de audio.
    Genera .srt y _censura.json en la carpeta de salida.
    Retorna dict con stats.
    """
    nombre_base = os.path.splitext(os.path.basename(archivo_input))[0]
    archivo_srt = os.path.join(carpeta_salida, nombre_base + ".srt")
    archivo_censura = os.path.join(carpeta_salida, nombre_base + "_censura.json")

    print(f"\n🎙️  Procesando: {os.path.basename(archivo_input)}")

    # Transcribir
    transcribe_params = {
        'beam_size': 5,
        'language': "es",
        'word_timestamps': True,
    }
    if vocabulario:
        transcribe_params['initial_prompt'] = vocabulario

    segments, info = model.transcribe(archivo_input, **transcribe_params)

    todas_las_palabras = []
    todos_los_rangos_censura = []

    for segment in segments:
        if segment.words:
            todas_las_palabras.extend(segment.words)
            todos_los_rangos_censura.extend(
                detectar_censura_en_palabras(segment.words)
            )

    # Agrupar en subtítulos
    subtitulos = agrupar_palabras_en_subtitulos(todas_las_palabras)
    subtitulos = ajustar_duracion_minima(subtitulos)

    # Escribir SRT
    with open(archivo_srt, "w", encoding="utf-8") as f:
        for i, sub in enumerate(subtitulos):
            texto = sub['texto'].replace('\n', ' ')
            f.write(f"{i+1}\n")
            f.write(f"{format_time(sub['start'])} --> {format_time(sub['end'])}\n")
            f.write(f"{texto}\n")
            f.write(f"\n")

    # Exportar timecodes de censura
    with open(archivo_censura, "w", encoding="utf-8") as f:
        json.dump(todos_los_rangos_censura, f, indent=2, ensure_ascii=False)

    # Stats
    lineas_largas = [sub for sub in subtitulos if len(sub['texto']) > MAX_CHARS]

    print(f"   ✅ {archivo_srt}")
    print(f"      {len(subtitulos)} subtítulos | {len(todos_los_rangos_censura)} censuras | {len(lineas_largas)} líneas largas")

    return {
        'archivo': nombre_base,
        'subtitulos': len(subtitulos),
        'censuras': len(todos_los_rangos_censura),
        'lineas_largas': len(lineas_largas),
    }


# ─── MAIN ─────────────────────────────────────────────────────────

def ejecutar():
    print("=" * 60)
    print("  SUBTITULADOR GIRO PERFECTO")
    print("  Modo individual o en lote")
    print("=" * 60)

    # Detectar modo: ¿hay una carpeta con mp3s o un solo archivo?
    # Prioridad: argumento de línea de comandos > carpeta "mp3" > archivo "audio.mp3"

    archivos_a_procesar = []
    carpeta_salida = "."

    # 1. Argumento de línea de comandos
    if len(sys.argv) > 1:
        ruta = sys.argv[1]
        if os.path.isdir(ruta):
            # Carpeta: procesar todos los mp3/wav/m4a
            archivos_a_procesar = sorted(
                glob.glob(os.path.join(ruta, "*.mp3")) +
                glob.glob(os.path.join(ruta, "*.wav")) +
                glob.glob(os.path.join(ruta, "*.m4a"))
            )
            carpeta_salida = ruta
            print(f"\n📂 Modo LOTE: {ruta}")
        elif os.path.isfile(ruta):
            archivos_a_procesar = [ruta]
            carpeta_salida = os.path.dirname(ruta) or "."
            print(f"\n📄 Modo INDIVIDUAL: {ruta}")

    # 2. Buscar carpeta "mp3" en el directorio actual
    if not archivos_a_procesar and os.path.isdir("mp3"):
        archivos_a_procesar = sorted(
            glob.glob(os.path.join("mp3", "*.mp3")) +
            glob.glob(os.path.join("mp3", "*.wav")) +
            glob.glob(os.path.join("mp3", "*.m4a"))
        )
        carpeta_salida = "mp3"
        print(f"\n📂 Modo LOTE: carpeta 'mp3/'")

    # 3. Archivo individual "audio.mp3"
    if not archivos_a_procesar and os.path.exists("audio.mp3"):
        archivos_a_procesar = ["audio.mp3"]
        carpeta_salida = "."
        print(f"\n📄 Modo INDIVIDUAL: audio.mp3")

    if not archivos_a_procesar:
        print("\n❌ No encontré archivos para procesar.")
        print("   Opciones:")
        print("   • python subtitular.py <carpeta_con_mp3s>")
        print("   • python subtitular.py <archivo.mp3>")
        print("   • Poné los mp3 en una carpeta 'mp3/' al lado del script")
        print("   • Poné un 'audio.mp3' al lado del script")
        return

    print(f"   {len(archivos_a_procesar)} archivo(s) encontrado(s)")
    for a in archivos_a_procesar:
        print(f"   • {os.path.basename(a)}")

    # Cargar vocabulario
    vocabulario = cargar_vocabulario()

    # Cargar modelo (una sola vez para todos los archivos)
    print("\n⌛ Cargando modelo en GPU...")
    model = WhisperModel(model_size, device="cuda", compute_type="float16")
    print("✅ Modelo cargado")

    # Procesar cada archivo
    resultados = []
    for archivo in archivos_a_procesar:
        stats = procesar_archivo(model, archivo, carpeta_salida, vocabulario)
        resultados.append(stats)

    # Resumen final
    print("\n" + "=" * 60)
    print("  RESUMEN")
    print("=" * 60)
    total_subs = sum(r['subtitulos'] for r in resultados)
    total_censuras = sum(r['censuras'] for r in resultados)

    for r in resultados:
        estado = "✅" if r['lineas_largas'] == 0 else f"⚠️ {r['lineas_largas']} largas"
        print(f"  {r['archivo']}: {r['subtitulos']} subs | {r['censuras']} censuras | {estado}")

    print(f"\n  TOTAL: {len(resultados)} archivos → {total_subs} subtítulos | {total_censuras} censuras")
    print(f"  📁 Salida: {os.path.abspath(carpeta_salida)}")
    print("=" * 60)


if __name__ == "__main__":
    ejecutar()

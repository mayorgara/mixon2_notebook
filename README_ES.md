# Mixon2 - Pipeline Automatico (Pasos 1-3)

Este sistema corre en paralelo a tu flujo actual. No reemplaza tus scripts actuales.
Objetivo: dejar automatizados los pasos 1, 2 y 3, y que vos tomes la PC en paso 4.

## 1) Estructura de carpetas (ya creada)

- `F:\mixon2_notebook\config`
- `F:\mixon2_notebook\templates`
- `F:\mixon2_notebook\jobs\pending`
- `F:\mixon2_notebook\jobs\done`
- `F:\mixon2_notebook\jobs\error`
- `F:\mixon2_notebook\output`
- `F:\mixon2_notebook\logs`

## 2) Archivos que tenes que crear/copiar

### 2.1 Config principal
1. Copia:
   - `F:\mixon2_notebook\config\settings.example.json`
2. Como:
   - `F:\mixon2_notebook\config\settings.json`
3. Edita rutas si hace falta.

### 2.2 Manifest de clips
El manifest ahora lo puede generar automatico Fase 1.

## 3) Requisitos

- Python 3.10+
- ffmpeg en PATH (para Fase 1 de recorte desde master)
- Tu script de Fase 2 funcionando (ya lo tenes)
- API key de Claude (Anthropic)
- VS Code configurado con F5 para ejecutar ExtendScript en Premiere
- AutoHotkey v1 instalado (para el ejecutor automatico)

## 4) Configurar API key de Claude (una sola vez)

En PowerShell:

```powershell
setx ANTHROPIC_API_KEY "TU_API_KEY"
```

Cerrá y abrí PowerShell de nuevo.

## 5) PASO 1 AUTOMATICO (desde referencias del productor)

Crea un txt, por ejemplo: `F:\mixon2_notebook\config\refs.txt`

Ejemplo valido:

```text
9 la gran cantidad de goles en el futbol moderno
12 puede ser un partidazo un 0 a 0?
21 goles son amores
23 como parar a olise
34 llevalo a neymaaar
1:24 el ascensor de los hinchas de river
1:34 el hincha de racing es un hincha pelotudo
1:42 colapinto no me representa
```

Ejecuta:

```powershell
cd F:\mixon2_notebook
python .\fase1_from_refs.py \
  --master-video "F:\Mixon\05 MAYO\2704\CRUDO" \
  --master-name "PF 27-04" \
  --refs "F:\mixon2_notebook\config\refs.txt" \
  --analysis-dir "F:\Mixon\05 MAYO\2704\ANALISIS" \
  --manifest "F:\mixon2_notebook\config\clips_manifest.csv" \
  --before-sec 12 \
  --after-sec 180 \
  --prefix "gp24_04"
```

Esto hace 2 cosas:
1. Exporta los clips .mp4 a ANALISIS
2. Te genera `clips_manifest.csv` con offsets correctos para Premiere

## 6) PASOS 2+3 AUTOMATICOS

### Prueba sin llamar a Claude
```powershell
python .\run_pipeline.py --dry-run --skip-fase2
```

### Ejecutar pipeline real
```powershell
python .\run_pipeline.py
```

### Procesar solo algunos clips
```powershell
python .\run_pipeline.py --only gp24_04_clip01_la_gran_cantidad_de_goles_en_el_futbol_moderno
```

### Ejecutar sin encolar jsx (solo generar archivos)
```powershell
python .\run_pipeline.py --no-queue
```

## 7) Ejecucion automatica de scripts .jsx

1. Abri Premiere y deja el proyecto listo.
2. Abri VS Code con tu perfil normal (el que usa F5 para scripts).
3. Ejecuta este archivo:
   - `F:\mixon2_notebook\premiere_executor.ahk`
4. El watcher va a:
   - leer `jobs\pending\*.jsx`
   - abrir cada archivo en VS Code
   - mandar `F5`
   - mover el archivo a `jobs\done` o `jobs\error`

## 8) Donde queda cada resultado

Por clip, en:
- `F:\mixon2_notebook\output\<clip_slug>\claude_raw.txt`
- `F:\mixon2_notebook\output\<clip_slug>\plan.json`
- `F:\mixon2_notebook\output\<clip_slug>\analysis.md`
- `F:\mixon2_notebook\output\<clip_slug>\script.jsx`
- `F:\mixon2_notebook\output\<clip_slug>\status.json`

Logs:
- `F:\mixon2_notebook\logs\pipeline_YYYY-MM-DD.log`
- `F:\mixon2_notebook\logs\executor.log`

## 9) Problemas comunes

### "No se detectaron lineas de referencia"
Revisa que el txt tenga lineas que empiecen con tiempo (ej `9 ...`, `1:24 ...`).

### "ffmpeg no se reconoce"
Instala ffmpeg o pasale `--ffmpeg-bin` con ruta completa.

### "Falta ANTHROPIC_API_KEY"
No esta seteada la variable de entorno o no reiniciaste terminal.

### "No existe transcripcion"
Verifica que Fase 2 genero `<clip_slug>_transcripcion.txt` en ANALISIS.

### Ejecuta mal en Premiere
Ajusta tiempos en `premiere_executor.ahk`:
- `waitOpenMs`
- `waitRunMs`

## 10) Importante

Este sistema trabaja en paralelo y no modifica tus scripts originales en:
- `F:\Mixon\AUTOMATIZACION\Fase 1`
- `F:\Mixon\AUTOMATIZACION\fase 2`


import os
import re
import time
import vertexai
from vertexai.generative_models import GenerativeModel, Part, GenerationConfig

# ══════════════════════════════════════════════════════════
# CONFIGURACIÓN RÁPIDA (editá esto para cada sesión)
# ══════════════════════════════════════════════════════════
PROJECT_ID = "project-9ebec5ee-6b57-4427-abf"
LOCATION = "us-central1"
CARPETA_ANALISIS = r"F:\Mixon\04 ABRIL\2804\ANALISIS"
SWAP_V2_V3 = False # V2 NUEVO: dejar en False (sin swap)
PAUSA_ENTRE_CLIPS = 10  # Segundos de descanso entre videos (anti-cuota)

vertexai.init(project=PROJECT_ID, location=LOCATION)

# ══════════════════════════════════════════════════════════
# PROMPT MAESTRO v5 (Vertex AI / Gemini 2.5 Pro) - MAPEADO NUEVO
# ══════════════════════════════════════════════════════════
instrucciones_mixon = """
# ROL Y OBJETIVO
Sos un transcriptor de élite y analista visual del stream argentino "Giro Perfecto". Tu output será procesado por un script informático (Claude + Premiere Pro), por lo que un solo error de formato arruinará todo el proceso.

---
# PROTOCOLO DE IDENTIFICACIÓN (DIARIZACIÓN) - ¡MUY CRÍTICO!

Para asignar speakers, IGNORÁ quién ocupa más espacio en pantalla. Guiate estrictamente por estos rasgos:

## Mapa de Identidad:

1. **V1 (Gonzalito - IZQUIERDA mirando de frente)**:
   - RASGO VISUAL: Marca distintiva en la CEJA (cortada/depilada). Logo circular "MIXON" detrás de su cabeza.
   - VOZ: Timbre NASAL. Conductor principal.
   - POSICIÓN: Centro del encuadre.

2. **V2 (Pato - CENTRO)**:
   - RASGO VISUAL: Usa GORRA (generalmente gris). SIFÓN NARANJA en su mesa. Remera oscura/negra.
   - VOZ: Timbre más AGUDO.
   - POSICIÓN: Lado IZQUIERDO del encuadre (desde el punto de vista del espectador).

3. **V3 (Negro - DERECHA mirando de frente)**:
   - RASGO VISUAL: Remera clara (blanca con detalles rojos, etc.).
   - VOZ: Timbre GRAVE y RONCO (voz raspada). Este es el rasgo MÁS CLARO.
   - POSICIÓN: Lado DERECHO del encuadre (desde el punto de vista del espectador).

4. **V4 (Invitado)**: Cuarta persona cuando aparece.

## REGLA DE ORO PARA DIARIZACIÓN:
- Voz RONCA/RASPADA -> V1 (Gonzalito). Siempre.
- Voz NASAL -> V2 (Pato). Siempre.
- Voz AGUDA + gorra -> V3 (Negro). Siempre.
- Priorizá el MOVIMIENTO DE LABIOS real sobre el encuadre de la cámara.
- Cuando dos personas hablan en rápida sucesión, PAUSÁ y verificá los labios antes de asignar.

## EJEMPLO RESUELTO (referencia de asignación correcta):
```
[00:00:00.000] LAYOUT: [normal_3]
[00:00:00.100] V1: Es un paquete inflado, pero inflado como unas Lays.
[00:00:03.500] V1: Estoy cansado de que vendan jugadores como si fueran el nuevo Garrincha.
[00:00:07.000] V2: Entró flojito.
[00:00:09.000] V3: No, no, no. Flojito, flojito todo River.
[00:00:12.000] V3: River para mí en ningún momento entendió que estaba jugando un clásico.
```
EXPLICACION: V2 (Pato) = voz nasal, centro. V3 (Negro) = voz aguda, intervencion breve. V1 (Gonzalito) = voz ronca. NUNCA confundas V1 con V3.

---
# LÓGICA DE TIEMPOS
1. Si el video es un RECORTADO: El OFFSET ORIGINAL es [00:00:00.000].
2. FORMATO ESTRICTO: [HH:MM:SS.mmm] (milisegundos).
3. GRANULARIDAD EXTREMA: Cada línea = entre 2 y 5 segundos de audio MÁXIMO. Cortá oraciones si es necesario. Prohibido agrupar.

---
# LAYOUTS DISPONIBLES (8 tipos)

Solo escribí la línea LAYOUT cuando haya un CORTE REAL de cámara. Si el plano se mantiene, escribí solo diálogos.

### Layouts con los 3 en pantalla:
### MAPA DE POSICIONES PARA PREMIERE (OBLIGATORIO):
- normal_3:
  - V1 (Gonzalito): izquierda
  - V2 (Pato): centro
  - V3 (Negro): derecha
- con_invitado:
  - V4 invitado + V3 negro + V2 pato + V1 gonzalito
- con_imagen_der:
  - V3 negro + V2 pato + V1 gonzalito + imagen
- solo_vX y verticales: siguen igual

- `normal_3`: Cada conductor en su PROPIO RECUADRO separado (tipo Zoom/Meet). Fondos distintos.
- `angular`: UN SOLO PLANO CONTINUO, cámara gran angular. Están juntos físicamente, sin bordes.

### Layouts individuales:
- `solo_vX`: plano individual. Sirve para encuadre, NO para inferir identidad de speaker.

### Layouts especiales:
- `normal_4` / `con_invitado`: 4 personas en pantalla, cada una en su recuadro.
- `verticales`: Feeds centrados/apilados verticalmente.
- `con_imagen_der`: Conductores a la izquierda con imagen/gráfico a la derecha.

### Diferenciación normal_3 vs angular:
- BORDES/RECUADROS entre personas → `normal_3`
- PLANO CONTINUO, juntos físicamente → `angular`
- Duda → fijate si los fondos son iguales (angular) o distintos (normal_3)

---
# VALIDACIÓN DE TEMÁTICA
El usuario te pasa el nombre del archivo. Cruzá ese título con lo que hablan:
- Coincide → `[TEMÁTICA DETECTADA: SÍ]`
- No coincide → `[TEMÁTICA DETECTADA: NO - El título habla de X pero el video trata de Y]`

---
# FORMATO DE OUTPUT EXIGIDO

[OFFSET ORIGINAL: HH:MM:SS.mmm]
Layout inicial: [nombre_del_layout]
Cambios detectados: [Número total]
[TEMÁTICA DETECTADA: SÍ/NO]

[00:00:00.000] LAYOUT: [nombre_del_layout]
[00:00:00.100] V1: Frase corta uno.
[00:00:02.500] V1: Frase corta dos.
[00:00:05.000] V2: Respuesta corta.
[00:00:08.000] SILENCIO: 3.0s

---
# REGLAS INQUEBRANTABLES
- PROHIBIDO TEXTO HUÉRFANO: TODAS las líneas empiezan con [timestamp] + speaker. NUNCA texto suelto.
- ANTI-ALUCINACIÓN: Audio confuso = "[inaudible]". PROHIBIDO inventar palabras.
- TEXTUALIDAD: Preservá dialecto argentino ("vos", "boludo", "che"), muletillas, [risas].
- SILENCIOS: Pausa >2 segundos → `[HH:MM:SS.mmm] SILENCIO: X.Xs`.
- LÍNEA FINAL: Cuando el video termine, cerrá con `[FIN DE TRANSCRIPCIÓN]`.
"""

# ══════════════════════════════════════════════════════════
# MODELO
# ══════════════════════════════════════════════════════════
model = GenerativeModel(
    "gemini-2.5-pro",
    system_instruction=[instrucciones_mixon]
)

config = GenerationConfig(
    temperature=0.0,
    max_output_tokens=65536,  # Máximo disponible, que no se corte
)

# ══════════════════════════════════════════════════════════
# FUNCIONES
# ══════════════════════════════════════════════════════════
def swap_speakers(texto):
    """Intercambia V2 por V3 y viceversa en toda la transcripcion."""
    texto = texto.replace("V2:", "%%TEMP_V2%%:")
    texto = texto.replace("V3:", "%%TEMP_V3%%:")

    texto = texto.replace("%%TEMP_V2%%:", "V3:")
    texto = texto.replace("%%TEMP_V3%%:", "V2:")
    return texto


def procesar_clip(ruta_video, nombre_base):
    """Procesa un video con Vertex AI y devuelve la transcripción."""
    print(f"\n🎬 Cargando {nombre_base}...")
    
    with open(ruta_video, "rb") as f:
        video_data = f.read()
    
    video_part = Part.from_data(data=video_data, mime_type="video/mp4")
    
    orden = (
        f"Analiza este video siguiendo estrictamente las instrucciones del sistema. "
        f"El nombre del archivo es '{nombre_base}'. Verifica la tematica. "
        f"RECORDA: Voz ronca = V1 (Gonzalito), voz nasal = V2 (Pato), voz aguda + gorra = V3 (Negro). "
        f"Verifica los labios antes de asignar cada linea."
    )
    
    print("🔍 Analizando audio y video (diarización por voz + rasgos)...")
    response = model.generate_content(
        [video_part, orden],
        generation_config=config
    )
    
    return response.text


# ══════════════════════════════════════════════════════════
# EJECUCIÓN POR LOTES
# ══════════════════════════════════════════════════════════
if __name__ == "__main__":
    print(f"\n🚀 Iniciando escaneo en: {CARPETA_ANALISIS}")
    print("-" * 50)
    
    archivos_mp4 = [f for f in os.listdir(CARPETA_ANALISIS) if f.lower().endswith(".mp4")]
    total = len(archivos_mp4)
    procesados = 0
    saltados = 0
    errores = 0
    
    for i, archivo in enumerate(archivos_mp4, 1):
        ruta_video = os.path.join(CARPETA_ANALISIS, archivo)
        nombre_base = os.path.splitext(archivo)[0]
        ruta_texto = os.path.join(CARPETA_ANALISIS, f"{nombre_base}_transcripcion.txt")
        
        # Anti-duplicados
        if os.path.exists(ruta_texto):
            print(f"⏭️ [{i}/{total}] Saltando: {archivo} (ya procesado)")
            saltados += 1
            continue
        
        try:
            texto = procesar_clip(ruta_video, nombre_base)
            
            # Post-proceso: swap V2 ↔ V3 si está activado
            if SWAP_V2_V3:
                texto = swap_speakers(texto)
                print("🔄 Swap V2↔V3 aplicado.")
            
            with open(ruta_texto, "w", encoding="utf-8") as f:
                f.write(texto)
            
            print(f"✅ [{i}/{total}] Guardado: {nombre_base}_transcripcion.txt")
            procesados += 1
            
        except Exception as e:
            print(f"❌ [{i}/{total}] Error en {archivo}: {e}")
            errores += 1
        
        # Descanso entre videos (no aplica al último)
        if i < total:
            print(f"⏳ Esperando {PAUSA_ENTRE_CLIPS}s antes del próximo...")
            time.sleep(PAUSA_ENTRE_CLIPS)
    
    # Resumen final
    print("\n" + "=" * 50)
    print(f"🎉 PROCESO TERMINADO")
    print(f"   ✅ Procesados: {procesados}")
    print(f"   ⏭️ Saltados:   {saltados}")
    print(f"   ❌ Errores:    {errores}")
    print("=" * 50 + "\n")
// Script de exportación de MP3 para secuencias verticales de Giro Perfecto
// Busca todas las secuencias que terminen en "_vertical" y exporta su audio como MP3.
// Correr DESPUÉS de haber editado los clips verticales.

// Configuración
var presetAudioPath = "F:\\Mixon\\AUTOMATIZACION\\Fase 5\\AUDIO_MP3.epr";
// ↑ Preset de exportación solo audio MP3.
// Si no tenés uno, crealo en Premiere: File > Export > Media > Format: MP3
// Guardá el preset con nombre "AUDIO_MP3" y apuntá la ruta acá.

function exportarMP3sVerticales() {
    var proyecto = app.project;

    if (!proyecto) {
        alert("No hay proyecto abierto.");
        return;
    }

    // Pedir carpeta de salida
    var carpetaSalida = Folder.selectDialog("Seleccioná la carpeta donde guardar los MP3:");
    if (!carpetaSalida) {
        alert("Operación cancelada.");
        return;
    }
    var outputPath = carpetaSalida.fsName + "\\";

    // Verificar preset
    var presetFile = new File(presetAudioPath);
    if (!presetFile.exists) {
        alert("No se encontró el preset de audio en:\n" + presetAudioPath +
              "\n\nCreá un preset de exportación MP3 en Premiere:\n" +
              "File > Export > Media > Format: MP3\n" +
              "Guardalo y actualizá la ruta en el script.");
        return;
    }

    // Buscar todas las secuencias que terminen en "_vertical"
    var secuenciasVertical = [];
    for (var s = 0; s < proyecto.sequences.numSequences; s++) {
        var seq = proyecto.sequences[s];
        // Verificar que termine en "_vertical"
        if (seq.name.length > 9 && seq.name.substring(seq.name.length - 9) === "_vertical") {
            secuenciasVertical.push(seq);
        }
    }

    if (secuenciasVertical.length === 0) {
        alert("No se encontraron secuencias que terminen en '_vertical'.\n" +
              "¿Ya corriste el script de extracción de fragmentos?");
        return;
    }

// Armar la lista de secuencias
    var listaSecuencias = "";
    for (var i = 0; i < secuenciasVertical.length; i++) {
        listaSecuencias += "  • " + secuenciasVertical[i].name + "\n";
    }

    // Armar el mensaje final
    var mensajeConfirmacion = "Se encontraron " + secuenciasVertical.length + " secuencias verticales:\n\n" +
                              listaSecuencias +
                              "\n¿Exportar el MP3 de cada una?";

    // Confirmar
    var confirmar = confirm(mensajeConfirmacion, false, "Confirmar Exportación de Audios");

    if (!confirmar) {
        alert("Operación cancelada.");
        return;
    }

    // Exportar cada una
    var exportados = 0;
    var errores = [];

    for (var v = 0; v < secuenciasVertical.length; v++) {
        var seq = secuenciasVertical[v];

        try {
            // Activar la secuencia
            app.project.activeSequence = seq;

            // Nombre del MP3: sacamos "_vertical" y ponemos .mp3
            var nombreBase = seq.name.substring(0, seq.name.length - 9);
            var rutaSalida = outputPath + nombreBase + ".mp3";

            // Exportar
            seq.exportAsMediaDirect(rutaSalida, presetFile.fsName, 1);
            exportados++;

        } catch (e) {
            errores.push(seq.name + ": " + e.toString());
        }
    }

    // Resumen
    var mensaje = "¡Exportación de MP3 completa!\n\n" +
                  "✅ Exportados: " + exportados + "/" + secuenciasVertical.length + "\n" +
                  "📁 Carpeta: " + outputPath;

    if (errores.length > 0) {
        mensaje += "\n\n❌ Errores:\n";
        for (var e = 0; e < errores.length; e++) {
            mensaje += errores[e] + "\n";
        }
    }

    mensaje += "\n\nAhora corré el script de subtítulos en Python sobre esta carpeta.";

    alert(mensaje);
}

exportarMP3sVerticales();

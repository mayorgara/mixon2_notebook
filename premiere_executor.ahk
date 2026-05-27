; AutoHotkey v1
; Executor automatico Mixon2: cuando llega un .jsx de Claude, lo ejecuta en Premiere via VS Code launch config.
; Requisitos:
; 1) Premiere abierto
; 2) Extension Adobe ExtendScript Debugger instalada en VS Code
; 3) F:\mixon2_notebook\.vscode\launch.json presente

#NoEnv
#SingleInstance Force
SetTitleMatchMode, 2
SetWorkingDir, %A_ScriptDir%

rootDir := "F:\mixon2_notebook"
pendingDir := rootDir . "\\jobs\\pending"
doneDir    := rootDir . "\\jobs\\done"
errorDir   := rootDir . "\\jobs\\error"
runnerFile := rootDir . "\\runner\\current.jsx"
logFile    := rootDir . "\\logs\\executor.log"

waitOpenMs := 3500
waitRunMs  := 9000

FileCreateDir, %pendingDir%
FileCreateDir, %doneDir%
FileCreateDir, %errorDir%
FileCreateDir, %rootDir%\runner

if !FileExist(runnerFile) {
    FileAppend, (function(){})();`n, %runnerFile%
}

log(msg) {
    global logFile
    FormatTime, ts, , yyyy-MM-dd HH:mm:ss
    FileAppend, [%ts%] %msg%`n, %logFile%
}

ensureVsCodeWorkspaceOpen() {
    global rootDir, waitOpenMs

    ; Abrir workspace de mixon2 (una sola ventana reutilizable)
    Run, code "%rootDir%",, UseErrorLevel
    if (ErrorLevel) {
        log("No pude abrir VS Code workspace")
        return false
    }

    WinWaitActive, ahk_exe Code.exe,, 8
    if ErrorLevel {
        log("VS Code no quedo activo")
        return false
    }

    Sleep, %waitOpenMs%
    return true
}

runCurrentJsxInPremiere() {
    global waitRunMs

    ; Camino robusto: no escribir texto en paleta.
    ; Ejecuta config activa con F5.
    Send, ^+d
    Sleep, 300
    Send, {F5}

    Sleep, %waitRunMs%
    return true
}

moveFileSafe(src, destDir) {
    SplitPath, src, name
    dest := destDir . "\\" . name

    if FileExist(dest) {
        FormatTime, ts2, , yyyyMMdd_HHmmss
        dest := destDir . "\\" . ts2 . "_" . name
    }

    FileMove, %src%, %dest%, 1
    return !ErrorLevel
}

processOneScript(fullPath) {
    global runnerFile

    if !FileExist(fullPath) {
        log("No existe archivo pending: " . fullPath)
        return false
    }

    ; Copiar script actual al archivo fijo que apunta launch.json
    FileCopy, %fullPath%, %runnerFile%, 1
    if (ErrorLevel) {
        log("No pude copiar a runner/current.jsx: " . fullPath)
        return false
    }

    if !ensureVsCodeWorkspaceOpen() {
        return false
    }

    if !runCurrentJsxInPremiere() {
        return false
    }

    return true
}

log("Executor iniciado (modo auto-run)")

Loop {
    found := false

    Loop, Files, %pendingDir%\*.jsx
    {
        found := true
        current := A_LoopFileFullPath
        log("Procesando: " . current)

        ok := processOneScript(current)
        if (ok) {
            moved := moveFileSafe(current, doneDir)
            if (moved)
                log("OK -> done: " . current)
            else
                log("No pude mover a done: " . current)
        } else {
            moved2 := moveFileSafe(current, errorDir)
            if (moved2)
                log("ERROR -> error: " . current)
            else
                log("No pude mover a error: " . current)
        }

        Sleep, 1200
    }

    if (!found) {
        Sleep, 2500
    }
}


' MetaCluster — launcher silent (sem janela CMD).
' Atalho do desktop e do menu iniciar apontam pra este VBS.
' Ele invoca pythonw.exe (sem console) com MetaCluster.py.
'
' Se Python crashar/exit != 0, mostra popup de erro pro user.

Option Explicit

Dim sh, fso, here, pyw, py, mc, exitCode, logPath

Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

' Descobre a pasta deste script (cwd da execucao)
here = fso.GetParentFolderName(WScript.ScriptFullName)
mc = """" & here & "\MetaCluster.py"""
logPath = here & "\boot.log"

' 1) Python embedded incluido no setup
pyw = here & "\python\pythonw.exe"
py = here & "\python\python.exe"

sh.CurrentDirectory = here

' Roda SINCRONO (3o arg = True) pra capturar exit code.
' Se exit != 0 (erro), mostra popup.
On Error Resume Next
exitCode = -1

If fso.FileExists(pyw) Then
    exitCode = sh.Run("""" & pyw & """ " & mc, 0, True)
ElseIf fso.FileExists(py) Then
    exitCode = sh.Run("""" & py & """ " & mc, 0, True)
Else
    ' pythonw do PATH
    exitCode = sh.Run("pythonw " & mc, 0, True)
    If Err.Number <> 0 Then
        Err.Clear
        ' python normal do PATH (ultimo recurso, com janela)
        exitCode = sh.Run("python " & mc, 0, True)
        If Err.Number <> 0 Then
            MsgBox "Python nao encontrado no PATH." & vbCrLf & _
                   "Instale Python 3.10+ de python.org e marque " & _
                   """Add to PATH"".", vbCritical, "MetaCluster"
            WScript.Quit 1
        End If
    End If
End If

' Se Python saiu com erro (exit != 0 e exit != 1), mostra log
' (exit 1 e usado pra blocked screen normal — nao alarma).
If exitCode > 1 Then
    Dim msg
    msg = "MetaCluster fechou com erro (exit " & exitCode & ")." & vbCrLf & vbCrLf
    If fso.FileExists(logPath) Then
        Dim f, content, i, lines, lineCount
        Set f = fso.OpenTextFile(logPath, 1)
        content = f.ReadAll
        f.Close
        ' Pega ultimas 20 linhas
        lines = Split(content, vbCrLf)
        lineCount = UBound(lines)
        Dim startIdx
        If lineCount > 20 Then
            startIdx = lineCount - 20
        Else
            startIdx = 0
        End If
        msg = msg & "Ultimas linhas do boot.log:" & vbCrLf & vbCrLf
        For i = startIdx To lineCount
            msg = msg & lines(i) & vbCrLf
        Next
    Else
        msg = msg & "boot.log nao encontrado em " & logPath
    End If
    MsgBox msg, vbExclamation, "MetaCluster"
End If

WScript.Quit exitCode

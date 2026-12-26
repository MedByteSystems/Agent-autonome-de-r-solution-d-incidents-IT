@echo off
setlocal
cd /d "%~dp0"
if not exist "AIMS\start.py" goto :error
if not exist ".venv\Scripts\python.exe" (
    py -3.11 -m venv ".venv"
    if errorlevel 1 goto :error
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r "AIMS\requirements.txt"
if errorlevel 1 goto :error
if not exist "AIMS\.env" (
    copy /Y "AIMS\.env.example" "AIMS\.env" >nul
    if errorlevel 1 goto :error
    echo Configuration creee dans AIMS\.env. Renseignez ce fichier pour activer votre fournisseur, puis relancez ARI.
)
".venv\Scripts\python.exe" "AIMS\start.py" %*
if errorlevel 1 goto :error
exit /b 0
:error
echo Impossible de demarrer ARI. Consultez le message ci-dessus.
pause
exit /b 1

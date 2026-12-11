@echo off
chcp 65001 >nul
cd /d "%~dp0.."
call .venv\Scripts\activate.bat
pip install -q -U kaggle six
echo === Treino do reconhecedor dos pets no Kaggle (GPU gratis) ===
python -m pets_agent treinar %*
echo.
pause

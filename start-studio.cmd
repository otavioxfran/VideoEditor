@echo off
cd /d "%~dp0"
rem Raw recordings live here (read-only). Define SOURCE_VIDEOS_DIR beforehand to use another folder.
if not defined SOURCE_VIDEOS_DIR set "SOURCE_VIDEOS_DIR=D:\Videos"
rem Whisper weights live on D: so the system SSD does not fill up.
if not defined HF_HOME set "HF_HOME=D:\HuggingFace"
python cli.py studio
pause

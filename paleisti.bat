@echo off
title Darbo saugos sistema
cd /d "%~dp0"
python programa.py > klaida.txt 2>&1
echo Baigta. Ziurek klaida.txt
pause

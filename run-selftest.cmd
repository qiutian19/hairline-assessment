@echo off
REM 一键回归：两个脚本的全部自检。Windows 双击即可。
setlocal
set PY=python
%PY% --version >nul 2>&1 || (echo [x] 找不到 python，请先安装并加入 PATH & exit /b 2)

echo === 依赖检查 ===
%PY% -c "import numpy, PIL" 2>nul
if errorlevel 1 (
  echo [!] 当前 python 缺少 numpy / Pillow，photo.py 无法运行。
  echo     修复：%PY% -m pip install numpy pillow
  echo     或指定另一个解释器：set PY=C:\path\to\python.exe
  echo.
)

echo === photo.py selftest ===
%PY% "%~dp0scripts\photo.py" selftest
if errorlevel 2 (echo [!] photo.py 因缺少依赖跳过 & goto tail)
if errorlevel 1 (echo [x] photo.py 自检失败 & exit /b 1)

:tail
echo === hairline_check.py selftest ===
%PY% "%~dp0scripts\hairline_check.py" selftest
if errorlevel 1 (echo [x] hairline_check.py 自检失败 & exit /b 1)

echo.
echo [ok] 自检结束。网页自检请打开 web\index.html?selftest=1
endlocal

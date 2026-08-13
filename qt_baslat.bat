@echo off
setlocal
cd /d "%~dp0"

REM --- baslat.bat'in Qt surumu. Iki fark var:
REM ---   1) requirements-qt.txt + qt_main.py kullaniyor
REM ---   2) AYRI bir sanal ortam: .venv-qt
REM --- Ayri olmasi sart. Tek bir .venv paylasilsaydi asagidaki "bagimliliklar
REM --- degisti mi" damgasi (requirements.installed) iki launcher arasinda
REM --- gidip gelirdi: Tk surumunu acmak damgayi requirements.txt yapar, Qt
REM --- surumunu acmak requirements-qt.txt ile karsilastirip "degismis" der ve
REM --- her acilista pip'i bastan calistirirdi.

REM --- Calisan bir Python bul. Var olmasi yetmez: Windows'ta "python" komutu
REM --- cogu zaman Microsoft Store kisayoludur ve hicbir sey calistirmadan
REM --- Store'u acar. Bos bir komut calistirmak onu eliyor.
set "PY="
py -3 -c "pass" >nul 2>&1
if not errorlevel 1 set "PY=py -3"
if defined PY goto have_python

python -c "pass" >nul 2>&1
if not errorlevel 1 set "PY=python"
if defined PY goto have_python

echo.
echo Python bu bilgisayarda bulunamadi.
echo.
echo Python 3.10 veya ustunu su adresten kurun:
echo     https://www.python.org/downloads/
echo Kurulum sirasinda "Add python.exe to PATH" secenegini isaretleyin.
echo Sonra bu dosyayi tekrar calistirin.
echo.
pause
exit /b 1

:have_python
REM --- Tamamlanma isareti .venv-qt klasoru degil, pythonw.exe: yarida kesilen
REM --- bir kurulum klasoru geride birakir ve aksi halde her acilisi kilitlerdi.
if not exist ".venv-qt\Scripts\pythonw.exe" goto first_run

REM --- Ortam var ama yeni bir paket ekleyen bir surumden eski olabilir. Bu
REM --- kontrol olmadan bir guncelleme pip'i tamamen atlar, yeni bagimlilik hic
REM --- gelmez ve ona ihtiyac duyan ozellik sessizce hicbir sey yapmaz --
REM --- teshis edilmesi en zor hata turu. fc, damga dosyasi hic yokken de
REM --- basarisiz olur; mevcut her kurulum tam olarak o durumda.
fc /b requirements-qt.txt ".venv-qt\requirements.installed" >nul 2>&1
if not errorlevel 1 goto run
echo.
echo Bagimliliklar son calistirmadan beri degismis. Guncelleniyor...
echo.
".venv-qt\Scripts\python.exe" -m pip install -r requirements-qt.txt
if errorlevel 1 goto setup_failed
copy /y requirements-qt.txt ".venv-qt\requirements.installed" >nul
goto run

:first_run
echo.
echo Ilk calistirma: yerel bir Python ortami kuruluyor.
echo PySide6 buyuk bir paket, bu birkac dakika surebilir. Yalnizca bir kez olur.
echo.
%PY% -m venv .venv-qt
if errorlevel 1 goto setup_failed
".venv-qt\Scripts\python.exe" -m pip install -r requirements-qt.txt
if errorlevel 1 goto setup_failed
if not exist ".venv-qt\Scripts\pythonw.exe" goto setup_failed
copy /y requirements-qt.txt ".venv-qt\requirements.installed" >nul
echo.
echo Kurulum tamam. Claude Counter baslatiliyor...

:run
REM --- pythonw.exe (python.exe degil): arkada duran bir widget'in yaninda
REM --- surekli acik bir konsol penceresi durmamali.
start "" ".venv-qt\Scripts\pythonw.exe" qt_main.py
exit /b 0

:setup_failed
echo.
echo Kurulum basarisiz.
echo Internet baglantinizi kontrol edin, .venv-qt klasorunu silin
echo ve bu dosyayi tekrar calistirin.
echo.
pause
exit /b 1

@echo off
rem flash-windows.cmd -- flash the uke Windows kit from a Windows PC.
rem Commands are the upstream order (MuxYang/uke-woa-tools flash.py):
rem   fastboot flash esp esp.img
rem   fastboot -S 256M flash win win.img
rem   fastboot flash boot_b boot-uke-bootb.img
rem Put this next to esp.img / boot-uke-bootb.img / win-img\win.img.7z.*
setlocal
set FASTBOOT=fastboot

where %FASTBOOT% >nul 2>nul || (echo ERROR: fastboot not in PATH & exit /b 1)
if not exist esp.img            (echo ERROR: esp.img missing & exit /b 1)
if not exist boot-uke-bootb.img (echo ERROR: boot-uke-bootb.img missing & exit /b 1)

if not exist win.img (
  if exist win-img\win.img.7z.001 (
    echo Preparing win.img from the compressed kit...
    copy /b win-img\win.img.7z.001+win-img\win.img.7z.002 win.img.7z >nul
    where 7z >nul 2>nul || (echo ERROR: 7-Zip not found - install it or extract win.img.7z manually & exit /b 1)
    7z x -y win.img.7z win.img >nul || (echo ERROR: 7z extraction failed & exit /b 1)
    del win.img.7z
  ) else (
    echo ERROR: neither win.img nor win-img\win.img.7z.001 found & exit /b 1
  )
)

echo Verifying win.img...
certutil -hashfile win.img SHA256 | findstr /i "7a56b78d" >nul
if errorlevel 1 (echo WARNING: win.img hash does not start with 7a56b78d - expected f... check FINAL.sha256)

%FASTBOOT% devices
%FASTBOOT% getvar product 2>&1 | findstr /i uke
if errorlevel 1 echo NOTE: product is not "uke" - make sure this is the Xiaomi Pad 7.

echo [1/3] fastboot flash esp
%FASTBOOT% flash esp esp.img || exit /b 1
echo [2/3] fastboot -S 256M flash win  (takes several minutes)
%FASTBOOT% -S 256M flash win win.img || exit /b 1
echo [3/3] fastboot flash boot_b
%FASTBOOT% flash boot_b boot-uke-bootb.img || exit /b 1

echo.
echo DONE. Switch the slot A-^>B from Android (KernelSU module ksu-uke-boot-windows)
echo and boot. First Windows boot takes 2-4 minutes.
endlocal

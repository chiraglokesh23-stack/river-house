@echo off
setlocal
title River House
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python is not installed. Get it from python.org, then run this file again.
  echo.
  pause
  exit /b 1
)

where cloudflared >nul 2>nul
if errorlevel 1 (
  echo To play with friends online you need one free tool, cloudflared.
  echo Open a terminal and run this once:
  echo.
  echo     winget install Cloudflare.cloudflared
  echo.
  echo Then open a new window and run this file again.
  echo.
  pause
  exit /b 1
)

echo Starting River House...
start "" /b python server.py
timeout /t 2 /nobreak >nul

echo.
echo ------------------------------------------------------------
echo  In a few seconds a link ending in trycloudflare.com appears
echo  below. Open it yourself and send it to your friends.
echo.
echo  Anyone with the link can open the site, so share it only
echo  with people you want to play with.
echo.
echo  Keep this window open while you play. Closing it stops the
echo  game, but open tables are saved for up to a day.
echo  The link is different each time you start.
echo ------------------------------------------------------------
echo.
cloudflared tunnel --url http://localhost:3000
pause

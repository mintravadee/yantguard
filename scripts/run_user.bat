@echo off
rem User mode (YantChat): where employees sign up, sign in and chat with AI.
rem   scripts\run_user.bat                              uses the server address saved earlier
rem   scripts\run_user.bat --server http://it-pc:8000   connect to the company server (remembered)
call "%~dp0run_desktop.bat" --user %*

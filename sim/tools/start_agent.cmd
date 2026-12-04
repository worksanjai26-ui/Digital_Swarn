@echo off
rem Starts the ResQMesh local agent with no console window, so the website can run the simulation.
rem Stop it from Task Manager (pythonw.exe) or by signing out.
start "" pythonw "%~dp0live_agent.py"

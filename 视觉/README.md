# Board Vision

This directory contains a standalone pure OpenCV board-vision app:

- `backend/`: FastAPI + OpenCV backend
- `frontend/`: Vite + React frontend

## Features

- One-click board recalibration
- Automatic board-size detection by counting intersections per side
- Confidence display and total intersection count
- Single black-piece detection with `(row, col)` output

## Start

Backend:

```bash
cd 视觉
python -m venv .venv
.venv\Scripts\activate
pip install -r backend/requirements.txt
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

Frontend:

```bash
cd 视觉/frontend
npm install
npm run dev
```

The frontend uses the Vite proxy to reach `http://127.0.0.1:8000`.

## One-click start

Double-click `start_board_vision.bat`, or run:

```bash
cd 视觉
powershell -ExecutionPolicy Bypass -File .\start_board_vision.ps1
```

The script checks `.venv` and frontend dependencies, then opens two PowerShell windows:

- backend: `http://127.0.0.1:8000`
- frontend: `http://127.0.0.1:5173`

# Paraplanner Platform Demo

Paraplanning workbench: advisor + client management, per-case document extraction,
CCM verification, and (later) SoA generation. Client data is the persistent record
(doubles as CRM). Everything is disk-backed — nothing is lost on restart.

## Structure
```
backend/    FastAPI · disk-backed versioned JSON store · model-routing seam
frontend/   React (Vite) · modular feature folders · Vardhman-style UI
```

## Run (two terminals)

### Backend
```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # (Windows: .venv\Scripts\activate)
pip install -r requirements.txt
cp .env.example .env        # add provider keys when ready
uvicorn app.main:app --reload --port 8001
```

### Frontend
```bash
cd frontend
npm install
cp .env.example .env
npm run dev                 # http://localhost:5173
```


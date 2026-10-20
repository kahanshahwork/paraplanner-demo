# Paraplanner Platform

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
uvicorn app.main:app --reload --port 8000
```

### Frontend
```bash
cd frontend
npm install
cp .env.example .env
npm run dev                 # http://localhost:5173
```

## What works now (Layers 1–4 — comprehension layer COMPLETE)
- Dashboard, Advisors (add/delete), Clients (add/delete/filter by advisor),
  Client detail with cases grouped by year, Case shell.
- Disk-backed persistence: advisors, clients, cases, CCM — all survive restart.
- CCM save = overwrite current + version-counter bump (v1 → v2 …); SoA-time freeze ready.
- Model-routing seam: one interface, one key per provider, user-selected model
  (NVIDIA build + OpenAI), reused by extraction and SoA.

## Comprehension layer (DONE)
1. Render layer — unzip, junk-drop, docs→PDF, xlsx→md, passthrough
2. Comprehension model call — kit shipped whole, model seam, draft CCM + tokens
3. Verify UI — schema-driven dashboard: per-owner sub-sections, inline edit,
   conflict resolver, blank-acknowledge (+ ack-all), add/delete modules & params,
   verbatim goals/observations, approve → versioned CCM
4. CCM store — overwrite-on-save with version counter; SoA-freeze ready

## Next layers
5. Client record view (the CCM as the persistent, browsable client record / CRM)
6. SoA generator

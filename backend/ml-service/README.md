# CivicConnect ML Service

Dedicated FastAPI microservice for CivicConnect AI/ML capabilities.

## Running Locally

1. Activate the existing Python virtual environment from the `backend/` directory:

   **Windows (PowerShell):**
   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```

2. Navigate to `backend/ml-service` and start the service on port `8001`:

   ```powershell
   cd ml-service
   uvicorn app.main:app --host 0.0.0.0 --port 8001 --reload
   ```

3. Test the health endpoint:

   ```powershell
   curl http://localhost:8001/health
   ```

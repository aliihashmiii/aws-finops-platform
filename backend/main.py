"""FastAPI entry point for the Cloud FinOps Control Plane."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend import __version__
from backend.routes import ai, aws, dashboard, kubernetes, university
from backend.university.auth import AuthError

app = FastAPI(title="Cloud FinOps Control Plane", version=__version__, description="AWS, Kubernetes, and AI FinOps visibility and optimization API.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=False, allow_methods=["GET", "PATCH", "POST", "PUT"], allow_headers=["*"])
app.include_router(dashboard.router)
app.include_router(aws.router)
app.include_router(kubernetes.router)
app.include_router(ai.router)
app.include_router(university.router)
app.add_exception_handler(AuthError, university.auth_error_handler)

frontend_dir = Path(__file__).resolve().parents[1] / "frontend"
if frontend_dir.exists():
    app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.main:app", host="127.0.0.1", port=8000, reload=False)

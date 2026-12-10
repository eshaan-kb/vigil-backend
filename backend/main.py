from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from fastapi.responses import FileResponse

from backend.api.routes import router as intelligence_router
from backend.api.comtrade_routes import router as comtrade_router
from backend.api.event_routes import router as event_router
from backend.api.impact_routes import router as impact_router
from backend.api.indicator_routes import router as indicator_router
from backend.api.alert_routes import router as alert_router

app = FastAPI(
    docs_url=None,
    redoc_url=None,
    title="VIGIL Intelligence API",
    description="Live Agricultural Intelligence and Alert System",
    version="0.3.0",
)

app.include_router(intelligence_router)
app.include_router(comtrade_router)
app.include_router(event_router)
app.include_router(impact_router)
app.include_router(indicator_router)
app.include_router(alert_router)

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"

app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")


@app.get("/docs", include_in_schema=False)
async def custom_docs():
    return FileResponse(FRONTEND / "docs.html")



class DemoLogin(BaseModel):
    email: str
    password: str


LANDING_PAGE = (
    FRONTEND / "index.html"
)


@app.get("/", include_in_schema=False)
async def root():
    return FileResponse(LANDING_PAGE)


@app.get("/docs", include_in_schema=False)
async def api_docs_page():
    return FileResponse(FRONTEND / "docs.html")


@app.get("/login", include_in_schema=False)
async def login_page():
    return FileResponse(FRONTEND / "login.html")


@app.get("/markets", include_in_schema=False)
async def markets_page():
    return FileResponse(FRONTEND / "markets.html")


@app.get("/dashboard", include_in_schema=False)
async def dashboard_page():
    return FileResponse(FRONTEND / "dashboard.html")


@app.post("/api/v1/demo-login")
async def demo_login(credentials: DemoLogin):
    if (
        credentials.email != "admin@vigil.ai"
        or credentials.password != "Admin@123"
    ):
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    return {"status": "success", "message": "Demo access granted."}


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "system": "AGRICLOUD",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/api/v1/system")
async def system_info():
    return {
        "name": "AGRICLOUD",
        "module": "Intelligence Backend",
        "internet_intelligence": "active",
        "database": "not_configured",
        "monitoring": "not_configured",
        "official_data_connectors": ["UN Comtrade"],
    }

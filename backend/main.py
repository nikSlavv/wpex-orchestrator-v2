"""
WPEX Orchestrator — FastAPI Entry Point
SaaS multi-tenant VPN dashboard API.
"""
import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from prometheus_fastapi_instrumentator import Instrumentator
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from logger import setup_logging
from database import init_db, migrate_db, ping_db
from auth import router as auth_router, limiter
from servers import router as servers_router
from keys import router as keys_router
from tenants import router as tenants_router
from dashboard_kpi import router as dashboard_router
from relay_proxy import router as relay_proxy_router

from audit import router as audit_router
from zabbix_api import router as zabbix_router, ping_zabbix
from zabbix_traffic import router as zabbix_traffic_router
from zabbix_sender import router as zabbix_sender_router, start_scheduler

# Initialize structured JSON logging
setup_logging()

app = FastAPI(title="WPEX Orchestrator SaaS API", version="3.0")
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Prometheus metrics setup
Instrumentator().instrument(app).expose(app, endpoint="/metrics")

# CORS — allow frontend origin
ALLOWED_ORIGINS = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://localhost:3000,http://localhost").split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

# Register routers
app.include_router(auth_router)
app.include_router(servers_router)
app.include_router(keys_router)
app.include_router(tenants_router)
app.include_router(dashboard_router)
app.include_router(relay_proxy_router)

app.include_router(audit_router)
app.include_router(zabbix_router)
app.include_router(zabbix_traffic_router)
app.include_router(zabbix_sender_router)


@app.on_event("startup")
def startup():
    init_db()
    migrate_db()
    start_scheduler()


@app.get("/api/health")
def health():
    """Deep health check for Kubernetes Liveness/Readiness probes."""
    db_alive = ping_db()
    zabbix_alive = ping_zabbix()
    
    status = "ok" if db_alive and zabbix_alive else "error"
    
    return {
        "status": status,
        "version": "3.0",
        "dependencies": {
            "postgres": "up" if db_alive else "down",
            "zabbix": "up" if zabbix_alive else "down"
        }
    }



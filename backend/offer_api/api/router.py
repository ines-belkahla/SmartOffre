from fastapi import APIRouter

from offer_api.api.routes.auth import router as auth_router
from offer_api.api.routes.admin import router as admin_router
from offer_api.api.routes.health import router as health_router
from offer_api.api.routes.offers import router as offers_router
from offer_api.api.routes.documents import router as documents_router
from offer_api.api.routes.tickets import router as tickets_router

api_router = APIRouter()
api_router.include_router(health_router, tags=["system"])
api_router.include_router(auth_router, tags=["authentication"])
api_router.include_router(offers_router, tags=["offers"])
api_router.include_router(documents_router, tags=["offer documents"])
api_router.include_router(tickets_router, tags=["tickets"])
api_router.include_router(admin_router, tags=["administration"])

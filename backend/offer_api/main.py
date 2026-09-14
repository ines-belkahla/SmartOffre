import json
import logging
from time import monotonic
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from offer_api.core.config import get_settings

get_settings()

from offer_api.api.router import api_router  # noqa: E402 - database names load first


def create_app() -> FastAPI:
    settings = get_settings()
    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
    request_logger = logging.getLogger("offer_api.requests")
    application = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        docs_url="/docs" if settings.environment != "production" else None,
        redoc_url=None,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def log_request(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or str(uuid4())
        started = monotonic()
        try:
            response = await call_next(request)
            status_code = response.status_code
        except Exception:
            status_code = 500
            request_logger.exception(
                json.dumps(
                    {
                        "request_id": request_id,
                        "method": request.method,
                        "path": request.url.path,
                        "status": status_code,
                        "duration_ms": round((monotonic() - started) * 1000, 2),
                    }
                )
            )
            raise
        response.headers["X-Request-ID"] = request_id
        payload = json.dumps(
            {
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status": status_code,
                "duration_ms": round((monotonic() - started) * 1000, 2),
            }
        )
        (request_logger.error if status_code >= 500 else request_logger.info)(payload)
        return response

    application.include_router(api_router, prefix=settings.api_v1_prefix)
    return application


app = create_app()

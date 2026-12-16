from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.config import settings
from backend.routes.auth import router as auth_router
from backend.routes.documents import router as documents_router
from backend.routes.progress import router as progress_router
from backend.routes.search import router as search_router
from backend.routes.summary import router as summary_router
from backend.routes.workspaces import router as workspaces_router

app = FastAPI(title="Saransh")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(workspaces_router)
app.include_router(documents_router)
app.include_router(progress_router)
app.include_router(summary_router)
app.include_router(search_router)


@app.get("/")
def root():
    return {"message": "Saransh API is running"}


@app.get("/health")
def health():
    return {"status": "healthy"}

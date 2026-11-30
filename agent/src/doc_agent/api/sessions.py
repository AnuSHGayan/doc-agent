"""Chat session endpoints."""

from fastapi import APIRouter, status

from doc_agent.api.deps import RepositoryDep
from doc_agent.api.schemas import ErrorOut, SessionOut

router = APIRouter(prefix="/sessions", tags=["sessions"])


@router.post("", status_code=status.HTTP_201_CREATED)
def create_session(repo: RepositoryDep) -> SessionOut:
    """Start a new chat session."""
    return SessionOut.of(repo.create_session())


@router.get("/{session_id}", responses={404: {"model": ErrorOut}})
def get_session(session_id: str, repo: RepositoryDep) -> SessionOut:
    """Fetch a session."""
    return SessionOut.of(repo.get_session(session_id))

from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, status

from backend.app.schemas.sessions import CreatedSession, Session


router = APIRouter()


def require_session(request: Request, session_id: str) -> Session:
    session = request.app.state.sessions.get(session_id)

    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found.",
        )

    return session


@router.post("/sessions", response_model=CreatedSession, status_code=status.HTTP_201_CREATED)
async def create_session(request: Request) -> CreatedSession:
    session_id = uuid4().hex
    request.app.state.sessions[session_id] = Session(session_id=session_id)
    return CreatedSession(session_id=session_id)


@router.get("/sessions/{session_id}", response_model=Session)
async def get_session(session_id: str, request: Request) -> Session:
    return require_session(request, session_id)

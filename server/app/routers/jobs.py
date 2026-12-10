from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import require_auth
from app.models import Job
from app.serialize import job_out
from app.services.jobs import cancel_job
from app.services.settings_store import get_value, set_values

router = APIRouter(prefix="/api/jobs")


class PauseIn(BaseModel):
    paused: bool


@router.get("/pause")
def read_pause(response: Response, session: Session = Depends(require_auth)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return {"paused": bool(get_value(session, "renders_paused"))}


@router.put("/pause")
def write_pause(body: PauseIn, response: Response, session: Session = Depends(require_auth)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    set_values(session, {"renders_paused": body.paused})
    return {"paused": bool(body.paused)}


@router.post("/{job_id}/cancel")
def cancel(job_id: int, response: Response, session: Session = Depends(require_auth)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    try:
        cancel_job(session, job)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return job_out(session, job)


@router.get("/{job_id}")
def get_job(job_id: int, response: Response, session: Session = Depends(require_auth)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job_out(session, job)


@router.get("")
def list_jobs(active: bool = False, session: Session = Depends(require_auth)) -> list[dict]:
    stmt = select(Job).order_by(Job.id.desc()).limit(50)
    if active:
        stmt = select(Job).where(Job.status.in_(("queued", "running"))).order_by(Job.id.asc())
    return [job_out(session, job) for job in session.scalars(stmt).all()]

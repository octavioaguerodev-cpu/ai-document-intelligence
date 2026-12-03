from __future__ import annotations

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import JSONResponse

from app.deps import client_key, get_reviewer, get_session, get_state, trace_id
from app.enums import DocumentStatus
from app.models import Document
from app.repository import count_documents, get_document, list_documents
from app.services import export as export_service
from app.services.ingest import UploadRejected, ingest_upload
from app.services.jobs import process_document_job
from app.services.metrics import load_eval_report, operational_snapshot
from app.services.pdf import PdfError, render_page_png
from app.services.review import (
    ApprovalBlocked,
    ReviewError,
    apply_corrections,
    approve,
    reject,
)
from app.services.security import verify_signed_path
from app.state import AppState

from . import schemas
from .presenters import detail as build_detail
from .presenters import summary as build_summary

router = APIRouter(prefix="/api")

RETRYABLE = {
    DocumentStatus.NEEDS_REVIEW.value,
    DocumentStatus.FAILED.value,
    DocumentStatus.REJECTED.value,
}


def _schedule(
    state: AppState,
    background: BackgroundTasks,
    *,
    document_id: str,
    trace: str,
    actor: str = "system",
) -> None:
    background.add_task(
        process_document_job,
        db=state.db,
        settings=state.settings,
        storage=state.storage,
        provider=state.provider,
        document_id=document_id,
        trace_id=trace,
        actor=actor,
    )


def _get_or_404(session, document_id: str) -> Document:
    document = get_document(session, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return document


def _review_error(exc: ReviewError) -> HTTPException:
    if isinstance(exc, ApprovalBlocked):
        return HTTPException(
            status_code=422,
            detail={
                "message": str(exc),
                "flags": [flag.model_dump(mode="json") for flag in exc.report.flags],
            },
        )
    return HTTPException(status_code=409, detail=str(exc))


@router.post("/documents", status_code=201, response_model=schemas.UploadResponse)
def upload_document(
    request: Request,
    background: BackgroundTasks,
    file: UploadFile = File(...),
    state: AppState = Depends(get_state),
    session=Depends(get_session),
    reviewer: str = Depends(get_reviewer),
):
    if not state.upload_limiter.allow(client_key(request)):
        raise HTTPException(status_code=429, detail="Too many uploads. Try again shortly.")
    trace = trace_id(request)

    content = file.file.read(state.settings.max_upload_bytes + 1)
    try:
        document, duplicate = ingest_upload(
            session,
            filename=file.filename,
            content_type=file.content_type,
            data=content,
            settings=state.settings,
            storage=state.storage,
            actor=reviewer,
            trace_id=trace,
        )
    except UploadRejected as exc:
        raise HTTPException(
            status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}
        ) from exc

    session.commit()
    if not duplicate:
        _schedule(state, background, document_id=document.id, trace=trace, actor="system")

    return JSONResponse(
        status_code=200 if duplicate else 201,
        content={
            "id": document.id,
            "status": document.status,
            "duplicate": duplicate,
            "detail_url": f"/api/documents/{document.id}",
        },
    )


@router.get("/documents", response_model=schemas.DocumentList)
def list_document_rows(
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
    state: AppState = Depends(get_state),
    session=Depends(get_session),
):
    limit = max(1, min(limit, 200))
    if status and status not in {item.value for item in DocumentStatus}:
        raise HTTPException(status_code=422, detail="Unknown status filter.")
    documents = list_documents(session, status=status, limit=limit, offset=offset)
    return {
        "items": [build_summary(document) for document in documents],
        "total": count_documents(session, status=status),
        "limit": limit,
        "offset": offset,
    }


@router.get("/documents/{document_id}", response_model=schemas.DocumentDetail)
def get_document_detail(
    document_id: str,
    state: AppState = Depends(get_state),
    session=Depends(get_session),
):
    document = _get_or_404(session, document_id)
    return build_detail(session, document, state.settings)


@router.post("/documents/{document_id}/retry", status_code=202)
def retry_document(
    document_id: str,
    request: Request,
    background: BackgroundTasks,
    state: AppState = Depends(get_state),
    session=Depends(get_session),
    reviewer: str = Depends(get_reviewer),
):
    document = _get_or_404(session, document_id)
    if document.status not in RETRYABLE:
        raise HTTPException(
            status_code=409, detail=f"Cannot retry a document in status {document.status!r}."
        )
    trace = trace_id(request)
    _audit_retry(session, document, reviewer, trace)
    session.commit()
    _schedule(state, background, document_id=document.id, trace=trace, actor=reviewer)
    return JSONResponse(
        status_code=202,
        content={"id": document.id, "accepted": True, "detail_url": f"/api/documents/{document.id}"},
    )


def _audit_retry(session, document: Document, reviewer: str, trace: str) -> None:
    from app.services import audit

    audit.record(
        session,
        event_type="retry_requested",
        document_id=document.id,
        actor=reviewer,
        details={"attempts_so_far": len(document.extractions)},
        trace_id=trace,
    )


@router.put("/documents/{document_id}/review", response_model=schemas.DocumentDetail)
def save_corrections(
    document_id: str,
    payload: schemas.CorrectionRequest,
    request: Request,
    state: AppState = Depends(get_state),
    session=Depends(get_session),
    reviewer: str = Depends(get_reviewer),
):
    document = _get_or_404(session, document_id)
    try:
        apply_corrections(
            session,
            document,
            settings=state.settings,
            reviewer=reviewer,
            payload=payload.data,
            notes=payload.notes,
            trace_id=trace_id(request),
        )
    except ReviewError as exc:
        raise _review_error(exc) from exc
    session.commit()
    session.expire_all()
    document = _get_or_404(session, document_id)
    return build_detail(session, document, state.settings)


@router.post("/documents/{document_id}/approve", response_model=schemas.DocumentDetail)
def approve_document(
    document_id: str,
    payload: schemas.ApprovalRequest,
    request: Request,
    state: AppState = Depends(get_state),
    session=Depends(get_session),
    reviewer: str = Depends(get_reviewer),
):
    document = _get_or_404(session, document_id)
    try:
        if payload.data:
            apply_corrections(
                session,
                document,
                settings=state.settings,
                reviewer=reviewer,
                payload=payload.data,
                notes=payload.notes,
                trace_id=trace_id(request),
            )
        approve(
            session,
            document,
            settings=state.settings,
            reviewer=reviewer,
            force=payload.force,
            force_reason=payload.force_reason,
            notes=payload.notes,
            trace_id=trace_id(request),
        )
    except ReviewError as exc:
        raise _review_error(exc) from exc
    session.commit()
    session.expire_all()
    document = _get_or_404(session, document_id)
    return build_detail(session, document, state.settings)


@router.post("/documents/{document_id}/reject", response_model=schemas.DocumentDetail)
def reject_document(
    document_id: str,
    payload: schemas.RejectionRequest,
    request: Request,
    state: AppState = Depends(get_state),
    session=Depends(get_session),
    reviewer: str = Depends(get_reviewer),
):
    document = _get_or_404(session, document_id)
    try:
        reject(
            session,
            document,
            reviewer=reviewer,
            reason=payload.reason,
            trace_id=trace_id(request),
        )
    except ReviewError as exc:
        raise _review_error(exc) from exc
    session.commit()
    session.expire_all()
    document = _get_or_404(session, document_id)
    return build_detail(session, document, state.settings)


@router.get("/documents/{document_id}/audit")
def get_audit(
    document_id: str,
    state: AppState = Depends(get_state),
    session=Depends(get_session),
):
    from app.repository import audit_events

    document = _get_or_404(session, document_id)
    return [
        {
            "event_type": event.event_type,
            "actor": event.actor,
            "details": event.details,
            "created_at": event.created_at.isoformat() + "Z",
        }
        for event in audit_events(session, document.id)
    ]


def _verify(state: AppState, document_id: str, resource: str, exp: int, sig: str) -> None:
    if not verify_signed_path(state.settings.secret_key, document_id, resource, exp, sig):
        raise HTTPException(status_code=403, detail="Invalid or expired link.")


@router.get("/documents/{document_id}/file")
def download_file(
    document_id: str,
    exp: int,
    sig: str,
    state: AppState = Depends(get_state),
    session=Depends(get_session),
):
    _verify(state, document_id, "file", exp, sig)
    document = _get_or_404(session, document_id)
    try:
        content = state.storage.read(document.storage_key)
    except OSError as exc:
        raise HTTPException(status_code=410, detail="Stored file is no longer available.") from exc
    if len(content) > 64 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Document too large to serve inline.")
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{document.original_filename}"',
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/documents/{document_id}/pages/{page_number}.png")
def page_image(
    document_id: str,
    page_number: int,
    exp: int,
    sig: str,
    fields: str | None = None,
    state: AppState = Depends(get_state),
    session=Depends(get_session),
):
    resource = f"pages/{page_number}.png"
    _verify(state, document_id, resource, exp, sig)
    document = _get_or_404(session, document_id)
    try:
        content = state.storage.read(document.storage_key)
    except OSError as exc:
        raise HTTPException(status_code=410, detail="Stored file is no longer available.") from exc

    highlights: list[list[float]] = []
    extraction = document.active_extraction
    evidence = (document.review.corrected_data if document.review and document.review.corrected_data else None) or (
        extraction.normalized_data if extraction else {}
    )
    evidence = (evidence or {}).get("field_evidence") or {}
    for field in (fields or "").split(","):
        field = field.strip()
        if not field:
            continue
        bbox = (evidence.get(field) or {}).get("bbox")
        if bbox:
            highlights.append(bbox)
    try:
        image = render_page_png(content, page_number, highlights=highlights)
    except PdfError as exc:
        raise HTTPException(status_code=422, detail=exc.message) from exc
    return Response(
        content=image,
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.get("/export.csv")
def export_csv(state: AppState = Depends(get_state), session=Depends(get_session)):
    rows = export_service.approved_rows(session)
    body = export_service.to_csv(rows)
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="approved_invoices.csv"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/export.json")
def export_json(state: AppState = Depends(get_state), session=Depends(get_session)):
    rows = export_service.approved_rows(session)
    body = export_service.to_json(rows)
    return Response(
        content=body,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="approved_invoices.json"'},
    )


@router.get("/metrics")
def metrics(state: AppState = Depends(get_state), session=Depends(get_session)):
    return {
        "operational": operational_snapshot(session),
        "evaluation": load_eval_report(state.settings.eval_report_path),
        "provider": {
            "name": getattr(state.provider, "name", "unknown"),
            "model": getattr(state.provider, "model", "unknown"),
        },
    }

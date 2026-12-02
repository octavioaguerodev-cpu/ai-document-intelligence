from __future__ import annotations

from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.api.presenters import detail as build_detail
from app.deps import get_session, get_state, trace_id
from app.enums import DocumentStatus
from app.repository import count_documents, get_document, list_documents, status_counts
from app.services import audit
from app.services import export as export_service
from app.services.ingest import UploadRejected, ingest_upload
from app.services.jobs import process_document_job
from app.services.metrics import load_eval_report, operational_snapshot
from app.services.normalization import canonical_amount, parse_amount, parse_date
from app.services.review import (
    ApprovalBlocked,
    ReviewError,
    apply_corrections,
    approve,
    reject,
)
from app.state import TEMPLATES_DIR, AppState

router = APIRouter()

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

STATUS_LABELS = {
    DocumentStatus.UPLOADED.value: "Subido",
    DocumentStatus.PROCESSING.value: "Procesando",
    DocumentStatus.NEEDS_REVIEW.value: "Para revisar",
    DocumentStatus.APPROVED.value: "Aprobado",
    DocumentStatus.REJECTED.value: "Rechazado",
    DocumentStatus.FAILED.value: "Falló",
}


def format_money(value: object) -> str:
    if value in (None, ""):
        return "—"
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return str(value)
    text = f"{amount:,.2f}"
    return text.replace(",", "\u00a0").replace(".", ",").replace("\u00a0", ".")


def format_confidence(value: object) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    return f"{round(number * 100)}%"


templates.env.filters["money"] = format_money
templates.env.filters["confidence"] = format_confidence
templates.env.globals["status_labels"] = STATUS_LABELS

TEXT_FIELDS = ("supplier_name", "supplier_tax_id", "invoice_number", "invoice_type", "currency")
DATE_FIELDS = ("issue_date", "due_date")
AMOUNT_FIELDS = ("net_amount", "total_amount")


def _context(request: Request, **extra: object) -> dict[str, object]:
    state: AppState = request.app.state.ctx
    context: dict[str, object] = {
        "request": request,
        "settings": state.settings,
        "provider_name": getattr(state.provider, "name", "unknown"),
        "provider_model": getattr(state.provider, "model", "unknown"),
        "mock_mode": state.settings.mock_mode,
        "notice": request.query_params.get("notice"),
        "error": request.query_params.get("error"),
    }
    context.update(extra)
    return context


def _redirect(path: str, **params: str) -> RedirectResponse:
    clean = {key: value for key, value in params.items() if value}
    url = f"{path}?{urlencode(clean)}" if clean else path
    return RedirectResponse(url, status_code=303)


async def _form_patch(request: Request) -> dict[str, object]:
    form = await request.form()
    patch: dict[str, object] = {}
    invalid: list[str] = []

    for field in TEXT_FIELDS:
        value = (form.get(field) or "").strip()
        patch[field] = value or None

    for field in DATE_FIELDS:
        raw = (form.get(field) or "").strip()
        if not raw:
            patch[field] = None
            continue
        parsed = parse_date(raw)
        if parsed is None:
            invalid.append(field)
        patch[field] = parsed.isoformat() if parsed else None

    for field in AMOUNT_FIELDS:
        raw = (form.get(field) or "").strip()
        if not raw:
            patch[field] = None
            continue
        parsed_amount = parse_amount(raw)
        if parsed_amount is None:
            invalid.append(field)
        patch[field] = canonical_amount(parsed_amount) if parsed_amount is not None else None

    if invalid:
        raise ReviewError("Valores inválidos en: " + ", ".join(invalid))
    return patch


@router.get("/", response_class=HTMLResponse)
def index(
    request: Request,
    status: str | None = None,
    session=Depends(get_session),
    state: AppState = Depends(get_state),
):
    if status and status not in {item.value for item in DocumentStatus}:
        status = None
    documents = list_documents(session, status=status, limit=100)
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context=_context(
            request,
            documents=[build_summary_row(document) for document in documents],
            counts=status_counts(session),
            total=count_documents(session),
            active_status=status or "all",
        ),
    )


def build_summary_row(document) -> dict[str, object]:
    from app.api.presenters import summary

    row = summary(document)
    row["status_label"] = STATUS_LABELS.get(str(row["status"]), str(row["status"]))
    return row


@router.post("/documents")
async def upload_from_web(
    request: Request,
    background: BackgroundTasks,
    session=Depends(get_session),
    state: AppState = Depends(get_state),
):
    form = await request.form()
    upload = form.get("file")
    try:
        if upload is None or not hasattr(upload, "read"):
            raise UploadRejected("empty_file", "Seleccioná un archivo PDF.", 400)
        content = await upload.read(state.settings.max_upload_bytes + 1)
        document, duplicate = ingest_upload(
            session,
            filename=getattr(upload, "filename", None),
            content_type=getattr(upload, "content_type", None),
            data=content,
            settings=state.settings,
            storage=state.storage,
            actor=state.settings.reviewer_name,
            trace_id=trace_id(request),
        )
        session.commit()
    except UploadRejected as exc:
        return _redirect("/", error=exc.message)

    if duplicate:
        return _redirect(f"/documents/{document.id}", notice="Ese archivo ya estaba cargado.")

    background.add_task(
        process_document_job,
        db=state.db,
        settings=state.settings,
        storage=state.storage,
        provider=state.provider,
        document_id=document.id,
        trace_id=trace_id(request),
        actor="system",
    )
    return _redirect(f"/documents/{document.id}", notice="Documento subido. Procesando…")


@router.get("/documents/{document_id}", response_class=HTMLResponse)
def document_view(
    request: Request,
    document_id: str,
    session=Depends(get_session),
    state: AppState = Depends(get_state),
):
    document = get_document(session, document_id)
    if document is None:
        return templates.TemplateResponse(
            request=request,
            name="not_found.html",
            context=_context(request),
            status_code=404,
        )
    detail = build_detail(session, document, state.settings)
    return templates.TemplateResponse(
        request=request,
        name="document.html",
        context=_context(request, **detail_context(request, detail)),
    )


def detail_context(request: Request, detail: dict[str, object]) -> dict[str, object]:
    data = detail.get("effective_data") or {}
    validation = detail.get("validation") or {}
    flags = validation.get("flags") or []
    flag_fields = {flag.get("field") for flag in flags if flag.get("field")}
    field_evidence = (data.get("field_evidence") if isinstance(data, dict) else None) or {}
    confidence = (data.get("confidence") if isinstance(data, dict) else None) or {}
    return {
        "detail": detail,
        "status_label": STATUS_LABELS.get(str(detail.get("status")), str(detail.get("status"))),
        "data": data,
        "flags": flags,
        "flag_fields": flag_fields,
        "totals": validation.get("totals") or {},
        "field_evidence": field_evidence,
        "confidence": confidence,
        "page_links": detail.get("page_links") or {},
        "review": detail.get("review") or {},
        "audit": detail.get("audit") or [],
        "approvable": detail.get("approvable", False),
    }


@router.post("/documents/{document_id}/review")
async def save_review(
    request: Request,
    document_id: str,
    session=Depends(get_session),
    state: AppState = Depends(get_state),
):
    document = get_document(session, document_id)
    if document is None:
        return _redirect("/", error="Documento no encontrado.")
    try:
        patch = await _form_patch(request)
        apply_corrections(
            session,
            document,
            settings=state.settings,
            reviewer=state.settings.reviewer_name,
            payload=patch,
            notes=(await request.form()).get("notes"),
            trace_id=trace_id(request),
        )
        session.commit()
    except ReviewError as exc:
        if request.headers.get("HX-Request"):
            detail = build_detail(session, document, state.settings)
            return templates.TemplateResponse(
                request=request,
                name="partials/review_panel.html",
                context=_context(request, **detail_context(request, detail), error=str(exc)),
            )
        return _redirect(f"/documents/{document_id}", error=str(exc))

    if request.headers.get("HX-Request"):
        session.expire_all()
        document = get_document(session, document_id)
        detail = build_detail(session, document, state.settings)
        return templates.TemplateResponse(
            request=request,
            name="partials/review_panel.html",
            context=_context(
                request, **detail_context(request, detail), notice="Correcciones guardadas."
            ),
        )
    return _redirect(f"/documents/{document_id}", notice="Correcciones guardadas.")


@router.post("/documents/{document_id}/approve")
async def approve_from_web(
    request: Request,
    document_id: str,
    session=Depends(get_session),
    state: AppState = Depends(get_state),
):
    document = get_document(session, document_id)
    if document is None:
        return _redirect("/", error="Documento no encontrado.")
    form = await request.form()
    try:
        patch = await _form_patch(request)
        apply_corrections(
            session,
            document,
            settings=state.settings,
            reviewer=state.settings.reviewer_name,
            payload=patch,
            notes=form.get("notes"),
            trace_id=trace_id(request),
        )
        approve(
            session,
            document,
            settings=state.settings,
            reviewer=state.settings.reviewer_name,
            force=bool(form.get("force")),
            force_reason=(form.get("force_reason") or "").strip() or None,
            trace_id=trace_id(request),
        )
        session.commit()
    except ApprovalBlocked:
        return _redirect(
            f"/documents/{document_id}",
            error="No se puede aprobar: hay errores bloqueantes. Corregí los datos o forzá la aprobación con un motivo.",
        )
    except ReviewError as exc:
        return _redirect(f"/documents/{document_id}", error=str(exc))
    return _redirect(f"/documents/{document_id}", notice="Documento aprobado.")


@router.post("/documents/{document_id}/reject")
async def reject_from_web(
    request: Request,
    document_id: str,
    session=Depends(get_session),
    state: AppState = Depends(get_state),
):
    document = get_document(session, document_id)
    if document is None:
        return _redirect("/", error="Documento no encontrado.")
    form = await request.form()
    try:
        reject(
            session,
            document,
            reviewer=state.settings.reviewer_name,
            reason=(form.get("reason") or "").strip(),
            trace_id=trace_id(request),
        )
        session.commit()
    except ReviewError as exc:
        return _redirect(f"/documents/{document_id}", error=str(exc))
    return _redirect(f"/documents/{document_id}", notice="Documento rechazado.")


@router.post("/documents/{document_id}/retry")
def retry_from_web(
    request: Request,
    document_id: str,
    background: BackgroundTasks,
    session=Depends(get_session),
    state: AppState = Depends(get_state),
):
    document = get_document(session, document_id)
    if document is None:
        return _redirect("/", error="Documento no encontrado.")
    if document.status not in {
        DocumentStatus.NEEDS_REVIEW.value,
        DocumentStatus.FAILED.value,
        DocumentStatus.REJECTED.value,
    }:
        return _redirect(
            f"/documents/{document_id}",
            error="No se puede reintentar en el estado actual.",
        )
    audit.record(
        session,
        event_type="retry_requested",
        document_id=document.id,
        actor=state.settings.reviewer_name,
        details={"attempts_so_far": len(document.extractions)},
        trace_id=trace_id(request),
    )
    session.commit()
    background.add_task(
        process_document_job,
        db=state.db,
        settings=state.settings,
        storage=state.storage,
        provider=state.provider,
        document_id=document.id,
        trace_id=trace_id(request),
        actor=state.settings.reviewer_name,
    )
    return _redirect(f"/documents/{document_id}", notice="Reintentando extracción…")


@router.get("/metrics", response_class=HTMLResponse)
def metrics_view(
    request: Request,
    session=Depends(get_session),
    state: AppState = Depends(get_state),
):
    return templates.TemplateResponse(
        request=request,
        name="metrics.html",
        context=_context(
            request,
            operational=operational_snapshot(session),
            evaluation=load_eval_report(state.settings.eval_report_path),
            exported_count=len(export_service.approved_rows(session)),
        ),
    )


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"request": request, "error": None, "next": request.query_params.get("next", "/")},
    )


@router.post("/login")
async def login_submit(request: Request):
    import hmac

    state: AppState = request.app.state.ctx
    form = await request.form()
    token = (form.get("token") or "").strip()
    expected = state.settings.auth_token or ""
    if not expected or not hmac.compare_digest(token, expected):
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"request": request, "error": "Token inválido.", "next": "/"},
            status_code=401,
        )
    response = RedirectResponse((form.get("next") or "/"), status_code=303)
    response.set_cookie(
        "di_auth",
        token,
        httponly=True,
        samesite="lax",
        secure=state.settings.environment == "production",
        max_age=8 * 3600,
    )
    return response


@router.post("/logout")
def logout() -> RedirectResponse:
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie("di_auth")
    return response

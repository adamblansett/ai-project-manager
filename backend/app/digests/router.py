from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit_event
from app.core.database import get_db
from app.core.llm import LLMRequest, LLMRouter
from app.digests.models import StakeholderDigest

router = APIRouter(prefix="/digests", tags=["digests"])


class DigestDraftIn(BaseModel):
    week_label: str = Field(..., min_length=2, max_length=32)
    rag_status: str = Field(default="AMBER", max_length=16)
    notes: str = Field(..., min_length=5)


class ApproveDigestIn(BaseModel):
    approved_by: str = Field(..., min_length=2, max_length=120)


class DigestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    week_label: str
    rag_status: str
    summary_markdown: str
    status: str
    approved_by: str | None
    approved_at: datetime | None
    published_at: datetime | None
    created_at: datetime


@router.get("", response_model=list[DigestOut])
async def list_digests(db: AsyncSession = Depends(get_db)) -> list[DigestOut]:
    """List executive stakeholder status digests."""
    rows = (
        (
            await db.execute(
                select(StakeholderDigest).order_by(StakeholderDigest.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return [DigestOut.model_validate(r) for r in rows]


@router.post("", response_model=DigestOut, status_code=status.HTTP_201_CREATED)
async def draft_digest(
    payload: DigestDraftIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> DigestOut:
    """Draft an executive status digest pending human PM review."""
    llm_router: LLMRouter = request.app.state.llm_router
    llm_res = await llm_router.generate(
        LLMRequest(
            task="digest_draft",
            system_prompt="You are a Principal Program Manager drafting executive updates.",
            user_prompt=payload.notes,
        )
    )
    digest = StakeholderDigest(
        week_label=payload.week_label.strip(),
        rag_status=payload.rag_status.strip().upper(),
        summary_markdown=f"[{llm_res.provider}] {llm_res.content} — {payload.notes.strip()}",
        status="pending_approval",
    )
    db.add(digest)
    await db.flush()
    await record_audit_event(
        db,
        actor="ai-pm-digest",
        action="digest_drafted",
        entity_type="stakeholder_digest",
        entity_id=digest.id,
        summary=f"Drafted {digest.week_label} digest ({digest.rag_status})",
    )
    await db.commit()
    await db.refresh(digest)
    return DigestOut.model_validate(digest)


@router.post("/{digest_id}/approve", response_model=DigestOut)
async def approve_digest(
    digest_id: str,
    payload: ApproveDigestIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> DigestOut:
    """Grant explicit PM HITL sign-off for publishing an executive digest."""
    digest = (
        await db.execute(select(StakeholderDigest).where(StakeholderDigest.id == digest_id))
    ).scalar_one_or_none()
    if digest is None:
        raise HTTPException(status_code=404, detail="Stakeholder digest not found")
    digest.status = "approved"
    digest.approved_by = payload.approved_by.strip()
    digest.approved_at = datetime.now(UTC)
    await record_audit_event(
        db,
        actor=digest.approved_by,
        action="digest_approved",
        entity_type="stakeholder_digest",
        entity_id=digest.id,
        summary=f"Approved {digest.week_label} executive digest",
    )
    await db.commit()
    await db.refresh(digest)
    request.app.state.telemetry.record_digest_approved()
    return DigestOut.model_validate(digest)


@router.post("/{digest_id}/publish", response_model=DigestOut)
async def publish_digest(
    digest_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> DigestOut:
    """Publish executive status digest; blocks with HTTP 409 if HITL PM sign-off missing."""
    digest = (
        await db.execute(select(StakeholderDigest).where(StakeholderDigest.id == digest_id))
    ).scalar_one_or_none()
    if digest is None:
        raise HTTPException(status_code=404, detail="Stakeholder digest not found")
    if digest.status != "approved" or not digest.approved_by:
        request.app.state.telemetry.record_digest_blocked_409()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "HITL PM approval required before broadcasting stakeholder digest "
                f"'{digest.week_label}'."
            ),
        )
    digest.status = "published"
    digest.published_at = datetime.now(UTC)
    await record_audit_event(
        db,
        actor=digest.approved_by,
        action="digest_published",
        entity_type="stakeholder_digest",
        entity_id=digest.id,
        summary=f"Published {digest.week_label} executive status digest",
    )
    await db.commit()
    await db.refresh(digest)
    request.app.state.telemetry.record_digest_published()
    return DigestOut.model_validate(digest)

"""Video ingestion, processing jobs and evidence access."""

from __future__ import annotations

import uuid

from app.api.deps import CurrentContext, RequestContext
from app.core.config import settings
from app.core.errors import NotFound
from app.models import AIJob, Evidence, Video, VideoForensicsReport
from app.schemas.common import Envelope, ok, paginate
from app.schemas.domain import (
    EvidenceOut,
    EvidenceUrlOut,
    ImageVerificationOut,
    JobOut,
    PlaybackUrlOut,
    ProcessVideoRequest,
    UploadUrlRequest,
    UploadUrlResponse,
    VideoForensicsAnalyzeRequest,
    VideoForensicsBundleOut,
    VideoForensicsReviewRequest,
    VideoForensicsSummaryOut,
    VideoOut,
    VideoReviewHistoryOut,
    VideoVerificationOut,
)
from app.schemas.serializers import (
    evidence_out,
    job_out,
    video_forensics_report_out,
    video_out,
    video_review_out,
    video_verification_check_out,
)
from app.services import video_forensics as forensics_service
from app.services import videos as video_service
from fastapi import APIRouter, Query, Request
from sqlalchemy import func, select

router = APIRouter(tags=["videos"])


@router.post("/videos/upload-url", response_model=Envelope[UploadUrlResponse], status_code=201)
def create_upload_url(
    payload: UploadUrlRequest, request: Request, ctx: RequestContext = CurrentContext
) -> Envelope[UploadUrlResponse]:
    video, upload_url, expires_at = video_service.create_upload_session(ctx, payload)
    return ok(
        UploadUrlResponse(
            video_id=video.id,
            upload_url=upload_url,
            expires_at=expires_at,
            max_bytes=settings.max_upload_bytes,
        ),
        request,
    )


@router.post("/videos/{video_id}/complete-upload", response_model=Envelope[VideoOut])
def complete_upload(
    video_id: uuid.UUID, request: Request, ctx: RequestContext = CurrentContext
) -> Envelope[VideoOut]:
    video = video_service.complete_upload(ctx, video_id)
    return ok(video_out(video), request)


@router.get("/videos", response_model=Envelope[list[VideoOut]])
def list_videos(
    request: Request,
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    camera_id: uuid.UUID | None = Query(default=None),
    ctx: RequestContext = CurrentContext,
) -> Envelope[list[VideoOut]]:
    ctx.require("video:read")
    statement = select(Video)
    count_statement = select(func.count()).select_from(Video)
    if camera_id:
        statement = statement.where(Video.camera_id == camera_id)
        count_statement = count_statement.where(Video.camera_id == camera_id)
    total = int(ctx.session.execute(count_statement).scalar_one())
    rows = ctx.session.execute(
        statement.order_by(Video.created_at.desc()).limit(limit).offset(offset)
    ).scalars()
    return ok([video_out(row) for row in rows], request, pagination=paginate(limit, offset, total))


@router.get("/videos/forensics/summary", response_model=Envelope[VideoForensicsSummaryOut])
def forensics_summary(
    request: Request, ctx: RequestContext = CurrentContext
) -> Envelope[VideoForensicsSummaryOut]:
    ctx.require("video:read")
    rows = ctx.session.execute(
        select(VideoForensicsReport.overall_status, func.count()).group_by(
            VideoForensicsReport.overall_status
        )
    ).all()
    by_status = {str(st.value if hasattr(st, "value") else st): int(cnt) for st, cnt in rows}
    total = sum(by_status.values())
    pending_review = int(
        ctx.session.execute(
            select(func.count())
            .select_from(VideoForensicsReport)
            .where(VideoForensicsReport.human_verdict.is_(None))
        ).scalar_one()
    )
    flagged = (
        by_status.get("ai_indicators_detected", 0)
        + by_status.get("manipulation_indicators_detected", 0)
    )
    return ok(
        VideoForensicsSummaryOut(
            total_reports=total,
            by_overall_status=by_status,
            pending_human_review=pending_review,
            flagged_ai_or_manipulation=flagged,
        ),
        request,
    )


@router.get("/videos/{video_id}", response_model=Envelope[VideoOut])
def get_video(
    video_id: uuid.UUID, request: Request, ctx: RequestContext = CurrentContext
) -> Envelope[VideoOut]:
    ctx.require("video:read")
    video = ctx.session.get(Video, video_id)
    if video is None:
        raise NotFound("Video not found.")
    return ok(video_out(video), request)


@router.post("/videos/{video_id}/process", response_model=Envelope[JobOut])
def process_video(
    video_id: uuid.UUID,
    payload: ProcessVideoRequest,
    request: Request,
    ctx: RequestContext = CurrentContext,
) -> Envelope[JobOut]:
    job = video_service.process_video(ctx, video_id, force=payload.force_reprocess)
    return ok(job_out(job), request)


@router.get("/videos/{video_id}/playback-url", response_model=Envelope[PlaybackUrlOut])
def playback_url(
    video_id: uuid.UUID, request: Request, ctx: RequestContext = CurrentContext
) -> Envelope[PlaybackUrlOut]:
    url = video_service.playback_url(ctx, video_id)
    return ok(
        PlaybackUrlOut(
            video_id=video_id, url=url, expires_in=settings.signed_url_ttl_seconds
        ),
        request,
    )


@router.get("/jobs", response_model=Envelope[list[JobOut]])
def list_jobs(
    request: Request,
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    video_id: uuid.UUID | None = Query(default=None),
    ctx: RequestContext = CurrentContext,
) -> Envelope[list[JobOut]]:
    ctx.require("video:read")
    statement = select(AIJob)
    count_statement = select(func.count()).select_from(AIJob)
    if video_id:
        statement = statement.where(AIJob.video_id == video_id)
        count_statement = count_statement.where(AIJob.video_id == video_id)
    total = int(ctx.session.execute(count_statement).scalar_one())
    rows = ctx.session.execute(
        statement.order_by(AIJob.created_at.desc()).limit(limit).offset(offset)
    ).scalars()
    return ok([job_out(row) for row in rows], request, pagination=paginate(limit, offset, total))


@router.get("/jobs/{job_id}", response_model=Envelope[JobOut])
def get_job(
    job_id: uuid.UUID, request: Request, ctx: RequestContext = CurrentContext
) -> Envelope[JobOut]:
    ctx.require("video:read")
    job = ctx.session.get(AIJob, job_id)
    if job is None:
        raise NotFound("Job not found.")
    return ok(job_out(job), request)


@router.post("/jobs/{job_id}/retry", response_model=Envelope[JobOut])
def retry_job(
    job_id: uuid.UUID, request: Request, ctx: RequestContext = CurrentContext
) -> Envelope[JobOut]:
    job = video_service.retry_job(ctx, job_id)
    return ok(job_out(job), request)


@router.get("/evidence/{evidence_id}", response_model=Envelope[EvidenceOut])
def get_evidence(
    evidence_id: uuid.UUID, request: Request, ctx: RequestContext = CurrentContext
) -> Envelope[EvidenceOut]:
    ctx.require("evidence:read")
    evidence = ctx.session.get(Evidence, evidence_id)
    if evidence is None:
        raise NotFound("Evidence not found.")
    return ok(evidence_out(evidence), request)


@router.get("/evidence/{evidence_id}/url", response_model=Envelope[EvidenceUrlOut])
def evidence_url(
    evidence_id: uuid.UUID, request: Request, ctx: RequestContext = CurrentContext
) -> Envelope[EvidenceUrlOut]:
    url, evidence = video_service.evidence_url(ctx, evidence_id)
    return ok(
        EvidenceUrlOut(
            evidence_id=evidence.id,
            url=url,
            expires_in=settings.signed_url_ttl_seconds,
            content_type=evidence.content_type,
        ),
        request,
    )


# ---------------------------------------------------------------------------
# Evidence authenticity verification endpoints
# ---------------------------------------------------------------------------


@router.get(
    "/videos/{video_id}/verification",
    response_model=Envelope[VideoVerificationOut],
    summary="Advisory video authenticity verification result",
    description=(
        "Returns the stored advisory forensic verification result for a video. "
        "Results are NEVER definitive proof of authenticity. "
        "They are advisory findings to assist human reviewers."
    ),
)
def get_video_verification(
    video_id: uuid.UUID, request: Request, ctx: RequestContext = CurrentContext
) -> Envelope[VideoVerificationOut]:
    """Return the cached verification result for a video upload."""
    ctx.require("video:read")
    video = ctx.session.get(Video, video_id)
    if video is None:
        raise NotFound("Video not found.")

    vr = getattr(video, "verification_result", None)
    if not vr:
        # No result yet — trigger an advisory check and return a pending result.
        return ok(
            VideoVerificationOut(
                file_integrity="pending",
                metadata_status="pending",
                manipulation_assessment="pending",
                ai_generated_screening="inconclusive",
                provenance_status="unverified",
                overall_status="requires_human_review",
                limitations=[
                    "verification_not_yet_run",
                    "process_the_video_to_generate_findings",
                ],
            ),
            request,
        )
    return ok(VideoVerificationOut(**vr), request)


@router.post(
    "/videos/{video_id}/verify",
    response_model=Envelope[VideoVerificationOut],
    summary="Run advisory video authenticity verification",
    description=(
        "Runs the advisory forensic verification pipeline on the stored video. "
        "Results are advisory only and assist human reviewers. "
        "They cannot conclusively prove or disprove authenticity."
    ),
)
def run_video_verification(
    video_id: uuid.UUID, request: Request, ctx: RequestContext = CurrentContext
) -> Envelope[VideoVerificationOut]:
    """Trigger and store advisory verification for a video."""
    ctx.require("video:read")
    result = video_service.run_video_verification(ctx, video_id)
    return ok(VideoVerificationOut(**result), request)


@router.get(
    "/evidence/{evidence_id}/verification",
    response_model=Envelope[ImageVerificationOut],
    summary="Advisory image evidence authenticity result",
    description=(
        "Returns the stored advisory forensic verification result for image evidence. "
        "Results are NEVER definitive proof of authenticity."
    ),
)
def get_evidence_verification(
    evidence_id: uuid.UUID, request: Request, ctx: RequestContext = CurrentContext
) -> Envelope[ImageVerificationOut]:
    """Return the cached image verification result for evidence."""
    ctx.require("evidence:read")
    evidence = ctx.session.get(Evidence, evidence_id)
    if evidence is None:
        raise NotFound("Evidence not found.")

    vr = getattr(evidence, "verification_result", None)
    if not vr:
        return ok(
            ImageVerificationOut(
                file_integrity="pending",
                metadata_status="pending",
                location_status="unverifiable",
                capture_time_status="pending",
                manipulation_assessment="pending",
                ai_generated_screening="inconclusive",
                provenance_status="unverified",
                overall_status="requires_human_review",
                limitations=["verification_not_yet_run"],
            ),
            request,
        )
    return ok(ImageVerificationOut(**vr), request)


@router.get(
    "/videos/{video_id}/forensics",
    response_model=Envelope[VideoForensicsBundleOut],
    summary="Detailed video authenticity and forensic verification report",
)
def get_video_forensics(
    video_id: uuid.UUID, request: Request, ctx: RequestContext = CurrentContext
) -> Envelope[VideoForensicsBundleOut]:
    ctx.require("video:read")
    video, report, checks, reviews = forensics_service.get_forensics_report_bundle(
        ctx.session, video_id=video_id
    )
    bundle = VideoForensicsBundleOut(
        video=video_out(video),
        report=video_forensics_report_out(report) if report is not None else None,
        checks=[video_verification_check_out(row) for row in checks],
        reviews=[video_review_out(row, reviewer_label=label) for row, label in reviews],
    )
    return ok(bundle, request)


@router.post(
    "/videos/{video_id}/forensics/analyze",
    response_model=Envelope[dict],
    summary="Queue or execute forensic authenticity analysis for a video",
)
def analyze_video_forensics_endpoint(
    video_id: uuid.UUID,
    payload: VideoForensicsAnalyzeRequest,
    request: Request,
    ctx: RequestContext = CurrentContext,
) -> Envelope[dict]:
    ctx.require("video:process")
    video = ctx.session.get(Video, video_id)
    if video is None:
        raise NotFound("Video not found.")

    if payload.async_job:
        job = video_service.enqueue_forensics_job(
            ctx,
            video,
            force=payload.force,
            run_visual_check=payload.run_visual_check,
        )
        return ok(
            {
                "mode": "background_job",
                "job_id": str(job.id),
                "status": job.status.value,
                "video_id": str(video.id),
            },
            request,
        )

    result_dict = video_service.run_video_verification(
        ctx, video_id, run_visual_check=payload.run_visual_check
    )
    return ok(
        {
            "mode": "inline",
            "video_id": str(video.id),
            "overall_status": result_dict.get("overall_status"),
        },
        request,
    )


@router.get(
    "/videos/{video_id}/forensics/frames/{frame_number}/url",
    response_model=Envelope[EvidenceUrlOut],
    summary="Signed URL for an extracted forensic keyframe preview",
)
def forensic_frame_download_url(
    video_id: uuid.UUID,
    frame_number: int,
    request: Request,
    ctx: RequestContext = CurrentContext,
) -> Envelope[EvidenceUrlOut]:
    url = video_service.forensic_frame_url(ctx, video_id, frame_number)
    return ok(
        EvidenceUrlOut(
            evidence_id=video_id,
            url=url,
            expires_in=settings.signed_url_ttl_seconds,
            content_type="image/png",
        ),
        request,
    )


@router.post(
    "/videos/{video_id}/forensics/review",
    response_model=Envelope[VideoReviewHistoryOut],
    summary="Submit an authorized human reviewer forensic decision",
)
def review_video_forensics(
    video_id: uuid.UUID,
    payload: VideoForensicsReviewRequest,
    request: Request,
    ctx: RequestContext = CurrentContext,
) -> Envelope[VideoReviewHistoryOut]:
    _report, review_row = forensics_service.submit_forensics_review(
        ctx.session,
        organization_id=ctx.organization_id,
        actor_id=ctx.user_id,
        actor_label=ctx.principal.email,
        permissions=ctx.principal.permissions,
        video_id=video_id,
        decision=payload.decision,
        notes=payload.notes,
        request_id=ctx.request_id,
    )
    return ok(
        video_review_out(review_row, reviewer_label=ctx.principal.full_name or ctx.principal.email),
        request,
    )

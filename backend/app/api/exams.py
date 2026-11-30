from datetime import datetime, timezone
from typing import List, Optional
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, func, select, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user, log_audit_event, require_roles
from app.core.database import get_db
from app.models.exam import Exam, ExamEnrollment, ExamEnrollmentStatus, ExamStatus
from app.models.question import ExamQuestion, Question
from app.models.session import ExamSession
from app.models.response import ExamResponse as ORMExamResponse
from app.models.proctoring_event import ProctoringEvent
from app.models.review_case import ReviewCase, ReviewAction
from app.models.code_submission import CodeSubmission
from app.models.code_test_case import CodeTestCase
from app.models.lab import ExamSeat
from app.models.user import User, UserRole
from app.services.ai_service import ai_service
from app.schemas.exam import (
    ExamCreate,
    ExamDetailResponse,
    ExamEnrollCreate,
    ExamEnrollmentResponse,
    ExamQuestionAssign,
    ExamQuestionDetail,
    ExamResponse,
    ExamUpdate,
)

from pydantic import BaseModel

class AIGenerateRequest(BaseModel):
    syllabus_text: str
    question_count: int = 5


class CohortEnrollmentRequest(BaseModel):
    department: Optional[str] = None
    section: Optional[str] = None
    batch_year: Optional[int] = None

router = APIRouter(prefix="/exams", tags=["Exams"])


def ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@router.post("", response_model=ExamResponse, status_code=status.HTTP_201_CREATED)
async def create_exam(
    exam_in: ExamCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.ADMIN, UserRole.PROCTOR])),
):
    start_utc = ensure_utc(exam_in.start_window)
    end_utc = ensure_utc(exam_in.end_window)
    if end_utc <= start_utc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="end_window must be later than start_window",
        )

    inst_id = exam_in.institution_id or current_user.institution_id

    exam = Exam(
        institution_id=inst_id,
        title=exam_in.title,
        description=exam_in.description,
        duration_minutes=exam_in.duration_minutes,
        start_window=start_utc,
        end_window=end_utc,
        late_entry_minutes=exam_in.late_entry_minutes,
        status=ExamStatus.DRAFT,
        created_by=current_user.id,
    )
    db.add(exam)
    await db.commit()
    await db.refresh(exam)

    await log_audit_event(
        db=db,
        action="EXAM_CREATED",
        resource_type="exam",
        resource_id=str(exam.id),
        details={"title": exam.title, "duration": exam.duration_minutes},
        user_id=current_user.id,
        institution_id=inst_id,
    )
    await db.commit()

    return ExamResponse(
        id=exam.id,
        institution_id=exam.institution_id,
        title=exam.title,
        description=exam.description,
        duration_minutes=exam.duration_minutes,
        start_window=exam.start_window,
        end_window=exam.end_window,
        late_entry_minutes=exam.late_entry_minutes,
        status=exam.status,
        created_by=exam.created_by,
        created_at=exam.created_at,
        updated_at=exam.updated_at,
        total_questions=0,
        total_points=0.0,
    )


async def candidate_may_access_exam(db: AsyncSession, exam: Exam, user: User) -> bool:
    """The rule list_exams applies to candidates: a published exam of their institution (or a
    global one) that is either open (no staff-made enrollments) or that they are enrolled in.

    A candidate without an institution whom staff enrolled may take an institution's exam: staff
    rosters (`_cohort_candidates`) include such candidates, and enrolling them is an explicit choice.
    A self-enrollment never crosses institutions (it requires access first)."""
    if exam.status != ExamStatus.PUBLISHED:
        return False
    enrollment = (await db.execute(select(ExamEnrollment.self_enrolled).where(
        ExamEnrollment.exam_id == exam.id, ExamEnrollment.candidate_id == user.id,
    ))).first()
    if exam.institution_id is not None and exam.institution_id != user.institution_id:
        staff_enrolled = enrollment is not None and not enrollment.self_enrolled
        return staff_enrolled and user.institution_id is None
    if enrollment:
        return True
    restricted = (await db.execute(select(ExamEnrollment.id).where(
        ExamEnrollment.exam_id == exam.id, ExamEnrollment.self_enrolled.is_(False),
    ).limit(1))).first()
    return restricted is None


@router.get("", response_model=List[ExamResponse])
async def list_exams(
    status_filter: Optional[ExamStatus] = Query(None, alias="status"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(Exam).options(
        selectinload(Exam.exam_questions).selectinload(ExamQuestion.question)
    )

    if current_user.role == UserRole.CANDIDATE:
        # Candidates MUST only see exams with PUBLISHED status
        query = query.where(Exam.status == ExamStatus.PUBLISHED)

        enrollment_query = select(ExamEnrollment.exam_id).where(
            ExamEnrollment.candidate_id == current_user.id
        )
        enrolled_res = await db.execute(enrollment_query)
        enrolled_exam_ids = [row[0] for row in enrolled_res.all()]

        # An exam is restricted once staff enroll candidates in it; self-enrollments in an
        # open exam must not hide it from everyone else.
        any_enrollment_subquery = select(ExamEnrollment.exam_id).where(ExamEnrollment.self_enrolled.is_(False))

        if enrolled_exam_ids:
            query = query.where(
                (Exam.id.in_(enrolled_exam_ids)) | (~Exam.id.in_(any_enrollment_subquery))
            )
        else:
            query = query.where(~Exam.id.in_(any_enrollment_subquery))

    if status_filter:
        query = query.where(Exam.status == status_filter)

    if current_user.institution_id:
        query = query.where(
            (Exam.institution_id == current_user.institution_id)
            | (Exam.institution_id.is_(None))
        )

    query = query.order_by(Exam.created_at.desc())
    result = await db.execute(query)
    exams = result.scalars().all()

    output = []
    for exam in exams:
        eqs = exam.exam_questions or []
        tot_pts = sum(
            (eq.points_override if eq.points_override is not None else (eq.question.points if eq.question else 0.0))
            for eq in eqs
        )
        output.append(
            ExamResponse(
                id=exam.id,
                institution_id=exam.institution_id,
                title=exam.title,
                description=exam.description,
                duration_minutes=exam.duration_minutes,
                start_window=exam.start_window,
                end_window=exam.end_window,
                late_entry_minutes=exam.late_entry_minutes,
                status=exam.status,
                created_by=exam.created_by,
                created_at=exam.created_at,
                updated_at=exam.updated_at,
                total_questions=len(eqs),
                total_points=float(tot_pts),
            )
        )
    return output


@router.get("/{exam_id}", response_model=ExamDetailResponse)
async def get_exam(
    exam_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = (
        select(Exam)
        .options(selectinload(Exam.exam_questions).selectinload(ExamQuestion.question))
        .where(Exam.id == exam_id)
    )
    result = await db.execute(query)
    exam = result.scalar_one_or_none()

    if not exam:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Exam not found",
        )

    # Candidate check - strictly require PUBLISHED status
    is_candidate = current_user.role == UserRole.CANDIDATE
    if is_candidate and exam.status != ExamStatus.PUBLISHED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Exam is currently unpublished or in draft mode and not accessible to candidates",
        )
    if is_candidate and not await candidate_may_access_exam(db, exam, current_user):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")

    assigned = []
    tot_pts = 0.0
    for eq in exam.exam_questions:
        q = eq.question
        pts = eq.points_override if eq.points_override is not None else (q.points if q else 0.0)
        tot_pts += pts
        if q and not is_candidate:
            # Candidates get question content only through their exam session, once the exam
            # has started; the details page shows counts and points only.
            assigned.append(
                ExamQuestionDetail(
                    question_id=q.id,
                    order_index=eq.order_index,
                    points_override=eq.points_override,
                    title=q.title,
                    type=q.type.value,
                    points=float(pts),
                    options=q.options,
                    correct_answer=None if current_user.role == UserRole.CANDIDATE else q.correct_answer,
                )
            )

    return ExamDetailResponse(
        id=exam.id,
        institution_id=exam.institution_id,
        title=exam.title,
        description=exam.description,
        duration_minutes=exam.duration_minutes,
        start_window=exam.start_window,
        end_window=exam.end_window,
        late_entry_minutes=exam.late_entry_minutes,
        status=exam.status,
        created_by=exam.created_by,
        created_at=exam.created_at,
        updated_at=exam.updated_at,
        total_questions=len(exam.exam_questions),
        total_points=float(tot_pts),
        assigned_questions=assigned,
    )


@router.put("/{exam_id}", response_model=ExamResponse)
async def update_exam(
    exam_id: uuid.UUID,
    exam_in: ExamUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.ADMIN, UserRole.PROCTOR])),
):
    query = (
        select(Exam)
        .options(selectinload(Exam.exam_questions).selectinload(ExamQuestion.question))
        .where(Exam.id == exam_id)
    )
    result = await db.execute(query)
    exam = result.scalar_one_or_none()

    if not exam:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Exam not found",
        )

    if exam_in.title is not None:
        exam.title = exam_in.title
    if exam_in.description is not None:
        exam.description = exam_in.description
    if exam_in.duration_minutes is not None:
        exam.duration_minutes = exam_in.duration_minutes
    if exam_in.start_window is not None:
        exam.start_window = ensure_utc(exam_in.start_window)
    if exam_in.end_window is not None:
        exam.end_window = ensure_utc(exam_in.end_window)
    if exam_in.late_entry_minutes is not None:
        exam.late_entry_minutes = exam_in.late_entry_minutes
    if exam_in.status is not None:
        exam.status = exam_in.status

    if ensure_utc(exam.end_window) <= ensure_utc(exam.start_window):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="end_window must be later than start_window",
        )

    exam.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(exam)

    eqs = exam.exam_questions or []
    tot_pts = sum(
        (eq.points_override if eq.points_override is not None else (eq.question.points if eq.question else 0.0))
        for eq in eqs
    )

    return ExamResponse(
        id=exam.id,
        institution_id=exam.institution_id,
        title=exam.title,
        description=exam.description,
        duration_minutes=exam.duration_minutes,
        start_window=exam.start_window,
        end_window=exam.end_window,
        late_entry_minutes=exam.late_entry_minutes,
        status=exam.status,
        created_by=exam.created_by,
        created_at=exam.created_at,
        updated_at=exam.updated_at,
        total_questions=len(eqs),
        total_points=float(tot_pts),
    )


@router.delete("/{exam_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_exam(
    exam_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.ADMIN, UserRole.PROCTOR])),
):
    query = select(Exam).where(Exam.id == exam_id)
    result = await db.execute(query)
    exam = result.scalar_one_or_none()

    if not exam:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Exam not found",
        )

    # Clean up dependent child objects explicitly to avoid foreign key errors or ORM greenlet async load failures
    await db.execute(delete(ExamQuestion).where(ExamQuestion.exam_id == exam_id))
    await db.execute(delete(ExamEnrollment).where(ExamEnrollment.exam_id == exam_id))

    session_ids_res = await db.execute(select(ExamSession.id).where(ExamSession.exam_id == exam_id))
    session_ids = session_ids_res.scalars().all()

    if session_ids:
        review_case_ids_res = await db.execute(select(ReviewCase.id).where(ReviewCase.session_id.in_(session_ids)))
        review_case_ids = review_case_ids_res.scalars().all()
        if review_case_ids:
            await db.execute(delete(ReviewAction).where(ReviewAction.review_case_id.in_(review_case_ids)))
        
        await db.execute(delete(ReviewCase).where(ReviewCase.session_id.in_(session_ids)))
        await db.execute(delete(ProctoringEvent).where(ProctoringEvent.session_id.in_(session_ids)))
        await db.execute(delete(ORMExamResponse).where(ORMExamResponse.session_id.in_(session_ids)))
        await db.execute(delete(ExamSession).where(ExamSession.exam_id == exam_id))

    await db.execute(delete(CodeSubmission).where(CodeSubmission.exam_id == exam_id))
    await db.execute(delete(CodeTestCase).where(CodeTestCase.exam_id == exam_id))
    await db.execute(delete(ExamSeat).where(ExamSeat.exam_id == exam_id))

    await db.execute(delete(Exam).where(Exam.id == exam_id))
    await db.commit()
    return None


@router.post("/{exam_id}/publish", response_model=ExamResponse)
async def publish_exam(
    exam_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.ADMIN, UserRole.PROCTOR])),
):
    query = (
        select(Exam)
        .options(selectinload(Exam.exam_questions).selectinload(ExamQuestion.question))
        .where(Exam.id == exam_id)
    )
    result = await db.execute(query)
    exam = result.scalar_one_or_none()

    if not exam:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Exam not found",
        )

    if not exam.exam_questions:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="no questions assigned to this exam",
        )

    exam.status = ExamStatus.PUBLISHED
    exam.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(exam)

    eqs = exam.exam_questions
    tot_pts = sum(
        (eq.points_override if eq.points_override is not None else (eq.question.points if eq.question else 0.0))
        for eq in eqs
    )

    return ExamResponse(
        id=exam.id,
        institution_id=exam.institution_id,
        title=exam.title,
        description=exam.description,
        duration_minutes=exam.duration_minutes,
        start_window=exam.start_window,
        end_window=exam.end_window,
        late_entry_minutes=exam.late_entry_minutes,
        status=exam.status,
        created_by=exam.created_by,
        created_at=exam.created_at,
        updated_at=exam.updated_at,
        total_questions=len(eqs),
        total_points=float(tot_pts),
    )


@router.post("/{exam_id}/questions", status_code=status.HTTP_201_CREATED)
async def assign_question_to_exam(
    exam_id: uuid.UUID,
    assign_in: ExamQuestionAssign,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.ADMIN, UserRole.PROCTOR])),
):
    # Verify exam exists
    exam_res = await db.execute(select(Exam).where(Exam.id == exam_id))
    exam = exam_res.scalar_one_or_none()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")

    # Verify question exists
    q_res = await db.execute(select(Question).where(Question.id == assign_in.question_id))
    question = q_res.scalar_one_or_none()
    if not question:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")

    # Check if already assigned
    existing_res = await db.execute(
        select(ExamQuestion).where(
            ExamQuestion.exam_id == exam_id,
            ExamQuestion.question_id == assign_in.question_id,
        )
    )
    existing = existing_res.scalar_one_or_none()
    if existing:
        # Update order or points override
        existing.order_index = assign_in.order_index
        existing.points_override = assign_in.points_override
        await db.commit()
        return {"status": "updated", "exam_id": str(exam_id), "question_id": str(assign_in.question_id)}

    eq = ExamQuestion(
        exam_id=exam_id,
        question_id=assign_in.question_id,
        order_index=assign_in.order_index,
        points_override=assign_in.points_override,
    )
    db.add(eq)
    await db.commit()
    return {"status": "assigned", "exam_id": str(exam_id), "question_id": str(assign_in.question_id)}


@router.delete("/{exam_id}/questions/{question_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_question_from_exam(
    exam_id: uuid.UUID,
    question_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.ADMIN, UserRole.PROCTOR])),
):
    res = await db.execute(
        select(ExamQuestion).where(
            ExamQuestion.exam_id == exam_id,
            ExamQuestion.question_id == question_id,
        )
    )
    eq = res.scalar_one_or_none()
    if not eq:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question assignment not found")

    await db.delete(eq)
    await db.commit()
    return None


@router.post("/{exam_id}/enroll", response_model=List[ExamEnrollmentResponse], status_code=status.HTTP_201_CREATED)
async def enroll_candidates(
    exam_id: uuid.UUID,
    enroll_in: ExamEnrollCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    exam_res = await db.execute(select(Exam).where(Exam.id == exam_id))
    exam = exam_res.scalar_one_or_none()
    if not exam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")

    # If candidate, can only enroll self
    target_ids = enroll_in.candidate_ids if (enroll_in and enroll_in.candidate_ids) else []
    self_enrolling = current_user.role == UserRole.CANDIDATE
    if self_enrolling:
        if not target_ids or target_ids == [current_user.id]:
            target_ids = [current_user.id]
        else:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Candidates may only enroll themselves",
            )
        # Self-enrollment is only for exams the candidate can already see: never a draft, an
        # exam of another institution, or one restricted to a staff-chosen list of candidates.
        if not await candidate_may_access_exam(db, exam, current_user):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found")
    elif not target_ids:
        target_ids = [current_user.id]

    created_enrollments = []
    for cand_id in target_ids:
        # Check user exists
        user_res = await db.execute(select(User).where(User.id == cand_id))
        user = user_res.scalar_one_or_none()
        if not user:
            continue

        # Check existing enrollment
        existing_res = await db.execute(
            select(ExamEnrollment).where(
                ExamEnrollment.exam_id == exam_id,
                ExamEnrollment.candidate_id == cand_id,
            )
        )
        existing = existing_res.scalar_one_or_none()
        if existing:
            created_enrollments.append(existing)
            continue

        enrollment = ExamEnrollment(
            exam_id=exam_id,
            candidate_id=cand_id,
            status=ExamEnrollmentStatus.ENROLLED,
            self_enrolled=self_enrolling,
        )
        db.add(enrollment)
        created_enrollments.append(enrollment)

    try:
        await db.commit()
    except IntegrityError:
        # A concurrent request enrolled some of them first: return the enrollments as they are now.
        await db.rollback()
        return list((await db.execute(
            select(ExamEnrollment).where(ExamEnrollment.exam_id == exam_id, ExamEnrollment.candidate_id.in_(target_ids))
        )).scalars().all())
    for e in created_enrollments:
        await db.refresh(e)

    return created_enrollments


@router.get("/{exam_id}/enrollments", response_model=List[ExamEnrollmentResponse])
async def list_exam_enrollments(
    exam_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.ADMIN, UserRole.PROCTOR])),
):
    query = select(ExamEnrollment).where(ExamEnrollment.exam_id == exam_id)
    result = await db.execute(query)
    return result.scalars().all()


@router.delete("/{exam_id}/enrollments/{candidate_id}", status_code=status.HTTP_200_OK)
async def unenroll_candidate(
    exam_id: uuid.UUID,
    candidate_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.ADMIN, UserRole.PROCTOR])),
):
    """Remove/unenroll a candidate from an exam roster."""
    result = await db.execute(
        select(ExamEnrollment).where(
            ExamEnrollment.exam_id == exam_id,
            ExamEnrollment.candidate_id == candidate_id,
        )
    )
    enrollment = result.scalar_one_or_none()
    if not enrollment:
        raise HTTPException(status_code=404, detail="Candidate enrollment not found")

    await db.delete(enrollment)
    await db.commit()
    return {"status": "success", "message": "Candidate removed from exam roster"}


async def _cohort_candidates(
    exam: Exam,
    db: AsyncSession,
    department: Optional[str],
    section: Optional[str],
    batch_year: Optional[int],
):
    query = select(User).where(User.role == UserRole.CANDIDATE, User.is_active.is_(True))
    if exam.institution_id is not None:
        query = query.where(
            or_(User.institution_id == exam.institution_id, User.institution_id.is_(None))
        )
    if department:
        query = query.where(User.department == department)
    if section:
        query = query.where(User.section == section)
    if batch_year is not None:
        query = query.where(User.batch_year == batch_year)

    users = (await db.execute(query.order_by(User.full_name))).scalars().all()
    enrolled = (
        await db.execute(select(ExamEnrollment.candidate_id).where(ExamEnrollment.exam_id == exam.id))
    ).scalars().all()
    return users, {str(candidate_id) for candidate_id in enrolled}


@router.get("/{exam_id}/cohort-candidates")
async def preview_cohort_candidates(
    exam_id: uuid.UUID,
    department: Optional[str] = None,
    section: Optional[str] = None,
    batch_year: Optional[int] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.ADMIN, UserRole.PROCTOR])),
):
    exam = (await db.execute(select(Exam).where(Exam.id == exam_id))).scalar_one_or_none()
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")
    users, enrolled_ids = await _cohort_candidates(exam, db, department, section, batch_year)
    all_users, _ = await _cohort_candidates(exam, db, None, None, None)
    avail_depts = sorted(list({u.department for u in all_users if u.department}))
    avail_secs = sorted(list({u.section for u in all_users if u.section}))
    avail_years = sorted(list({u.batch_year for u in all_users if u.batch_year is not None}))

    return {
        "total": len(users),
        "already_enrolled": sum(str(user.id) in enrolled_ids for user in users),
        "available_departments": avail_depts,
        "available_sections": avail_secs,
        "available_batch_years": avail_years,
        "candidates": [
            {
                "id": user.id,
                "full_name": user.full_name,
                "email": user.email,
                "department": user.department,
                "section": user.section,
                "batch_year": user.batch_year,
                "enrolled": str(user.id) in enrolled_ids,
            }
            for user in users
        ],
    }


@router.post("/{exam_id}/enroll-cohort", response_model=List[ExamEnrollmentResponse], status_code=status.HTTP_201_CREATED)
async def enroll_cohort(
    exam_id: uuid.UUID,
    payload: CohortEnrollmentRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.ADMIN, UserRole.PROCTOR])),
):
    exam = (await db.execute(select(Exam).where(Exam.id == exam_id))).scalar_one_or_none()
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")
    users, enrolled_ids = await _cohort_candidates(
        exam, db, payload.department, payload.section, payload.batch_year
    )
    new_enrollments = [
        ExamEnrollment(
            exam_id=exam.id,
            candidate_id=user.id,
            status=ExamEnrollmentStatus.ENROLLED,
        )
        for user in users
        if str(user.id) not in enrolled_ids
    ]
    db.add_all(new_enrollments)
    await db.commit()
    for enrollment in new_enrollments:
        await db.refresh(enrollment)
    return new_enrollments

from fastapi import UploadFile, File
import csv
import io
from app.models.question import Question, QuestionType
from app.models.question import ExamQuestion

@router.post("/{exam_id}/questions/bulk-import")
async def bulk_import_questions(
        exam_id: uuid.UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.ADMIN, UserRole.PROCTOR])),
):
    import json
    # Verify exam exists
    exam_res = await db.execute(select(Exam).where(Exam.id == exam_id))
    exam = exam_res.scalar_one_or_none()
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")
        
    if not (file.filename.endswith('.csv') or file.filename.endswith('.json')):
        raise HTTPException(status_code=400, detail="Only CSV or JSON files are supported for bulk import")
        
    content = await file.read()
    try:
        text_content = content.decode('utf-8-sig')
    except:
        text_content = content.decode('latin-1')
        
    questions_data = []
    
    if file.filename.endswith('.json'):
        try:
            questions_data = json.loads(text_content)
            if not isinstance(questions_data, list):
                raise HTTPException(status_code=400, detail="JSON must contain a list of questions")
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Invalid JSON format")
    else:
        csv_reader = csv.DictReader(io.StringIO(text_content))
        for row in csv_reader:
            questions_data.append(row)
    
    questions_added = 0
    for idx, row in enumerate(questions_data):
        # Expected columns: type, title, description, points, difficulty, options, correct_answer
        q_type_str = str(row.get("type", "MCQ_SINGLE")).strip().upper()
        try:
            q_type = QuestionType(q_type_str)
        except ValueError:
            q_type = QuestionType.MCQ_SINGLE
            
        title = str(row.get("title", "Untitled Question")).strip()
        desc = str(row.get("description", title)).strip()
        points_str = str(row.get("points", "1.0")).strip()
        try:
            points = float(points_str)
        except:
            points = 1.0
            
        difficulty = str(row.get("difficulty", "MEDIUM")).strip().upper()
        options = row.get("options")
        if isinstance(options, str) and file.filename.endswith('.csv'):
            try:
                options = json.loads(options)
            except:
                pass
                
        correct_answer = row.get("correct_answer")
        
        # Create Question
        q = Question(
            id=uuid.uuid4(),
            institution_id=current_user.institution_id,
            type=q_type,
            title=title,
            content_rich_text=desc,
            points=points,
            options=options,
            correct_answer=correct_answer,
        )
        db.add(q)
        
        # Link to exam
        eq = ExamQuestion(
            exam_id=exam.id,
            question_id=q.id,
            order_index=idx,
        )
        db.add(eq)
        questions_added += 1
        
    await db.commit()
    return {"status": "success", "message": f"Successfully imported {questions_added} questions"}

@router.post("/{exam_id}/generate-ai")
async def generate_ai_questions(
    exam_id: uuid.UUID,
    request: AIGenerateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.ADMIN, UserRole.PROCTOR]))
):
    """Generates questions using AI based on provided syllabus/topics and attaches them to the exam."""
    
    # Verify exam exists and belongs to institution
    result = await db.execute(select(Exam).where(Exam.id == exam_id, Exam.institution_id == current_user.institution_id))
    exam = result.scalar_one_or_none()
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")

    try:
        questions_data = await ai_service.generate_questions_from_syllabus(
            syllabus_text=request.syllabus_text,
            question_count=request.question_count
        )
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    
    # Save them to the DB
    from app.models.question import Question, QuestionType, ExamQuestion

    # Get current max order_index for this exam
    max_order_res = await db.execute(
        select(func.max(ExamQuestion.order_index)).where(ExamQuestion.exam_id == exam_id)
    )
    max_order = max_order_res.scalar()
    start_order = (max_order + 1) if max_order is not None else 0

    created_questions = []
    for idx, q_data in enumerate(questions_data):
        q_text = q_data.get("text") or q_data.get("question") or q_data.get("content_rich_text") or "Generated Question"
        q_title = q_data.get("title") or f"Question {start_order + idx + 1}"
        q_options = q_data.get("options") or (q_data.get("data", {}).get("options") if isinstance(q_data.get("data"), dict) else None)
        q_correct = q_data.get("correct_answer")
        try:
            q_points = float(q_data.get("points", 1.0))
        except (ValueError, TypeError):
            q_points = 1.0

        new_q = Question(
            id=uuid.uuid4(),
            institution_id=current_user.institution_id,
            type=QuestionType.MCQ_SINGLE,
            title=q_title,
            content_rich_text=q_text,
            points=q_points,
            options=q_options,
            correct_answer=q_correct,
        )
        db.add(new_q)

        eq = ExamQuestion(
            exam_id=exam.id,
            question_id=new_q.id,
            order_index=start_order + idx,
        )
        db.add(eq)
        created_questions.append(new_q)
        
    await db.commit()
    
    return {"message": f"Successfully generated and added {len(created_questions)} questions via AI.", "count": len(created_questions)}



@router.delete("/{exam_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_exam(
    exam_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.ADMIN])),
):
    """Delete an examination (Admin only)."""
    result = await db.execute(select(Exam).where(Exam.id == exam_id))
    exam = result.scalar_one_or_none()
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found")

    await log_audit_event(
        db=db,
        action="EXAM_DELETED",
        resource_type="exam",
        resource_id=str(exam.id),
        details={"title": exam.title},
        user_id=current_user.id,
        institution_id=current_user.institution_id,
    )
    
    await db.delete(exam)
    await db.commit()
    return None


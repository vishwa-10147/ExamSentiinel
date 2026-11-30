"""Regression tests for the access-control fixes of the November 2026 security review
(docs/SECURITY.md, "Access to exams, questions and sessions")."""

import uuid
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient

from app.models.session import ExamSession
from app.models.user import User, UserRole
from app.core.security import get_password_hash
from tests.conftest import test_async_session_maker
from tests.test_exam_engine import auth_header


def _user(users, role):
    return next(u for u in users if u.role == role)


async def _second_candidate(institution_id) -> User:
    async with test_async_session_maker() as db:
        other = User(email=f"other-{uuid.uuid4().hex[:6]}@sentinel.edu", hashed_password=get_password_hash("OtherPass123!"),
                     full_name="Other Candidate", role=UserRole.CANDIDATE, institution_id=institution_id, is_active=True)
        db.add(other)
        await db.commit()
        await db.refresh(other)
        return other


async def _exam(client: AsyncClient, admin, *, enroll=None, publish=True, coding_answer=None) -> tuple[str, str]:
    now = datetime.now(timezone.utc)
    exam = (await client.post("/api/exams", headers=auth_header(admin), json={
        "title": "Hardening", "duration_minutes": 30,
        "start_window": (now - timedelta(minutes=5)).isoformat(), "end_window": (now + timedelta(hours=1)).isoformat(),
    })).json()
    body = {"type": "SHORT_ANSWER", "title": "Secret question", "content_rich_text": "What is the secret?", "points": 1.0,
            "correct_answer": {"text": "the-answer"}}
    if coding_answer:
        body = {"type": "CODING", "title": "Coding", "content_rich_text": "Print it", "points": 1.0, "correct_answer": coding_answer}
    question = (await client.post("/api/questions", headers=auth_header(admin), json=body)).json()
    await client.post(f"/api/exams/{exam['id']}/questions", headers=auth_header(admin), json={"question_id": question["id"]})
    if publish:
        await client.post(f"/api/exams/{exam['id']}/publish", headers=auth_header(admin))
    for candidate in enroll or []:
        await client.post(f"/api/exams/{exam['id']}/enroll", headers=auth_header(admin), json={"candidate_ids": [str(candidate.id)]})
    return exam["id"], question["id"]


async def test_candidates_cannot_read_the_question_bank_or_its_answer_key(async_client: AsyncClient, seed_users):
    admin, candidate = _user(seed_users, UserRole.ADMIN), _user(seed_users, UserRole.CANDIDATE)
    _, qid = await _exam(async_client, admin, coding_answer={"test_cases": [{"input": "1", "output": "hidden-expected"}]})

    assert (await async_client.get("/api/questions", headers=auth_header(candidate))).status_code == 403
    assert (await async_client.get(f"/api/questions/{qid}", headers=auth_header(candidate))).status_code == 403
    submit = await async_client.post(f"/api/questions/{qid}/submit", headers=auth_header(candidate),
                                     json={"language": "python", "code": "print(1)"})
    assert submit.status_code == 403
    assert "hidden-expected" not in submit.text
    # Staff keep access.
    assert (await async_client.get(f"/api/questions/{qid}", headers=auth_header(admin))).status_code == 200


async def test_exam_details_never_show_questions_to_candidates(async_client: AsyncClient, seed_users):
    admin, candidate = _user(seed_users, UserRole.ADMIN), _user(seed_users, UserRole.CANDIDATE)
    exam_id, _ = await _exam(async_client, admin)  # open exam: no staff enrollments
    detail = await async_client.get(f"/api/exams/{exam_id}", headers=auth_header(candidate))
    assert detail.status_code == 200
    assert detail.json()["assigned_questions"] == [] and detail.json()["total_questions"] == 1
    assert "Secret question" not in detail.text
    staff = (await async_client.get(f"/api/exams/{exam_id}", headers=auth_header(admin))).json()
    assert staff["assigned_questions"][0]["title"] == "Secret question"


async def test_candidates_cannot_enroll_themselves_in_a_restricted_exam(async_client: AsyncClient, seed_users, test_institution):
    admin, candidate = _user(seed_users, UserRole.ADMIN), _user(seed_users, UserRole.CANDIDATE)
    other = await _second_candidate(test_institution.id)
    exam_id, _ = await _exam(async_client, admin, enroll=[other])  # restricted to `other`

    assert (await async_client.get(f"/api/exams/{exam_id}", headers=auth_header(candidate))).status_code == 404
    enroll = await async_client.post(f"/api/exams/{exam_id}/enroll", headers=auth_header(candidate), json={})
    assert enroll.status_code == 404
    start = await async_client.post("/api/exam/sessions/start", headers=auth_header(candidate), json={"exam_id": exam_id})
    assert start.status_code == 403
    listed = (await async_client.get("/api/exams", headers=auth_header(candidate))).json()
    assert exam_id not in {e["id"] for e in listed}


async def test_candidates_cannot_enroll_in_drafts(async_client: AsyncClient, seed_users):
    admin, candidate = _user(seed_users, UserRole.ADMIN), _user(seed_users, UserRole.CANDIDATE)
    exam_id, _ = await _exam(async_client, admin, publish=False)
    assert (await async_client.post(f"/api/exams/{exam_id}/enroll", headers=auth_header(candidate), json={})).status_code == 404


async def test_self_enrolling_keeps_an_open_exam_open_for_everyone(async_client: AsyncClient, seed_users, test_institution):
    admin, candidate = _user(seed_users, UserRole.ADMIN), _user(seed_users, UserRole.CANDIDATE)
    other = await _second_candidate(test_institution.id)
    exam_id, _ = await _exam(async_client, admin)
    assert (await async_client.post(f"/api/exams/{exam_id}/enroll", headers=auth_header(candidate), json={})).status_code == 201
    # Before the fix the first self-enrollment made the exam "restricted" and hid it from others.
    listed = (await async_client.get("/api/exams", headers=auth_header(other))).json()
    assert exam_id in {e["id"] for e in listed}
    assert (await async_client.post(f"/api/exams/{exam_id}/enroll", headers=auth_header(other), json={})).status_code == 201
    start = await async_client.post("/api/exam/sessions/start", headers=auth_header(other), json={"exam_id": exam_id})
    assert start.status_code == 200


async def test_staff_cannot_answer_or_submit_in_a_candidates_session(async_client: AsyncClient, seed_users):
    admin, proctor, candidate = (_user(seed_users, r) for r in (UserRole.ADMIN, UserRole.PROCTOR, UserRole.CANDIDATE))
    exam_id, qid = await _exam(async_client, admin, enroll=[candidate])
    session_id = (await async_client.post("/api/exam/sessions/start", headers=auth_header(candidate), json={"exam_id": exam_id})).json()["session_id"]

    for staff in (admin, proctor):
        answer = await async_client.post(f"/api/exam/sessions/{session_id}/answers", headers=auth_header(staff),
                                         json={"question_id": qid, "response_data": {"text": "forged"}})
        assert answer.status_code == 403
        assert (await async_client.post(f"/api/exam/sessions/{session_id}/submit", headers=auth_header(staff), json={"confirm": True})).status_code == 403
        run = await async_client.post("/api/code/execute", headers=auth_header(staff),
                                      json={"session_id": session_id, "language": "python", "source_code": "print(1)"})
        assert run.status_code == 403
    # Staff can still look at it.
    assert (await async_client.get(f"/api/exam/sessions/{session_id}", headers=auth_header(proctor))).status_code == 200


async def test_exam_code_runs_are_rate_limited(async_client: AsyncClient, seed_users, monkeypatch):
    from app.services.sandbox_service import sandbox_service

    class _Result:
        status, stdout, stderr, exit_code, wall_time_ms = "success", "1\n", "", 0, 5

    async def fake_execute(*args, **kwargs):
        return _Result()

    monkeypatch.setattr(sandbox_service, "execute_async", fake_execute)
    admin, candidate = _user(seed_users, UserRole.ADMIN), _user(seed_users, UserRole.CANDIDATE)
    exam_id, _ = await _exam(async_client, admin, enroll=[candidate])
    session_id = (await async_client.post("/api/exam/sessions/start", headers=auth_header(candidate), json={"exam_id": exam_id})).json()["session_id"]
    codes = [
        (await async_client.post("/api/code/execute", headers=auth_header(candidate),
                                 json={"session_id": session_id, "language": "python", "source_code": "print(1)"})).status_code
        for _ in range(32)
    ]
    assert codes[:30] == [201] * 30 and codes[30:] == [429, 429], codes


async def test_evidence_uploads_are_checked(async_client: AsyncClient, seed_users):
    admin, candidate = _user(seed_users, UserRole.ADMIN), _user(seed_users, UserRole.CANDIDATE)
    exam_id, _ = await _exam(async_client, admin, enroll=[candidate])
    session_id = (await async_client.post("/api/exam/sessions/start", headers=auth_header(candidate), json={"exam_id": exam_id})).json()["session_id"]
    url = f"/api/proctoring/evidence/{session_id}"

    not_jpeg = await async_client.post(url, headers=auth_header(candidate), json={"image_base64": "aGVsbG8gd29ybGQ=", "event_type": "FACE_DETECTED_OK"})
    assert not_jpeg.status_code == 422
    too_big = await async_client.post(url, headers=auth_header(candidate), json={"image_base64": "/9j/" + "A" * 3_000_000, "event_type": "FACE_DETECTED_OK"})
    assert too_big.status_code == 422
    bad_type = await async_client.post(url, headers=auth_header(candidate), json={"image_base64": "/9j/4AAQ", "event_type": "<script>"})
    assert bad_type.status_code == 422

    async with test_async_session_maker() as db:
        session = await db.get(ExamSession, uuid.UUID(session_id))
        from app.models.session import SessionStatus
        session.status = SessionStatus.SUBMITTED
        await db.commit()
    after = await async_client.post(url, headers=auth_header(candidate), json={"image_base64": "/9j/4AAQ", "event_type": "FACE_DETECTED_OK"})
    assert after.status_code == 409


async def test_candidates_cannot_change_their_email_or_cohort(async_client: AsyncClient, seed_users):
    candidate = _user(seed_users, UserRole.CANDIDATE)
    headers = auth_header(candidate)
    # First-time fill-in of empty cohort fields is allowed.
    first = await async_client.put("/api/users/me", headers=headers, json={"full_name": "New Name", "section": "A", "roll_no": "21CS001"})
    assert first.status_code == 200 and first.json()["section"] == "A"
    # Resending the same values (what the profile form does) is fine.
    same = await async_client.put("/api/users/me", headers=headers, json={"email": "CANDIDATE@sentinel.edu", "section": "A", "phone": "123"})
    assert same.status_code == 200
    for change in ({"section": "B"}, {"roll_no": "21CS999"}, {"email": "someone-else@sentinel.edu"}):
        assert (await async_client.put("/api/users/me", headers=headers, json=change)).status_code == 403, change
    me = (await async_client.get("/api/auth/me", headers=headers)).json()
    assert me["email"] == "candidate@sentinel.edu" and me["section"] == "A" and me["roll_no"] == "21CS001"


async def test_appeals_only_for_your_own_session(async_client: AsyncClient, seed_users, test_institution):
    admin, candidate = _user(seed_users, UserRole.ADMIN), _user(seed_users, UserRole.CANDIDATE)
    other = await _second_candidate(test_institution.id)
    exam_id, _ = await _exam(async_client, admin, enroll=[other])
    others_session = (await async_client.post("/api/exam/sessions/start", headers=auth_header(other), json={"exam_id": exam_id})).json()["session_id"]
    appeal = await async_client.post("/api/compliance/appeals", headers=auth_header(candidate),
                                     json={"session_id": others_session, "reason": "not mine"})
    assert appeal.status_code == 404
    own = await async_client.post("/api/compliance/appeals", headers=auth_header(other),
                                  json={"session_id": others_session, "reason": "please review"})
    assert own.status_code == 201


async def _other_institution():
    from app.models.institution import Institution
    async with test_async_session_maker() as db:
        inst = Institution(name=f"Other {uuid.uuid4().hex[:6]}", code=f"OTHER_{uuid.uuid4().hex[:6]}", settings={})
        db.add(inst)
        await db.commit()
        await db.refresh(inst)
        return inst


async def test_staff_enrollment_admits_a_candidate_without_an_institution(async_client: AsyncClient, seed_users):
    # The admin belongs to an institution, so the exam does; this candidate (like every
    # self-registered one) has none. A staff enrollment is enough to open and take the exam.
    admin = _user(seed_users, UserRole.ADMIN)
    unaffiliated = await _second_candidate(None)
    exam_id, _ = await _exam(async_client, admin, enroll=[unaffiliated])

    assert (await async_client.get(f"/api/exams/{exam_id}", headers=auth_header(unaffiliated))).status_code == 200
    listed = (await async_client.get("/api/exams", headers=auth_header(unaffiliated))).json()
    assert exam_id in {e["id"] for e in listed}
    start = await async_client.post("/api/exam/sessions/start", headers=auth_header(unaffiliated), json={"exam_id": exam_id})
    assert start.status_code == 200


async def test_enrollment_never_crosses_into_another_institution(async_client: AsyncClient, seed_users):
    admin = _user(seed_users, UserRole.ADMIN)
    elsewhere = await _second_candidate((await _other_institution()).id)
    exam_id, _ = await _exam(async_client, admin, enroll=[elsewhere])
    assert (await async_client.get(f"/api/exams/{exam_id}", headers=auth_header(elsewhere))).status_code == 404


async def test_an_open_institution_exam_stays_closed_to_unaffiliated_candidates(async_client: AsyncClient, seed_users):
    # Without a staff enrollment the institution check still applies, and a self-enrollment
    # cannot get around it.
    admin = _user(seed_users, UserRole.ADMIN)
    unaffiliated = await _second_candidate(None)
    exam_id, _ = await _exam(async_client, admin)
    assert (await async_client.get(f"/api/exams/{exam_id}", headers=auth_header(unaffiliated))).status_code == 404
    assert (await async_client.post(f"/api/exams/{exam_id}/enroll", headers=auth_header(unaffiliated), json={})).status_code == 404


async def test_viewing_admin_settings_does_not_assign_an_institution(async_client: AsyncClient, seed_users):
    async with test_async_session_maker() as db:
        admin = User(email=f"admin-{uuid.uuid4().hex[:6]}@sentinel.edu", hashed_password=get_password_hash("AdminPass123!"),
                     full_name="Unaffiliated Admin", role=UserRole.ADMIN, institution_id=None, is_active=True)
        db.add(admin)
        await db.commit()
        await db.refresh(admin)

    assert (await async_client.get("/api/admin/settings", headers=auth_header(admin))).status_code == 200
    async with test_async_session_maker() as db:
        assert (await db.get(User, admin.id)).institution_id is None
    # Saving settings still needs (and assigns) an institution.
    saved = await async_client.put("/api/admin/settings", headers=auth_header(admin), json={"timezone": "UTC"})
    assert saved.status_code == 200
    async with test_async_session_maker() as db:
        assert (await db.get(User, admin.id)).institution_id is not None

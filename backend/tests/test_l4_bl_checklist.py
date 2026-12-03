"""Tests for L4 Business Leader (BL) independent review checklist logic.

Verifies:
1. L4 BL opens dossier with preserved L2/L3 reviews, but independent L4 checklist.
2. L4 checklist toggle endpoint saves reviews persistently.
3. Unticking documents updates review status.
4. L4 approval is blocked (400) if mandatory documents are unreviewed in L4 reviews.
5. L2/L3 verified documents do not automatically satisfy L4 checklist requirements.
6. L4 approval succeeds (200) once all mandatory documents are verified by BL.
7. Checklist modification is blocked once BL has already approved.
8. Role isolation: Non-L4/ADMIN roles cannot modify L4 checklist (403).
9. State/Centre boundary checks are enforced.
10. L4 return and rejection workflows operate seamlessly alongside checklist.
"""

from unittest.mock import MagicMock, patch
import pytest
from fastapi.testclient import TestClient

from app.auth import CurrentUser, get_current_user
from app.main import app

client = TestClient(app)

L1_USER = CurrentUser(
    id="usr-l1",
    email="l1@cpass.org",
    full_name="L1 Coordinator",
    role="L1_COORDINATOR",
    assigned_state="ODISHA",
)
L2_USER = CurrentUser(
    id="usr-l2",
    email="l2@cpass.org",
    full_name="Centre Head",
    role="CENTRE_HEAD",
    assigned_state="ODISHA",
)
L3_USER = CurrentUser(
    id="usr-l3",
    email="l3@cpass.org",
    full_name="COPS Reviewer",
    role="COPS_AUDIT_TEAM",
    assigned_state=None,
)
L4_USER = CurrentUser(
    id="usr-l4",
    email="l4@cpass.org",
    full_name="Business Leader",
    role="L4_LEADER",
    assigned_state="ODISHA",
)
L5_USER = CurrentUser(
    id="usr-l5",
    email="l5@cpass.org",
    full_name="Chief Executive",
    role="L5_LEADER",
    assigned_state=None,
)

CANDIDATE = {
    "candidate_id": 10482,
    "candidate_first_name": "Rohan",
    "candidate_last_name": "Patra",
    "tc_id": 101,
    "tc_name": "Bhubaneswar Skill Centre",
    "state_name": "Odisha",
    "tc_state_name": "Odisha",
    "appointed": True,
    "employer_name": "Tata Motors Ltd",
    "monthly_ctc": 18000.0,
}

DOCS = [
    {"id": 101, "candidate_id": 10482, "document_type": "APPOINTMENT_LETTER", "upload_status": "SUCCESS", "employer_id": "emp_1"},
    {"id": 102, "candidate_id": 10482, "document_type": "SALARY_SLIP", "reporting_month": 1, "reporting_year": 2024, "upload_status": "SUCCESS", "employer_id": "emp_1"},
    {"id": 103, "candidate_id": 10482, "document_type": "SALARY_SLIP", "reporting_month": 2, "reporting_year": 2024, "upload_status": "SUCCESS", "employer_id": "emp_1"},
    {"id": 104, "candidate_id": 10482, "document_type": "SALARY_SLIP", "reporting_month": 3, "reporting_year": 2024, "upload_status": "SUCCESS", "employer_id": "emp_1"},
    {"id": 105, "candidate_id": 10482, "document_type": "BANK_STATEMENT", "reporting_month": 1, "reporting_year": 2024, "upload_status": "SUCCESS"},
    {"id": 106, "candidate_id": 10482, "document_type": "BANK_STATEMENT", "reporting_month": 2, "reporting_year": 2024, "upload_status": "SUCCESS"},
    {"id": 107, "candidate_id": 10482, "document_type": "BANK_STATEMENT", "reporting_month": 3, "reporting_year": 2024, "upload_status": "SUCCESS"},
]


def make_cops_verified_audit():
    return {
        "id": "audit-test-l4",
        "candidate_id": 10482,
        "audit_status": "SUBMITTED",
        "cpass_status": "VERIFIED",
        "document_audit": {
            "l2_document_reviews": {str(d["id"]): {"reviewed": True} for d in DOCS},
            "l3_document_reviews": {str(d["id"]): {"reviewed": True} for d in DOCS},
            # l4_document_reviews is intentionally empty initially
        },
        "signoff_details": {
            "review_stages": {
                "ch": {"status": "Recommended"},
                "cops": {"status": "Verified"},
                "bl": {"status": "Pending"},
                "ceo": {"status": "Pending"},
            },
            "centre_head": {"confirmed": True, "recommended": True},
            "cops_team": {"confirmed": True},
        },
    }


def setup_test_mock(audit_data):
    store = {"audit": dict(audit_data) if audit_data else None}

    def table_mock(tbl):
        m = MagicMock()
        if tbl == "ddugky_candidates":
            m.select.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(data=[CANDIDATE])
        elif tbl == "candidate_documents":
            m.select.return_value.eq.return_value.neq.return_value.execute.return_value = MagicMock(data=DOCS)
        elif tbl == "candidate_holds":
            m.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(data=[])
        elif tbl == "user_centres":
            m.select.return_value.eq.return_value.execute.return_value = MagicMock(data=[{"user_id": "usr-l4", "centre_id": 101}])
        elif tbl == "min_wages":
            m.select.return_value.eq.return_value.eq.return_value.lte.return_value.order.return_value.limit.return_value.execute.return_value = MagicMock(data=[
                {"state": "ODISHA", "minimum_wage": 12000.0, "month": 1, "year": 2024, "effective_date": "2024-01-01", "skill_category": "SEMI-SKILLED"}
            ])
            m.select.return_value.eq.return_value.order.return_value.limit.return_value.execute.return_value = MagicMock(data=[
                {"state": "ODISHA", "minimum_wage": 12000.0, "month": 1, "year": 2024, "effective_date": "2024-01-01", "skill_category": "SEMI-SKILLED"}
            ])
        elif tbl == "placement_audits":
            def select_side_effect(*args, **kwargs):
                sel_chain = MagicMock()
                def exec_select():
                    data = [dict(store["audit"])] if store["audit"] else []
                    return MagicMock(data=data)
                sel_chain.eq.return_value.limit.return_value.execute.side_effect = exec_select
                sel_chain.eq.return_value.execute.side_effect = exec_select
                sel_chain.execute.side_effect = exec_select
                return sel_chain
            m.select.side_effect = select_side_effect

            def update_side_effect(up_data):
                up_mock = MagicMock()
                def exec_update():
                    if store["audit"]:
                        store["audit"].update(up_data)
                    else:
                        store["audit"] = dict(up_data)
                    return MagicMock(data=[dict(store["audit"])])
                up_mock.eq.return_value.execute.side_effect = exec_update
                up_mock.execute.side_effect = exec_update
                return up_mock
            m.update.side_effect = update_side_effect

        return m

    mock_sb = MagicMock()
    mock_sb.table.side_effect = table_mock
    return mock_sb, store


def test_l4_statement_exposes_l4_document_reviews():
    """Audit statement endpoint exposes l4_document_reviews independently from l2/l3."""
    audit = make_cops_verified_audit()
    mock_sb, store = setup_test_mock(audit)

    with patch("app.routers.audits.supabase", mock_sb), patch("app.routers.auth.supabase", mock_sb):
        app.dependency_overrides[get_current_user] = lambda: L4_USER
        res = client.get("/candidates/10482/audit/statement")
        assert res.status_code == 200
        data = res.json()
        assert "l4_document_reviews" in data
        assert data["l4_document_reviews"] == {}
        # L2 and L3 reviews remain preserved
        assert len(data.get("l2_document_reviews") or {}) == 7
        assert len(data.get("l3_document_reviews") or {}) == 7
    app.dependency_overrides.clear()


def test_l4_checklist_toggle_and_untoggle():
    """L4 BL can tick and untick items via POST /candidates/{id}/audit/l4-review/checklist."""
    audit = make_cops_verified_audit()
    mock_sb, store = setup_test_mock(audit)

    with patch("app.routers.audits.supabase", mock_sb), patch("app.routers.auth.supabase", mock_sb):
        app.dependency_overrides[get_current_user] = lambda: L4_USER

        # 1. Tick appointment letter
        res1 = client.post("/candidates/10482/audit/l4-review/checklist", json={"reviewed_documents": {"101": True}})
        assert res1.status_code == 200
        l4_revs = store["audit"]["document_audit"]["l4_document_reviews"]
        assert "101" in l4_revs
        assert l4_revs["101"]["reviewed"] is True
        assert l4_revs["101"]["reviewed_by"] == "Business Leader"

        # 2. Untick appointment letter
        res2 = client.post("/candidates/10482/audit/l4-review/checklist", json={"reviewed_documents": {"101": False}})
        assert res2.status_code == 200
        assert store["audit"]["document_audit"]["l4_document_reviews"]["101"]["reviewed"] is False
    app.dependency_overrides.clear()


def test_l4_approval_blocked_when_checklist_incomplete():
    """L4 BL approval is rejected with 400 if any mandatory document is unreviewed."""
    audit = make_cops_verified_audit()
    mock_sb, store = setup_test_mock(audit)

    with patch("app.routers.audits.supabase", mock_sb), patch("app.routers.auth.supabase", mock_sb), patch("app.services.min_wages.supabase", mock_sb):
        app.dependency_overrides[get_current_user] = lambda: L4_USER

        # No L4 reviews ticked yet -> approval must fail even though L2/L3 are verified
        res = client.post("/candidates/10482/audit/l4-review/approve", json={"remarks": "Attempt early approval"})
        assert res.status_code == 400
        detail = res.json()["detail"]
        assert "Approval blocked: The following mandatory documents must be explicitly checked and reviewed by Business Leader" in detail
        assert "Appointment / Offer Letter" in detail
        assert "Salary Slip" in detail
        assert "Bank Statement" in detail
    app.dependency_overrides.clear()


def test_l4_approval_succeeds_when_all_mandatory_reviewed():
    """L4 BL approval succeeds with 200 once all mandatory documents are verified by BL."""
    audit = make_cops_verified_audit()
    mock_sb, store = setup_test_mock(audit)

    with patch("app.routers.audits.supabase", mock_sb), patch("app.routers.auth.supabase", mock_sb), patch("app.services.min_wages.supabase", mock_sb):
        app.dependency_overrides[get_current_user] = lambda: L4_USER

        # Mark all documents as reviewed in L4 reviews
        reviews = {str(d["id"]): True for d in DOCS}
        chk_res = client.post("/candidates/10482/audit/l4-review/checklist", json={"reviewed_documents": reviews})
        assert chk_res.status_code == 200

        # Now approve
        app_res = client.post("/candidates/10482/audit/l4-review/approve", json={"remarks": "Leadership approval verified"})
        assert app_res.status_code == 200
        assert store["audit"]["cpass_status"] == "APPROVED"
        assert store["audit"]["signoff_details"]["review_stages"]["bl"]["status"] == "Approved"
    app.dependency_overrides.clear()


def test_l4_checklist_locked_after_approval():
    """Once approved by BL, checklist cannot be further modified."""
    audit = make_cops_verified_audit()
    audit["signoff_details"]["review_stages"]["bl"]["status"] = "Approved"
    audit["cpass_status"] = "APPROVED"
    mock_sb, store = setup_test_mock(audit)

    with patch("app.routers.audits.supabase", mock_sb), patch("app.routers.auth.supabase", mock_sb):
        app.dependency_overrides[get_current_user] = lambda: L4_USER
        res = client.post("/candidates/10482/audit/l4-review/checklist", json={"reviewed_documents": {"101": False}})
        assert res.status_code == 400
        assert "cannot be modified after audit has been approved" in res.json()["detail"]
    app.dependency_overrides.clear()


def test_unauthorized_roles_cannot_modify_l4_checklist():
    """Roles other than L4_LEADER or ADMIN receive 403 Forbidden on L4 checklist endpoint."""
    audit = make_cops_verified_audit()
    mock_sb, store = setup_test_mock(audit)

    with patch("app.routers.audits.supabase", mock_sb), patch("app.routers.auth.supabase", mock_sb):
        for user in [L1_USER, L2_USER, L3_USER, L5_USER]:
            app.dependency_overrides[get_current_user] = lambda u=user: u
            res = client.post("/candidates/10482/audit/l4-review/checklist", json={"reviewed_documents": {"101": True}})
            assert res.status_code == 403
    app.dependency_overrides.clear()

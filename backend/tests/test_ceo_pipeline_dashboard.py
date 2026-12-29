"""Tests for CPASS L5 CEO Executive Pipeline Dashboard API (/dashboard/ceo/pipeline).

Covers:
1. Strict L5_CEO-only authorization (L4_CEO, ADMIN, L1-L4 receive 403; unauthenticated receives 401).
2. Organisation-wide pipeline KPIs across all 9 metrics.
3. State-wise pipeline table & organisation total reconciliation.
4. Project-wise (sanction_order_number) pipeline table & available_projects scoping by state.
5. Separate Returned vs Rejected metrics and cumulative stage counts.
6. Distinct candidate deduplication and latest audit deduplication.
"""

from unittest.mock import MagicMock, patch
import pytest
from fastapi.testclient import TestClient

from app.auth import CurrentUser, get_current_user
from app.main import app

client = TestClient(app)

L5_CEO_USER = CurrentUser(id="u-ceo5", email="ceo@cpass.org", full_name="CEO L5", role="L5_CEO")
L4_CEO_USER = CurrentUser(id="u-ceo4", email="ceo4@cpass.org", full_name="CEO L4", role="L4_CEO")
ADMIN_USER = CurrentUser(id="u-adm", email="admin@cpass.org", full_name="Admin", role="ADMIN")
L1_USER = CurrentUser(id="u-l1", email="l1@cpass.org", full_name="L1", role="L1_COORDINATOR", assigned_state="ODISHA")
L2_USER = CurrentUser(id="u-l2", email="l2@cpass.org", full_name="L2", role="L2_MANAGER", assigned_state="ODISHA")
L3_USER = CurrentUser(id="u-l3", email="l3@cpass.org", full_name="L3", role="L3_COPS")
L4_USER = CurrentUser(id="u-l4", email="l4@cpass.org", full_name="L4", role="L4_LEADER", assigned_state="ODISHA")


SAMPLE_CANDIDATES = [
    # ODISHA - SO-OD-01 (3 candidates)
    {"candidate_id": 1, "state_name": "Odisha", "sanction_order_number": "SO-OD-01"},      # CEO Approved
    {"candidate_id": 2, "state_name": "ODISHA", "sanction_order_number": "SO-OD-01"},      # BL Approved (Pending CEO)
    {"candidate_id": 3, "state_name": "Odisha", "sanction_order_number": "SO-OD-01"},      # Returned to L1
    # ODISHA - SO-OD-02 (2 candidates)
    {"candidate_id": 4, "state_name": "Odisha", "sanction_order_number": "SO-OD-02"},      # Rejected by L5 CEO
    {"candidate_id": 5, "state_name": "Odisha", "sanction_order_number": "SO-OD-02"},      # Not uploaded (Pending)
    # TAMIL NADU - SO-TN-01 (3 candidates + 1 duplicate candidate_id row)
    {"candidate_id": 6, "state_name": "Tamil Nadu", "sanction_order_number": "SO-TN-01"},  # COPS Verified (Pending BL)
    {"candidate_id": 7, "state_name": "TN", "sanction_order_number": "SO-TN-01"},          # CH Recommended (Pending COPS)
    {"candidate_id": 8, "state_name": "Tamil Nadu", "sanction_order_number": "SO-TN-01"},  # Draft only (Pending)
    {"candidate_id": 8, "state_name": "Tamil Nadu", "sanction_order_number": "SO-TN-01"},  # Duplicate row should be ignored
]

SAMPLE_AUDITS = [
    {
        "candidate_id": 1,
        "audit_status": "APPROVED",
        "cpass_status": "APPROVED",
        "signoff_details": {"review_stages": {"ch": {"status": "Recommended"}, "cops": {"status": "Verified"}, "bl": {"status": "Approved"}, "ceo": {"status": "Approved"}}},
        "finalized_at": "2026-01-10T10:00:00Z",
        "updated_at": "2026-01-15T10:00:00Z",
    },
    {
        "candidate_id": 2,
        "audit_status": "SUBMITTED",
        "cpass_status": "BL_APPROVED",
        "signoff_details": {"review_stages": {"ch": {"status": "Recommended"}, "cops": {"status": "Verified"}, "bl": {"status": "Approved"}, "ceo": {"status": "Pending"}}},
        "finalized_at": "2026-01-10T10:00:00Z",
        "updated_at": "2026-01-14T10:00:00Z",
    },
    {
        "candidate_id": 3,
        "audit_status": "RETURNED_TO_L1",
        "cpass_status": "RETURNED_TO_L1",
        "signoff_details": {"review_stages": {"ch": {"status": "Returned to L1"}, "cops": {"status": "Pending"}, "bl": {"status": "Pending"}, "ceo": {"status": "Pending"}}, "active_return": {"destination": "L1", "stage": "CH"}},
        "finalized_at": "2026-01-10T10:00:00Z",
        "updated_at": "2026-01-14T10:00:00Z",
    },
    {
        "candidate_id": 4,
        "audit_status": "REJECTED",
        "cpass_status": "REJECTED",
        "signoff_details": {"review_stages": {"ch": {"status": "Recommended"}, "cops": {"status": "Verified"}, "bl": {"status": "Approved"}, "ceo": {"status": "Rejected"}}, "rejected_stage": "ceo"},
        "finalized_at": "2026-01-10T10:00:00Z",
        "updated_at": "2026-01-14T10:00:00Z",
    },
    # Candidate 6 has two audit records; latest should win (COPS Verified)
    {
        "candidate_id": 6,
        "audit_status": "SUBMITTED",
        "cpass_status": "PENDING",
        "signoff_details": {"review_stages": {"ch": {"status": "Pending"}, "cops": {"status": "Pending"}, "bl": {"status": "Pending"}, "ceo": {"status": "Pending"}}},
        "finalized_at": "2026-01-09T10:00:00Z",
        "updated_at": "2026-01-09T10:00:00Z",
    },
    {
        "candidate_id": 6,
        "audit_status": "SUBMITTED",
        "cpass_status": "VERIFIED",
        "signoff_details": {"review_stages": {"ch": {"status": "Recommended"}, "cops": {"status": "Verified"}, "bl": {"status": "Pending"}, "ceo": {"status": "Pending"}}},
        "finalized_at": "2026-01-10T10:00:00Z",
        "updated_at": "2026-01-12T10:00:00Z",
    },
    {
        "candidate_id": 7,
        "audit_status": "SUBMITTED",
        "cpass_status": "L2_APPROVED",
        "signoff_details": {"review_stages": {"ch": {"status": "Recommended"}, "cops": {"status": "Pending"}, "bl": {"status": "Pending"}, "ceo": {"status": "Pending"}}},
        "finalized_at": "2026-01-10T10:00:00Z",
        "updated_at": "2026-01-11T10:00:00Z",
    },
    {
        "candidate_id": 8,
        "audit_status": "DRAFT",
        "cpass_status": "PENDING",
        "signoff_details": {},
        "finalized_at": None,
        "updated_at": "2026-01-11T10:00:00Z",
    },
]


def _make_mock_supabase(candidates=SAMPLE_CANDIDATES, audits=SAMPLE_AUDITS):
    def table_mock(tbl):
        m = MagicMock()
        if tbl == "ddugky_candidates":
            m.select.return_value.order.return_value.range.return_value.execute.return_value = MagicMock(data=candidates)
        elif tbl == "placement_audits":
            m.select.return_value.order.return_value.order.return_value.range.return_value.execute.return_value = MagicMock(data=audits)
        return m

    sb = MagicMock()
    sb.table.side_effect = table_mock
    return sb


def test_ceo_pipeline_unauthenticated_rejected():
    app.dependency_overrides.clear()
    res = client.get("/dashboard/ceo/pipeline")
    assert res.status_code == 401


def test_ceo_pipeline_only_l5_ceo_authorized():
    mock_sb = _make_mock_supabase()
    with patch("app.routers.ceo_dashboard.supabase", mock_sb):
        for forbidden_user in (L4_CEO_USER, ADMIN_USER, L1_USER, L2_USER, L3_USER, L4_USER):
            app.dependency_overrides[get_current_user] = lambda u=forbidden_user: u
            res = client.get("/dashboard/ceo/pipeline")
            assert res.status_code == 403, f"Expected 403 for role {forbidden_user.role}"

        app.dependency_overrides[get_current_user] = lambda: L5_CEO_USER
        res_ok = client.get("/dashboard/ceo/pipeline")
        assert res_ok.status_code == 200
    app.dependency_overrides.clear()


def test_ceo_pipeline_overall_and_state_reconciliation():
    mock_sb = _make_mock_supabase()
    with patch("app.routers.ceo_dashboard.supabase", mock_sb):
        app.dependency_overrides[get_current_user] = lambda: L5_CEO_USER
        res = client.get("/dashboard/ceo/pipeline")
        assert res.status_code == 200
        data = res.json()

        overall = data["overall"]
        # 8 distinct candidates (row 8 duplicate ignored)
        assert overall["total_candidates"] == 8
        # Not Yet Uploaded: 5 (no audit) + 8 (DRAFT) = 2
        assert overall["not_yet_uploaded"] == 2
        # Uploaded: 1, 2, 3, 4, 6, 7 = 6
        assert overall["uploaded"] == 6
        # CH Recommended: 1, 2, 4, 6, 7 = 5 (cand 3 was returned to L1)
        assert overall["ch_recommended"] == 5
        # COPS Verified: 1, 2, 4, 6 = 4
        assert overall["cops_verified"] == 4
        # BL Approved (current final completed state, excluding rejected/returned): 1, 2 = 2
        assert overall["bl_approved"] == 2
        # Returned (currently returned + currently rejected): 3 (returned) + 4 (rejected) = 2
        assert overall["returned"] == 2
        # Pending (uploaded - bl_approved - returned): 6 (COPS verified) + 7 (CH rec) = 2
        assert overall["pending"] == 2
        assert "ceo_approved" not in overall
        assert "rejected" not in overall
        # Reconciliation: total == not_yet_uploaded + bl_approved + returned + pending
        assert overall["total_candidates"] == (
            overall["not_yet_uploaded"] + overall["bl_approved"] + overall["returned"] + overall["pending"]
        )
        assert overall["pending"] == overall["uploaded"] - overall["bl_approved"] - overall["returned"]

        # State-wise total reconciles with overall
        assert data["state_wise_total"] == overall
        assert data["available_states"] == ["ODISHA", "TAMIL NADU"]
        assert data["available_projects"] == ["SO-OD-01", "SO-OD-02", "SO-TN-01"]
        assert data["project_wise"] == []
    app.dependency_overrides.clear()


def test_ceo_pipeline_state_and_project_filtering():
    mock_sb = _make_mock_supabase()
    with patch("app.routers.ceo_dashboard.supabase", mock_sb):
        app.dependency_overrides[get_current_user] = lambda: L5_CEO_USER

        # Select ODISHA -> project_wise shows SO-OD-01 and SO-OD-02, available_projects scoped to ODISHA
        res_od = client.get("/dashboard/ceo/pipeline?state=Odisha")
        assert res_od.status_code == 200
        od = res_od.json()
        assert od["filters"]["state"] == "ODISHA"
        assert od["available_projects"] == ["SO-OD-01", "SO-OD-02"]
        assert od["overall"]["total_candidates"] == 5
        assert od["project_wise_total"] == od["overall"]
        assert len(od["project_wise"]) == 2

        proj_map = {p["project"]: p for p in od["project_wise"]}
        assert proj_map["SO-OD-01"]["total_candidates"] == 3
        assert proj_map["SO-OD-01"]["bl_approved"] == 2
        assert proj_map["SO-OD-01"]["returned"] == 1
        assert proj_map["SO-OD-01"]["pending"] == 0
        assert proj_map["SO-OD-02"]["total_candidates"] == 2
        assert proj_map["SO-OD-02"]["not_yet_uploaded"] == 1
        assert proj_map["SO-OD-02"]["returned"] == 1  # Cand 4 rejected -> combined into returned
        assert proj_map["SO-OD-02"]["pending"] == 0

        # Filter by state + project
        res_proj = client.get("/dashboard/ceo/pipeline?state=ODISHA&project=SO-OD-01")
        assert res_proj.status_code == 200
        p_data = res_proj.json()
        assert p_data["overall"]["total_candidates"] == 3
        assert p_data["project_wise_total"]["total_candidates"] == 3
    app.dependency_overrides.clear()


def test_ceo_pipeline_historical_rejection_resubmitted_not_counted_rejected():
    """A candidate with stale signoff_details.rejected_stage from an earlier cycle but resubmitted/pending is Pending, not Returned."""
    cands = [
        {"candidate_id": 101, "state_name": "Tamil Nadu", "sanction_order_number": "SO-TN-99"},
        {"candidate_id": 102, "state_name": "Tamil Nadu", "sanction_order_number": "SO-TN-99"},
    ]
    audits = [
        {
            "id": "a1",
            "candidate_id": 101,
            "audit_status": "SUBMITTED",
            "cpass_status": "PENDING",
            "signoff_details": {
                "rejected_stage": "ch",
                "rejection_reason": "Old reason",
                "review_stages": {"ch": {"status": "Pending"}, "cops": {"status": "Pending"}, "bl": {"status": "Pending"}, "ceo": {"status": "Pending"}},
            },
            "finalized_at": "2026-01-12T10:00:00Z",
            "updated_at": "2026-01-12T10:00:00Z",
        },
        {
            "id": "a2",
            "candidate_id": 102,
            "audit_status": "RETURNED_TO_L1",
            "cpass_status": "RETURNED_TO_L1",
            "signoff_details": {
                "rejected_stage": "cops",
                "active_return": {"destination": "L1", "stage": "CH"},
                "review_stages": {"ch": {"status": "Returned to L1"}, "cops": {"status": "Pending"}, "bl": {"status": "Pending"}, "ceo": {"status": "Pending"}},
            },
            "finalized_at": "2026-01-12T10:00:00Z",
            "updated_at": "2026-01-12T10:00:00Z",
        },
    ]
    mock_sb = _make_mock_supabase(candidates=cands, audits=audits)
    with patch("app.routers.ceo_dashboard.supabase", mock_sb):
        app.dependency_overrides[get_current_user] = lambda: L5_CEO_USER
        res = client.get("/dashboard/ceo/pipeline")
        assert res.status_code == 200
        overall = res.json()["overall"]
        assert overall["total_candidates"] == 2
        assert overall["not_yet_uploaded"] == 0
        assert overall["uploaded"] == 2
        assert overall["returned"] == 1
        assert overall["pending"] == 1
    app.dependency_overrides.clear()


def test_ceo_pipeline_expected_validation_example_reconciliation():
    """Verify exact 387-candidate example: 374 not_yet_uploaded, 13 uploaded, 13 CH, 12 COPS, 2 BL, 1 returned, 10 pending."""
    cands = [{"candidate_id": i, "state_name": "Punjab", "sanction_order_number": "SO-PB-01"} for i in range(1, 388)]
    audits = []
    # 1..2: BL Approved (2)
    for i in (1, 2):
        audits.append({
            "id": f"a-{i}", "candidate_id": i, "audit_status": "SUBMITTED", "cpass_status": "BL_APPROVED",
            "signoff_details": {"review_stages": {"ch": {"status": "Recommended"}, "cops": {"status": "Verified"}, "bl": {"status": "Approved"}, "ceo": {"status": "Pending"}}},
            "finalized_at": "2026-01-10T10:00:00Z", "updated_at": "2026-01-10T10:00:00Z",
        })
    # 3: Returned after COPS/CH (1)
    audits.append({
        "id": "a-3", "candidate_id": 3, "audit_status": "SUBMITTED", "cpass_status": "L2_APPROVED",
        "signoff_details": {
            "active_return": {"destination": "L2", "stage": "COPS"},
            "review_stages": {"ch": {"status": "Recommended"}, "cops": {"status": "Pending"}, "bl": {"status": "Pending"}, "ceo": {"status": "Pending"}},
        },
        "finalized_at": "2026-01-10T10:00:00Z", "updated_at": "2026-01-10T10:00:00Z",
    })
    # 4..13: COPS Verified, BL Pending (10)
    for i in range(4, 14):
        audits.append({
            "id": f"a-{i}", "candidate_id": i, "audit_status": "SUBMITTED", "cpass_status": "VERIFIED",
            "signoff_details": {"review_stages": {"ch": {"status": "Recommended"}, "cops": {"status": "Verified"}, "bl": {"status": "Pending"}, "ceo": {"status": "Pending"}}},
            "finalized_at": "2026-01-10T10:00:00Z", "updated_at": "2026-01-10T10:00:00Z",
        })
    # 14..387: Not yet uploaded (374)
    mock_sb = _make_mock_supabase(candidates=cands, audits=audits)
    with patch("app.routers.ceo_dashboard.supabase", mock_sb):
        app.dependency_overrides[get_current_user] = lambda: L5_CEO_USER
        res = client.get("/dashboard/ceo/pipeline")
        assert res.status_code == 200
        ov = res.json()["overall"]
        assert ov == {
            "total_candidates": 387,
            "not_yet_uploaded": 374,
            "uploaded": 13,
            "ch_recommended": 13,
            "cops_verified": 12,
            "bl_approved": 2,
            "returned": 1,
            "pending": 10,
        }
        assert ov["total_candidates"] == ov["not_yet_uploaded"] + ov["pending"] + ov["returned"] + ov["bl_approved"]
    app.dependency_overrides.clear()


def test_ceo_stage_summary_all_states_state_and_project_filtering():
    """Verify Stage-wise Candidate Processing Summary across All States, specific State, and Project filters."""
    cands = [
        # Andhra Pradesh - SO-AP-01
        {"candidate_id": 201, "state_name": "Andhra Pradesh", "sanction_order_number": "SO-AP-01"},  # Not uploaded
        {"candidate_id": 202, "state_name": "Andhra Pradesh", "sanction_order_number": "SO-AP-01"},  # Uploaded, L2 Pending
        {"candidate_id": 203, "state_name": "Andhra Pradesh", "sanction_order_number": "SO-AP-01"},  # L2 Returned to L1 (multiple return_history)
        {"candidate_id": 204, "state_name": "Andhra Pradesh", "sanction_order_number": "SO-AP-02"},  # L2 Recommended, L3 Pending
        {"candidate_id": 205, "state_name": "Andhra Pradesh", "sanction_order_number": "SO-AP-02"},  # L3 Returned to L2
        # Punjab - SO-PB-01
        {"candidate_id": 206, "state_name": "Punjab", "sanction_order_number": "SO-PB-01"},          # COPS Verified, L4 Pending
        {"candidate_id": 207, "state_name": "Punjab", "sanction_order_number": "SO-PB-01"},          # L4 Returned to L3
        {"candidate_id": 208, "state_name": "Punjab", "sanction_order_number": "SO-PB-01"},          # BL Approved
        # Resubmitted candidate in Punjab (historical return_history, active_return cleared)
        {"candidate_id": 209, "state_name": "Punjab", "sanction_order_number": "SO-PB-02"},          # Resubmitted, L2 Pending
        # Duplicate candidate row should be ignored
        {"candidate_id": 209, "state_name": "Punjab", "sanction_order_number": "SO-PB-02"},
    ]
    audits = [
        # 201: Draft (not uploaded)
        {"id": "d1", "candidate_id": 201, "audit_status": "DRAFT", "cpass_status": "PENDING", "signoff_details": {}, "finalized_at": None, "updated_at": "2026-01-10T10:00:00Z"},
        # 202: Uploaded, L2 Pending (older duplicate audit should be ignored)
        {"id": "d2-old", "candidate_id": 202, "audit_status": "DRAFT", "cpass_status": "PENDING", "signoff_details": {}, "finalized_at": None, "updated_at": "2026-01-09T10:00:00Z"},
        {"id": "d2-new", "candidate_id": 202, "audit_status": "SUBMITTED", "cpass_status": "PENDING", "signoff_details": {"review_stages": {"ch": {"status": "Pending"}}}, "finalized_at": "2026-01-10T10:00:00Z", "updated_at": "2026-01-11T10:00:00Z"},
        # 203: Returned twice by L2 in return_history, currently RETURNED_TO_L1 (counted once)
        {
            "id": "d3", "candidate_id": 203, "audit_status": "RETURNED_TO_L1", "cpass_status": "RETURNED_TO_L1",
            "signoff_details": {
                "active_return": {"stage": "CH", "returned_by_stage": "L2", "destination": "L1"},
                "return_history": [
                    {"stage": "CH", "returned_by_stage": "L2", "destination": "L1"},
                    {"stage": "CH", "returned_by_stage": "L2", "destination": "L1"},
                ],
                "review_stages": {"ch": {"status": "Returned to L1"}},
            },
            "finalized_at": "2026-01-10T10:00:00Z", "updated_at": "2026-01-11T10:00:00Z",
        },
        # 204: L2 Recommended, L3 Pending
        {
            "id": "d4", "candidate_id": 204, "audit_status": "SUBMITTED", "cpass_status": "L2_APPROVED",
            "signoff_details": {"review_stages": {"ch": {"status": "Recommended"}, "cops": {"status": "Pending"}}},
            "finalized_at": "2026-01-10T10:00:00Z", "updated_at": "2026-01-11T10:00:00Z",
        },
        # 205: L3 Returned to L2 -> L3 Returned = 1, L2 Pending = +1 (overlaps with L2 Pending)
        {
            "id": "d5", "candidate_id": 205, "audit_status": "SUBMITTED", "cpass_status": "PENDING",
            "signoff_details": {
                "active_return": {"stage": "COPS", "returned_by_stage": "L3", "destination": "L2"},
                "review_stages": {"ch": {"status": "Pending"}, "cops": {"status": "Pending"}},
            },
            "finalized_at": "2026-01-10T10:00:00Z", "updated_at": "2026-01-11T10:00:00Z",
        },
        # 206: COPS Verified, L4 Pending
        {
            "id": "d6", "candidate_id": 206, "audit_status": "SUBMITTED", "cpass_status": "VERIFIED",
            "signoff_details": {"review_stages": {"ch": {"status": "Recommended"}, "cops": {"status": "Verified"}, "bl": {"status": "Pending"}}},
            "finalized_at": "2026-01-10T10:00:00Z", "updated_at": "2026-01-11T10:00:00Z",
        },
        # 207: L4 Returned to L3 -> L4 Returned = 1, L3 Pending = +1
        {
            "id": "d7", "candidate_id": 207, "audit_status": "SUBMITTED", "cpass_status": "L2_APPROVED",
            "signoff_details": {
                "active_return": {"stage": "BL", "returned_by_stage": "L4", "destination": "L3"},
                "review_stages": {"ch": {"status": "Recommended"}, "cops": {"status": "Pending"}, "bl": {"status": "Pending"}},
            },
            "finalized_at": "2026-01-10T10:00:00Z", "updated_at": "2026-01-11T10:00:00Z",
        },
        # 208: BL Approved
        {
            "id": "d8", "candidate_id": 208, "audit_status": "SUBMITTED", "cpass_status": "BL_APPROVED",
            "signoff_details": {"review_stages": {"ch": {"status": "Recommended"}, "cops": {"status": "Verified"}, "bl": {"status": "Approved"}}},
            "finalized_at": "2026-01-10T10:00:00Z", "updated_at": "2026-01-11T10:00:00Z",
        },
        # 209: Resubmitted after historical L2 return (active_return is None)
        {
            "id": "d9", "candidate_id": 209, "audit_status": "SUBMITTED", "cpass_status": "PENDING",
            "signoff_details": {
                "active_return": None,
                "return_history": [{"stage": "CH", "returned_by_stage": "L2", "destination": "L1"}],
                "review_stages": {"ch": {"status": "Pending"}},
            },
            "finalized_at": "2026-01-10T10:00:00Z", "updated_at": "2026-01-12T10:00:00Z",
        },
    ]
    mock_sb = _make_mock_supabase(candidates=cands, audits=audits)
    with patch("app.routers.ceo_dashboard.supabase", mock_sb):
        app.dependency_overrides[get_current_user] = lambda: L5_CEO_USER

        # 1. All States
        res_all = client.get("/dashboard/ceo/pipeline")
        assert res_all.status_code == 200
        assert res_all.json()["stage_summary"] == [
            {"particulars": "Placement Executive", "total_received": 9, "uploaded_cleared": 8, "pending": 1, "returned": None},
            {"particulars": "Centre Head", "total_received": 8, "uploaded_cleared": 4, "pending": 3, "returned": 1},
            {"particulars": "COPS", "total_received": 5, "uploaded_cleared": 2, "pending": 2, "returned": 1},
            {"particulars": "Business Leader", "total_received": 3, "uploaded_cleared": 1, "pending": 1, "returned": 1},
        ]

        # 2. Andhra Pradesh only
        res_ap = client.get("/dashboard/ceo/pipeline", params={"state": "Andhra Pradesh"})
        assert res_ap.status_code == 200
        assert res_ap.json()["stage_summary"] == [
            {"particulars": "Placement Executive", "total_received": 5, "uploaded_cleared": 4, "pending": 1, "returned": None},
            {"particulars": "Centre Head", "total_received": 4, "uploaded_cleared": 1, "pending": 2, "returned": 1},
            {"particulars": "COPS", "total_received": 2, "uploaded_cleared": 0, "pending": 1, "returned": 1},
            {"particulars": "Business Leader", "total_received": 0, "uploaded_cleared": 0, "pending": 0, "returned": 0},
        ]

        # 3. Punjab only
        res_pb = client.get("/dashboard/ceo/pipeline", params={"state": "Punjab"})
        assert res_pb.status_code == 200
        assert res_pb.json()["stage_summary"] == [
            {"particulars": "Placement Executive", "total_received": 4, "uploaded_cleared": 4, "pending": 0, "returned": None},
            {"particulars": "Centre Head", "total_received": 4, "uploaded_cleared": 3, "pending": 1, "returned": 0},
            {"particulars": "COPS", "total_received": 3, "uploaded_cleared": 2, "pending": 1, "returned": 0},
            {"particulars": "Business Leader", "total_received": 3, "uploaded_cleared": 1, "pending": 1, "returned": 1},
        ]

        # 4. Project filter (Punjab + SO-PB-02)
        res_proj = client.get("/dashboard/ceo/pipeline", params={"state": "Punjab", "project": "SO-PB-02"})
        assert res_proj.status_code == 200
        assert res_proj.json()["stage_summary"] == [
            {"particulars": "Placement Executive", "total_received": 1, "uploaded_cleared": 1, "pending": 0, "returned": None},
            {"particulars": "Centre Head", "total_received": 1, "uploaded_cleared": 0, "pending": 1, "returned": 0},
            {"particulars": "COPS", "total_received": 0, "uploaded_cleared": 0, "pending": 0, "returned": 0},
            {"particulars": "Business Leader", "total_received": 0, "uploaded_cleared": 0, "pending": 0, "returned": 0},
        ]
    app.dependency_overrides.clear()


def test_ceo_stage_summary_downstream_returns_to_l1_and_unclassified_statuses():
    """Verify L3/L4 returns to L1 reconcile upstream cleared counts and missing/unclassified statuses are handled safely."""
    cands = [
        {"candidate_id": 301, "state_name": "West Bengal", "sanction_order_number": "SO-WB-01"},  # L3 returned to L1
        {"candidate_id": 302, "state_name": "West Bengal", "sanction_order_number": "SO-WB-01"},  # L4 returned to L1
        {"candidate_id": 303, "state_name": "West Bengal", "sanction_order_number": "SO-WB-01"},  # Missing audit (not uploaded)
        {"candidate_id": 304, "state_name": "West Bengal", "sanction_order_number": "SO-WB-01"},  # Submitted with unknown/empty cpass_status
    ]
    audits = [
        {
            "id": "wb-1", "candidate_id": 301, "audit_status": "RETURNED_TO_L1", "cpass_status": "RETURNED_TO_L1",
            "signoff_details": {
                "active_return": {"stage": "COPS", "returned_by_stage": "L3", "destination": "L1"},
                "review_stages": {"ch": {"status": "Returned to L1"}, "cops": {"status": "Pending"}},
            },
            "finalized_at": "2026-01-10T10:00:00Z", "updated_at": "2026-01-11T10:00:00Z",
        },
        {
            "id": "wb-2", "candidate_id": 302, "audit_status": "RETURNED_TO_L1", "cpass_status": "RETURNED_TO_L1",
            "signoff_details": {
                "active_return": {"stage": "BL", "returned_by_stage": "L4", "destination": "L1"},
                "review_stages": {"ch": {"status": "Returned to L1"}, "cops": {"status": "Pending"}, "bl": {"status": "Pending"}},
            },
            "finalized_at": "2026-01-10T10:00:00Z", "updated_at": "2026-01-11T10:00:00Z",
        },
        {
            "id": "wb-4", "candidate_id": 304, "audit_status": "SUBMITTED", "cpass_status": "",
            "signoff_details": None,
            "finalized_at": "2026-01-10T10:00:00Z", "updated_at": "2026-01-11T10:00:00Z",
        },
    ]
    mock_sb = _make_mock_supabase(candidates=cands, audits=audits)
    with patch("app.routers.ceo_dashboard.supabase", mock_sb):
        app.dependency_overrides[get_current_user] = lambda: L5_CEO_USER
        res = client.get("/dashboard/ceo/pipeline", params={"state": "West Bengal"})
        assert res.status_code == 200
        summary = res.json()["stage_summary"]
        assert summary == [
            {"particulars": "Placement Executive", "total_received": 4, "uploaded_cleared": 3, "pending": 1, "returned": None},
            {"particulars": "Centre Head", "total_received": 3, "uploaded_cleared": 2, "pending": 1, "returned": 0},
            {"particulars": "COPS", "total_received": 2, "uploaded_cleared": 1, "pending": 0, "returned": 1},
            {"particulars": "Business Leader", "total_received": 1, "uploaded_cleared": 0, "pending": 0, "returned": 1},
        ]
        # Verify every stage reconciles Total Received == Cleared + Pending + Returned
        for row in summary:
            assert row["total_received"] == row["uploaded_cleared"] + row["pending"] + (row["returned"] or 0)
    app.dependency_overrides.clear()

from datetime import datetime, timedelta, timezone

import jwt
from app.config import get_settings
from app.models import Employee, EmployeeRole
from app.services.security import create_access_token


def test_successful_login_and_current_user(client) -> None:
    response = client.post(
        "/api/auth/login",
        json={"email": "admin@datastraw.test", "password": "DemoAdmin!234"},
    )
    assert response.status_code == 200
    token = response.json()["access_token"]
    assert response.json()["token_type"] == "bearer"

    current_user = client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert current_user.status_code == 200
    assert current_user.json()["email"] == "admin@datastraw.test"
    assert current_user.json()["role"] == EmployeeRole.ADMIN.value


def test_existing_health_endpoint_remains_public(client) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "datastraw-api"}


def test_incorrect_password_is_rejected(client) -> None:
    response = client.post(
        "/api/auth/login",
        json={"email": "admin@datastraw.test", "password": "incorrect"},
    )
    assert response.status_code == 401


def test_invalid_and_expired_jwts_are_rejected(client) -> None:
    invalid = client.get(
        "/api/auth/me", headers={"Authorization": "Bearer not-a-valid-jwt"}
    )
    assert invalid.status_code == 401

    expired_token = create_access_token(
        "00000000-0000-0000-0000-000000000001",
        expires_delta=timedelta(seconds=-1),
    )
    expired = client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {expired_token}"}
    )
    assert expired.status_code == 401

    invalid_subject_token = create_access_token("not-an-employee-uuid")
    invalid_subject = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {invalid_subject_token}"},
    )
    assert invalid_subject.status_code == 401


def test_role_based_pod_access(client) -> None:
    admin_login = client.post(
        "/api/auth/login",
        json={"email": "admin@datastraw.test", "password": "DemoAdmin!234"},
    )
    admin_token = admin_login.json()["access_token"]
    admin_pods = client.get(
        "/api/pods", headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert admin_pods.status_code == 200
    assert len(admin_pods.json()) == 5

    operations_login = client.post(
        "/api/auth/login",
        json={"email": "operations@datastraw.test", "password": "DemoOps!234"},
    )
    operations_token = operations_login.json()["access_token"]
    operations_pods = client.get(
        "/api/pods", headers={"Authorization": f"Bearer {operations_token}"}
    )
    assert operations_pods.status_code == 200
    assert len(operations_pods.json()) == 5

    employee_login = client.post(
        "/api/auth/login",
        json={
            "email": "employee01@datastraw.test",
            "password": "DemoEmployee!234",
        },
    )
    employee_token = employee_login.json()["access_token"]
    forbidden = client.get(
        "/api/pods", headers={"Authorization": f"Bearer {employee_token}"}
    )
    assert forbidden.status_code == 403


def test_role_is_loaded_from_database_not_client_token_claims(client, db_session) -> None:
    employee = db_session.query(Employee).filter_by(
        email="employee01@datastraw.test"
    ).one()
    now = datetime.now(timezone.utc)
    settings = get_settings()
    token = jwt.encode(
        {
            "sub": str(employee.id),
            "role": EmployeeRole.ADMIN.value,
            "iat": now,
            "exp": now + timedelta(minutes=5),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    response = client.get(
        "/api/pods", headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 403

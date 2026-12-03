import hashlib

import pytest
from sqlalchemy import select

from app.main import SESSION_MAX_AGE
from app.models import LoginSession, PageDwellLog, now
from conftest import login


def report(client, page, headers=None):
    response = client.post('/api/v1/analytics/dwell',
                           json={'page': page, 'duration_seconds': 5}, headers=headers)
    assert response.status_code == 200


def test_dwell_records_identity_for_each_request(client, app):
    report(client, 'before_login')
    buyer = login(client)
    report(client, 'with_cookie')
    token = client.cookies.get('yandu_session')
    client.cookies.delete('yandu_session')
    report(client, 'with_bearer', {'Authorization': f'Bearer {token}'})

    with app.state.session_factory() as db:
        rows = db.execute(select(PageDwellLog.page, PageDwellLog.user_id)).all()
    assert dict(rows) == {'before_login': None, 'with_cookie': buyer['id'], 'with_bearer': buyer['id']}


@pytest.mark.parametrize('invalidated_by', ['idle_expiry', 'absolute_expiry', 'demo_disabled', 'logout'])
def test_invalid_sessions_leave_dwell_unattributed(client, app, invalidated_by):
    login(client)
    token = client.cookies.get('yandu_session')
    if invalidated_by == 'logout':
        assert client.post('/api/v1/auth/logout').is_success
        client.cookies.set('yandu_session', token)
    elif invalidated_by == 'demo_disabled':
        app.state.settings.demo_mode = False
    else:
        with app.state.session_factory() as db:
            session = db.get(LoginSession, hashlib.sha256(token.encode()).hexdigest())
            if invalidated_by == 'idle_expiry':
                session.expires_at = now()
            else:
                session.created_at = now() - SESSION_MAX_AGE
            db.commit()
    report(client, 'with_cookie')
    client.cookies.delete('yandu_session')
    report(client, 'with_bearer', {'Authorization': f'Bearer {token}'})
    with app.state.session_factory() as db:
        assert db.scalars(select(PageDwellLog.user_id)).all() == [None, None]

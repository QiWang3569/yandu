"""Locust load-test suite for Yandu non-AI services.

Select scenario via STRESS_SCENARIO env var (default: mixed):
  s1    - 高在線自動刷新負載 (conversations / notifications / announcements / messages)
  s2    - 首頁瀏覽 + 本地搜尋 + 相似商品 (含未登入真實瀏覽器 UA 觸發 visitor middleware)
  s3    - 登入尖峰干擾寫入 (password/login 佔 mutation_lock vs 聊天發訊息)
  s4    - 熱門商品 50 併發搶單正確性 (reserve 狀態機零超賣驗證)
  s5    - 大圖併發上傳 (Pillow 解碼縮圖記憶體/CPU 邊界)
  mixed - 全業務混合壓測 (45% 輪詢 + 35% 逛街搜尋 + 10% 聊天收藏 + 5% 登入 + 5% 傳圖 + 管理員看板)

Optional env vars:
  STRESS_FIXTURES=loadtest/data/fixtures.json
  STEPPED=1                 Enable 4-stage ramp: 30 -> 80 -> 150 -> 300 VU (90s each)
  INCLUDE_BAD_PASSWORD=1    In s3, send 30% wrong passwords to test shared-IP 429 limit
  SCRAPE_METRICS=1          In mixed, also scrape /metrics every 15s (useful without Prometheus)
"""

from __future__ import annotations

import itertools
import json
import os
import random
from pathlib import Path

from locust import HttpUser, LoadTestShape, between, constant_pacing, events, task

SCENARIO = os.getenv('STRESS_SCENARIO', 'mixed').strip().lower()
STEPPED = os.getenv('STEPPED', '0').strip() == '1'
INCLUDE_BAD_PASSWORD = os.getenv('INCLUDE_BAD_PASSWORD', '0').strip() == '1'
SCRAPE_METRICS = os.getenv('SCRAPE_METRICS', '0').strip() == '1'
FIXTURES_PATH = Path(
    os.getenv('STRESS_FIXTURES', str(Path(__file__).resolve().parent / 'data/fixtures.json'))
)

BROWSER_UA = (
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
    'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
)

if not FIXTURES_PATH.is_file():
    raise RuntimeError(
        f'Fixtures not found at {FIXTURES_PATH}. Run loadtest/seed_loadtest.py first.'
    )

FIXTURES = json.loads(FIXTURES_PATH.read_text(encoding='utf-8'))
ACTIVE_USERS = FIXTURES['active_users']
LOGIN_ACCOUNTS = FIXTURES['login_accounts']
ACTIVE_ITEM_IDS = FIXTURES['active_item_ids']
SEARCH_QUERIES = FIXTURES['search_queries']
DEAL_RACE = FIXTURES['deal_race']
ADMIN_TOKEN = FIXTURES['admin_token']
SAMPLE_IMAGE_BYTES = Path(FIXTURES['sample_image_path']).read_bytes()

_user_cycle = itertools.cycle(ACTIVE_USERS)
_login_cycle = itertools.cycle(LOGIN_ACCOUNTS)
_race_conv_iter = iter(DEAL_RACE['conversation_ids'])
_anon_ip_counter = itertools.count(1)
_s4_stats = {'ok_200': 0, 'conflict_409': 0, 'other_err': 0, 'total': 0}


def _browser_headers(ip_suffix: int | None = None) -> dict[str, str]:
    headers = {'User-Agent': BROWSER_UA}
    if ip_suffix is not None:
        a = (ip_suffix // 250) % 250 + 1
        b = (ip_suffix % 250) + 1
        headers['X-Forwarded-For'] = f'10.88.{a}.{b}'
    return headers


class BaseAuthUser(HttpUser):
    abstract = True

    def on_start(self):
        self.account = next(_user_cycle)
        self.client.cookies.set('yandu_session', self.account['token'])
        self.headers = _browser_headers()


class _PollingUser(BaseAuthUser):
    abstract = True
    # Frontend polls conversations/notifications/announcements every 10s, messages every 8s.
    wait_time = constant_pacing(10)

    @task
    def poll_cycle(self):
        self.client.get('/api/v1/conversations', headers=self.headers, name='GET /api/v1/conversations')
        self.client.get(
            '/api/v1/notifications/?unread_only=true',
            headers=self.headers,
            name='GET /api/v1/notifications/?unread_only=true',
        )
        self.client.get(
            '/api/v1/announcements/unread',
            headers=self.headers,
            name='GET /api/v1/announcements/unread',
        )
        convs = self.account.get('conversations') or []
        if convs:
            cid = random.choice(convs)
            self.client.get(
                f'/api/v1/conversations/{cid}/messages',
                headers=self.headers,
                name='GET /api/v1/conversations/:id/messages',
            )


class _BrowseSearchUser(HttpUser):
    abstract = True
    wait_time = between(1.0, 3.0)

    def on_start(self):
        self.logged_in = random.random() < 0.5
        self.ip_id = next(_anon_ip_counter)
        self.headers = _browser_headers(self.ip_id)
        if self.logged_in:
            account = next(_user_cycle)
            self.client.cookies.set('yandu_session', account['token'])

    @task(5)
    def browse_market(self):
        page = random.randint(1, 5)
        self.client.get(
            f'/api/v1/items/?page={page}&size=12&on_sale=true',
            headers=self.headers,
            name='GET /api/v1/items/ (browse)',
        )

    @task(3)
    def keyword_search(self):
        q = random.choice(SEARCH_QUERIES)
        self.client.get(
            f'/api/v1/items/?q={q}&page=1&size=12',
            headers=self.headers,
            name='GET /api/v1/items/?q=... (local search)',
        )

    @task(2)
    def view_item_and_similar(self):
        item_id = random.choice(ACTIVE_ITEM_IDS)
        self.client.get(
            f'/api/v1/items/{item_id}',
            headers=self.headers,
            name='GET /api/v1/items/:id',
        )
        self.client.get(
            f'/api/v1/items/{item_id}/similar?limit=6',
            headers=self.headers,
            name='GET /api/v1/items/:id/similar',
        )


class _ChatWriteUser(BaseAuthUser):
    abstract = True
    wait_time = between(1.5, 4.0)

    @task(3)
    def send_chat_message(self):
        convs = self.account.get('conversations') or []
        if not convs:
            return
        cid = random.choice(convs)
        self.client.post(
            f'/api/v1/conversations/{cid}/messages',
            json={'body': '压测消息：请问今天晚上可以在理科教学楼面交吗？', 'images': []},
            headers=self.headers,
            name='POST /api/v1/conversations/:id/messages',
        )

    @task(2)
    def toggle_favorite(self):
        # Control group: favorite does NOT acquire mutation_lock.
        item_id = random.choice(ACTIVE_ITEM_IDS)
        self.client.post(
            f'/api/v1/items/{item_id}/favorite',
            headers=self.headers,
            name='POST /api/v1/items/:id/favorite (no lock)',
        )


class _LoginSpikeUser(HttpUser):
    abstract = True
    wait_time = between(0.5, 2.0)

    def on_start(self):
        self.account = next(_login_cycle)
        self.headers = _browser_headers(next(_anon_ip_counter))

    @task
    def password_login(self):
        bad = INCLUDE_BAD_PASSWORD and random.random() < 0.3
        password = 'WrongPassword999' if bad else self.account['password']
        with self.client.post(
            '/api/v1/auth/password/login',
            json={'email': self.account['email'], 'password': password},
            headers=self.headers,
            name='POST /api/v1/auth/password/login',
            catch_response=True,
        ) as resp:
            if bad and resp.status_code == 401:
                resp.success()
            elif not bad and resp.status_code == 200:
                resp.success()
            else:
                resp.failure(f'unexpected status={resp.status_code}: {resp.text[:120]}')


class _DealRaceUser(HttpUser):
    abstract = True
    wait_time = between(60, 120)

    def on_start(self):
        self.client.cookies.set('yandu_session', DEAL_RACE['seller_token'])
        self.headers = _browser_headers()
        self.conv_id = next(_race_conv_iter, None)
        self.fired = False

    @task
    def attempt_reserve(self):
        if self.fired or not self.conv_id:
            return
        self.fired = True
        _s4_stats['total'] += 1
        with self.client.post(
            f'/api/v1/conversations/{self.conv_id}/deal',
            json={'action': 'reserve'},
            headers=self.headers,
            name='POST /api/v1/conversations/:id/deal (reserve race)',
            catch_response=True,
        ) as resp:
            if resp.status_code == 200:
                _s4_stats['ok_200'] += 1
                resp.success()
            elif resp.status_code == 409:
                _s4_stats['conflict_409'] += 1
                resp.success()
            else:
                _s4_stats['other_err'] += 1
                resp.failure(f'race error status={resp.status_code}: {resp.text[:120]}')


class _UploadUser(BaseAuthUser):
    abstract = True
    wait_time = between(2.0, 5.0)

    @task
    def upload_item_photo(self):
        self.client.post(
            '/api/v1/uploads',
            files={'file': ('stress_photo.jpg', SAMPLE_IMAGE_BYTES, 'image/jpeg')},
            headers=self.headers,
            name='POST /api/v1/uploads (~3MB JPG)',
        )


class _AdminDashboardUser(HttpUser):
    abstract = True
    fixed_count = 1
    wait_time = constant_pacing(15)

    def on_start(self):
        self.client.cookies.set('yandu_session', ADMIN_TOKEN)
        self.headers = _browser_headers()
        self.tick = 0

    @task
    def admin_background_load(self):
        self.tick += 1
        if SCRAPE_METRICS:
            self.client.get('/metrics', headers={'User-Agent': 'Prometheus/2.54'}, name='GET /metrics')
        if self.tick % 2 == 1:
            self.client.get(
                '/api/v1/admin/analytics/business-overview',
                headers=self.headers,
                name='GET /api/v1/admin/analytics/business-overview',
            )


# Dynamically expose ONLY the selected scenario's User classes to Locust.
if SCENARIO == 's1':
    class PollingUser(_PollingUser):
        weight = 1
elif SCENARIO == 's2':
    class BrowseSearchUser(_BrowseSearchUser):
        weight = 1
elif SCENARIO == 's3':
    class LoginSpikeUser(_LoginSpikeUser):
        weight = 1

    class ChatWriteUser(_ChatWriteUser):
        weight = 1
elif SCENARIO == 's4':
    class DealRaceUser(_DealRaceUser):
        weight = 1

    @events.test_stop.add_listener
    def _report_s4(environment, **kwargs):
        ok = _s4_stats['ok_200']
        c409 = _s4_stats['conflict_409']
        err = _s4_stats['other_err']
        total = _s4_stats['total']
        verdict = 'PASS (no oversell)' if (ok == 1 and err == 0 and total > 0) else 'FAIL'
        print(
            f'\n[S4 DEAL RACE VERDICT] total={total}, 200={ok} (expected 1), '
            f'409={c409} (expected {max(total - 1, 0)}), other_err={err} -> {verdict}\n'
        )
elif SCENARIO == 's5':
    class UploadUser(_UploadUser):
        weight = 1
elif SCENARIO == 'mixed':
    class PollingUser(_PollingUser):
        weight = 45

    class BrowseSearchUser(_BrowseSearchUser):
        weight = 35

    class ChatWriteUser(_ChatWriteUser):
        weight = 10

    class LoginSpikeUser(_LoginSpikeUser):
        weight = 5

    class UploadUser(_UploadUser):
        weight = 5

    class AdminDashboardUser(_AdminDashboardUser):
        fixed_count = 1
else:
    raise ValueError(f'Unknown STRESS_SCENARIO={SCENARIO!r}. Use s1, s2, s3, s4, s5, or mixed.')


if STEPPED:
    _stage_sec = int(os.getenv('STAGE_SECONDS', '90'))

    class SteppedLoadShape(LoadTestShape):
        """5-stage ramp + recovery tuned for 2C4G ECS: 30 -> 80 -> 150 -> 300 -> 30 VU."""

        stages = [
            {'duration': _stage_sec * 1, 'users': 30, 'spawn_rate': 5},
            {'duration': _stage_sec * 2, 'users': 80, 'spawn_rate': 10},
            {'duration': _stage_sec * 3, 'users': 150, 'spawn_rate': 15},
            {'duration': _stage_sec * 4, 'users': 300, 'spawn_rate': 25},
            {'duration': _stage_sec * 5, 'users': 30, 'spawn_rate': 25},
        ]

        def tick(self):
            run_time = self.get_run_time()
            for stage in self.stages:
                if run_time < stage['duration']:
                    return stage['users'], stage['spawn_rate']
            return None

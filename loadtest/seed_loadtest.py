"""Seed an isolated Yandu database with realistic volume for non-AI load testing.

Usage:
  # Against Docker stress Postgres (default):
  .venv/bin/python loadtest/seed_loadtest.py

  # Against isolated local SQLite fallback:
  .venv/bin/python loadtest/seed_loadtest.py \
      --database-url sqlite:///$(pwd)/loadtest/data/stress.db

  # Reset only S4 deal-race fixtures between repeated S4 runs:
  .venv/bin/python loadtest/seed_loadtest.py --reset-deals
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import secrets
import sys
import time
from datetime import timedelta
from pathlib import Path

from PIL import Image
from sqlalchemy import create_engine, delete, text, update
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

from app.database import prepare_database  # noqa: E402
from app.models import (  # noqa: E402
    ActionLog,
    Announcement,
    Base,
    ChatMessage,
    Conversation,
    Favorite,
    Intent,
    Item,
    LoginSession,
    Notification,
    PageDwellLog,
    User,
    VisitorEvent,
    now,
    uid,
)
from app.password_auth import hash_password  # noqa: E402
from app.schemas import CAMPUSES, CATEGORIES, CONDITIONS  # noqa: E402

DEFAULT_PG_URL = 'postgresql+psycopg://yandu:stress_password_only@127.0.0.1:5433/yandu_stress'
DEFAULT_PASSWORD = 'StressPass123'

ITEM_TEMPLATES = [
    ('捷安特 ATX 777 山地自行车', '燕园校内自提，车况良好，刚换过刹车片和链条，附车锁。', '校园出行与运动', ['自行车', '山地车', '捷安特', '代步']),
    ('iPad Air 5 64G 蓝色 + Apple Pencil', '九五新无划痕，贴了类纸膜，原装充电器齐全，适合课堂记笔记。', '数码与影音', ['iPad', '平板', '苹果', '手写笔']),
    ('Sony WH-1000XM4 降噪耳机', '图书馆自习神器，续航正常，带原装收纳盒和音频线。', '数码与影音', ['耳机', '降噪', '索尼', '自习']),
    ('高等代数 + 数学分析教材全套', '北大数院课程用书，书内有少量铅笔批注，附往年习题整理。', '课程资料与书籍', ['教材', '高代', '数分', '考研']),
    ('美的宿舍迷你电煮锅 1.5L', '功率 600W 宿舍可用不跳闸，不粘锅涂层完好，送蒸笼。', '宿舍生活与家电', ['电煮锅', '宿舍', '小家电', '厨具']),
    ('显示器 27寸 4K IPS 戴尔 U2723QE', '色彩很准，支持 Type-C 一线连 MacBook 反向供电 90W。', '数码与影音', ['显示器', '4K', '戴尔', '外接屏']),
    ('小米台灯 Pro 护眼学习灯', '支持米家 App 调光调色温，几乎全新，毕业低价出。', '宿舍生活与家电', ['台灯', '小米', '护眼', '毕业清仓']),
    ('机械键盘 Keychron K2 蓝牙双模', '茶轴手感清脆，支持 Mac/Win 切换，附拔键器和防尘罩。', '数码与影音', ['键盘', '机械键盘', '蓝牙', '办公']),
    ('羽毛球拍 尤尼克斯 天斧 77 Pro', '4U G5 已拉 26 磅 BG80 线，邱德拔体育馆可当面验货。', '校园出行与运动', ['羽毛球拍', '尤尼克斯', '运动', '体育馆']),
    ('北大文创连帽卫衣 L码 藏青色', '仅试穿一次洗过，尺码偏大转给有缘同学，燕园面交。', '美妆服饰与周边', ['卫衣', '文创', '服饰', '北大']),
    ('计算机系统深入理解 CSAPP 第三版', '影印精装版，几乎全新无笔记，计科核心课必备教材。', '课程资料与书籍', ['CSAPP', '计算机', '教材', '专业书']),
    ('折叠电动滑板车 九号 F25', '续航 20 公里，校内通勤非常方便，原装充电器与发票都在。', '校园出行与运动', ['滑板车', '九号', '电动', '代步']),
]

SEARCH_QUERIES = [
    '自行车', 'iPad', '耳机', '教材', '台灯', '键盘', '显示器', '羽毛球拍',
    '卫衣', 'CSAPP', '滑板车', '电煮锅', '降噪', '毕业清仓', '小米',
]


def ensure_sample_image(path: Path, target_w: int = 2400, target_h: int = 1600) -> Path:
    """Create a realistic high-entropy JPEG (~3-4 MB, safely under 6 MB limit) for upload stress tests."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.stat().st_size > 1_000_000:
        return path
    # High-entropy pixel noise keeps JPEG file size realistic without needing external photos.
    raw = os.urandom(target_w * target_h * 3)
    img = Image.frombytes('RGB', (target_w, target_h), raw)
    img.save(path, 'JPEG', quality=88)
    return path


def clear_tables(db):
    tables = list(Base.metadata.sorted_tables)
    if db.bind.dialect.name == 'postgresql':
        table_names = ', '.join(f'"{t.name}"' for t in tables)
        if table_names:
            db.execute(text(f'TRUNCATE TABLE {table_names} CASCADE'))
    else:
        for table in reversed(tables):
            db.execute(table.delete())
    db.commit()


def reset_deal_race_fixtures(db, fixtures_path: Path):
    if not fixtures_path.is_file():
        raise SystemExit(f'Missing {fixtures_path}; run full seed first.')
    data = json.loads(fixtures_path.read_text(encoding='utf-8'))
    hot_item_id = data['deal_race']['item_id']
    conv_ids = data['deal_race']['conversation_ids']
    db.execute(update(Item).where(Item.id == hot_item_id).values(status='ACTIVE'))
    db.execute(
        update(Conversation)
        .where(Conversation.id.in_(conv_ids))
        .values(deal_status='REQUESTED')
    )
    db.commit()
    print(f'Reset S4 deal race: item={hot_item_id} ACTIVE, {len(conv_ids)} conversations REQUESTED.')


def seed_all(args):
    t0 = time.perf_counter()
    rng = random.Random(args.seed)
    base_now = now()

    connect_args = {'check_same_thread': False, 'timeout': 30} if args.database_url.startswith('sqlite') else {}
    engine = create_engine(args.database_url, connect_args=connect_args, pool_pre_ping=True)
    prepare_database(engine)
    SessionLocal = sessionmaker(engine, expire_on_commit=False)

    fixtures_path = Path(args.fixtures)
    fixtures_path.parent.mkdir(parents=True, exist_ok=True)

    with SessionLocal() as db:
        if args.reset_deals:
            reset_deal_race_fixtures(db, fixtures_path)
            return

        if not args.no_clear:
            print('Clearing existing rows in stress database...')
            clear_tables(db)

        print('Hashing shared test password once (scrypt)...')
        shared_pw_hash = hash_password(DEFAULT_PASSWORD)

        # 1. Users + LoginSessions
        print(f'Creating {args.users} users + 1 admin + 1 hot seller...')
        users: list[User] = []
        sessions: list[LoginSession] = []
        active_tokens: list[dict] = []
        login_accounts: list[dict] = []

        admin_id = 'lt-admin-0001'
        admin_token = 'lt-tok-admin-' + secrets.token_hex(16)
        users.append(
            User(
                id=admin_id,
                nickname='压测管理员',
                campus='燕园校本部',
                role='admin',
                email='lt_admin@pku.edu.cn',
                password_hash=shared_pw_hash,
                created_at=base_now - timedelta(days=30),
            )
        )
        sessions.append(
            LoginSession(
                token_hash=hashlib.sha256(admin_token.encode()).hexdigest(),
                user_id=admin_id,
                expires_at=base_now + timedelta(days=7),
                created_at=base_now,
                refreshed_at=base_now,
            )
        )

        hot_seller_id = 'lt-hot-seller'
        hot_seller_token = 'lt-tok-hotseller-' + secrets.token_hex(16)
        users.append(
            User(
                id=hot_seller_id,
                nickname='抢单商品卖家',
                campus='燕园校本部',
                role='student',
                email='lt_hot_seller@stu.pku.edu.cn',
                password_hash=shared_pw_hash,
                created_at=base_now - timedelta(days=25),
            )
        )
        sessions.append(
            LoginSession(
                token_hash=hashlib.sha256(hot_seller_token.encode()).hexdigest(),
                user_id=hot_seller_id,
                expires_at=base_now + timedelta(days=7),
                created_at=base_now,
                refreshed_at=base_now,
            )
        )

        student_ids: list[str] = []
        for idx in range(args.users):
            user_id = f'lt-user-{idx:04d}'
            email = f'lt_user_{idx:04d}@stu.pku.edu.cn'
            student_ids.append(user_id)
            users.append(
                User(
                    id=user_id,
                    nickname=f'燕园同学{idx:04d}',
                    campus=rng.choice(CAMPUSES[:-1]),
                    role='student',
                    email=email,
                    password_hash=shared_pw_hash,
                    created_at=base_now - timedelta(days=rng.randint(0, 29), minutes=rng.randint(0, 1400)),
                )
            )
            if idx < args.users - 50:
                token = f'lt-tok-{idx:04d}-' + secrets.token_hex(12)
                sessions.append(
                    LoginSession(
                        token_hash=hashlib.sha256(token.encode()).hexdigest(),
                        user_id=user_id,
                        expires_at=base_now + timedelta(days=7),
                        created_at=base_now,
                        refreshed_at=base_now,
                    )
                )
                active_tokens.append({'user_id': user_id, 'token': token, 'conversations': []})
            else:
                login_accounts.append({'user_id': user_id, 'email': email, 'password': DEFAULT_PASSWORD})

        db.bulk_save_objects(users)
        db.bulk_save_objects(sessions)
        db.commit()

        # 2. Items
        print(f'Creating {args.items} items (+1 hot deal-race item)...')
        items: list[Item] = []
        active_item_ids: list[str] = []
        sold_items_meta: list[tuple[str, str, object]] = []

        hot_item_id = 'lt-hot-item-0001'
        items.append(
            Item(
                id=hot_item_id,
                seller_id=hot_seller_id,
                title='【抢单压测】99新 MacBook Air M2 16G+512G 校园特价',
                description='高并发抢单状态机压测专用商品，仅供 S4 场景验证并发锁与零超卖。',
                category='数码与影音',
                tags=['MacBook', '电脑', '特价'],
                price_cents=450000,
                campus='燕园校本部',
                condition_grade='95新',
                images=[],
                status='ACTIVE',
                created_at=base_now - timedelta(hours=2),
            )
        )

        for idx in range(args.items):
            tpl_title, tpl_desc, category, tags = ITEM_TEMPLATES[idx % len(ITEM_TEMPLATES)]
            item_id = f'lt-item-{idx:05d}'
            seller_id = student_ids[idx % len(student_ids)]
            r = rng.random()
            if r < 0.68:
                status = 'ACTIVE'
            elif r < 0.88:
                status = 'SOLD'
            elif r < 0.94:
                status = 'RESERVED'
            else:
                status = 'EXPIRED'
            age_days = rng.randint(0, 29)
            created_at = base_now - timedelta(days=age_days, minutes=rng.randint(0, 1400))
            price_cents = rng.randint(15, 3500) * 100
            items.append(
                Item(
                    id=item_id,
                    seller_id=seller_id,
                    title=f'{tpl_title} #{idx}',
                    description=f'{tpl_desc} 编号 {idx}，欢迎私聊看细节。',
                    category=category,
                    tags=tags,
                    price_cents=price_cents,
                    campus=rng.choice(CAMPUSES),
                    condition_grade=rng.choice(CONDITIONS),
                    images=[],
                    status=status,
                    created_at=created_at,
                )
            )
            if status == 'ACTIVE':
                active_item_ids.append(item_id)
            elif status == 'SOLD':
                sold_items_meta.append((item_id, seller_id, created_at))

        db.bulk_save_objects(items)
        db.commit()

        # 3. Favorites (gives recommended sort + item_out realistic lookups)
        print('Creating favorites...')
        fav_pairs: set[tuple[str, str]] = set()
        favorites: list[Favorite] = []
        for u in active_tokens:
            for item_id in rng.sample(active_item_ids, k=min(8, len(active_item_ids))):
                pair = (u['user_id'], item_id)
                if pair not in fav_pairs:
                    fav_pairs.add(pair)
                    favorites.append(Favorite(user_id=pair[0], item_id=pair[1]))
        db.bulk_save_objects(favorites)
        db.commit()

        # 4. Conversations + ChatMessages + ActionLogs (for SOLD items)
        print(f'Creating {args.conversations} conversations + messages + 50 S4 race conversations...')
        convs: list[Conversation] = []
        messages: list[ChatMessage] = []
        action_logs: list[ActionLog] = []
        seen_conv_pairs: set[tuple[str, str]] = set()
        user_conv_map: dict[str, list[str]] = {u['user_id']: [] for u in active_tokens}

        # S4: 50 concurrent buyer conversations on hot_item_id in REQUESTED state
        deal_race_conv_ids: list[str] = []
        for i in range(50):
            buyer_id = student_ids[i]
            conv_id = f'lt-race-conv-{i:03d}'
            deal_race_conv_ids.append(conv_id)
            seen_conv_pairs.add((hot_item_id, buyer_id))
            convs.append(
                Conversation(
                    id=conv_id,
                    item_id=hot_item_id,
                    buyer_id=buyer_id,
                    seller_id=hot_seller_id,
                    created_at=base_now - timedelta(minutes=30),
                    last_message_at=base_now - timedelta(minutes=5),
                    deal_status='REQUESTED',
                )
            )
            messages.append(
                ChatMessage(
                    id=uid(),
                    conversation_id=conv_id,
                    sender_id=buyer_id,
                    body='我已申请预订，请确认',
                    created_at=base_now - timedelta(minutes=5),
                )
            )

        # Confirmed conversations for SOLD items so business-overview confirmed_deals join has rows
        for item_id, seller_id, item_created in sold_items_meta[:300]:
            buyer_id = rng.choice(student_ids)
            if buyer_id == seller_id or (item_id, buyer_id) in seen_conv_pairs:
                continue
            seen_conv_pairs.add((item_id, buyer_id))
            conv_id = uid()
            confirm_at = item_created + timedelta(hours=rng.randint(2, 96))
            if confirm_at > base_now:
                confirm_at = base_now - timedelta(minutes=5)
            convs.append(
                Conversation(
                    id=conv_id,
                    item_id=item_id,
                    buyer_id=buyer_id,
                    seller_id=seller_id,
                    created_at=item_created + timedelta(minutes=30),
                    last_message_at=confirm_at,
                    deal_status='CONFIRMED',
                )
            )
            action_logs.append(
                ActionLog(
                    id=uid(),
                    actor_id=buyer_id,
                    action='deal.confirm',
                    target_id=conv_id,
                    detail='',
                    created_at=confirm_at,
                )
            )

        # Normal active conversations distributed across active_tokens so each user has ~12-18 conversations
        item_seller_lookup = {it.id: it.seller_id for it in items}
        created_normal = 0
        attempts = 0
        while created_normal < args.conversations and attempts < args.conversations * 6:
            attempts += 1
            buyer_entry = active_tokens[created_normal % len(active_tokens)]
            buyer_id = buyer_entry['user_id']
            item_id = rng.choice(active_item_ids)
            seller_id = item_seller_lookup[item_id]
            if buyer_id == seller_id or (item_id, buyer_id) in seen_conv_pairs:
                continue
            seen_conv_pairs.add((item_id, buyer_id))
            conv_id = uid()
            conv_created = base_now - timedelta(days=rng.randint(0, 14), minutes=rng.randint(10, 1200))
            msg_count = args.messages_per_conv
            last_msg_at = conv_created
            for m in range(msg_count):
                msg_at = conv_created + timedelta(minutes=(m + 1) * 5)
                if msg_at > base_now:
                    msg_at = base_now - timedelta(seconds=(msg_count - m) * 10)
                sender = buyer_id if m % 2 == 0 else seller_id
                read_at = None if (m == msg_count - 1 and rng.random() < 0.35) else msg_at + timedelta(seconds=30)
                messages.append(
                    ChatMessage(
                        id=uid(),
                        conversation_id=conv_id,
                        sender_id=sender,
                        body=f'请问这件商品还在吗？第 {m + 1} 条测试消息。',
                        created_at=msg_at,
                        read_at=read_at,
                    )
                )
                last_msg_at = msg_at

            convs.append(
                Conversation(
                    id=conv_id,
                    item_id=item_id,
                    buyer_id=buyer_id,
                    seller_id=seller_id,
                    created_at=conv_created,
                    last_message_at=last_msg_at,
                    deal_status='NONE',
                )
            )
            user_conv_map[buyer_id].append(conv_id)
            if seller_id in user_conv_map:
                user_conv_map[seller_id].append(conv_id)
            created_normal += 1

        db.bulk_save_objects(convs)
        db.commit()
        # Chunk message inserts for speed & bounded memory
        for start in range(0, len(messages), 2000):
            db.bulk_save_objects(messages[start:start + 2000])
            db.commit()
        if action_logs:
            db.bulk_save_objects(action_logs)
            db.commit()

        for u in active_tokens:
            u['conversations'] = user_conv_map[u['user_id']][:20]

        # 5. Intents + Notifications (feeds S1 /api/v1/notifications/?unread_only=true N+1)
        print('Creating intents and unread notifications...')
        intents: list[Intent] = []
        notifications: list[Notification] = []
        for u in active_tokens:
            intent_id = uid()
            kw = rng.choice(SEARCH_QUERIES)
            intents.append(
                Intent(
                    id=intent_id,
                    buyer_id=u['user_id'],
                    raw_query=f'想收一个二手{kw}，燕园自提',
                    category=rng.choice(CATEGORIES),
                    max_price_cents=rng.randint(200, 2000) * 100,
                    campus='燕园校本部',
                    keywords=[kw],
                    status='ACTIVE',
                    embedding_model='local-keyword',
                    created_at=base_now - timedelta(days=rng.randint(0, 10)),
                )
            )
            for item_id in rng.sample(active_item_ids, k=min(args.notifications_per_user, len(active_item_ids))):
                notifications.append(
                    Notification(
                        id=uid(),
                        buyer_id=u['user_id'],
                        intent_id=intent_id,
                        item_id=item_id,
                        score=round(rng.uniform(0.75, 0.98), 3),
                        reason='关键词与预算匹配',
                        verdict='MATCH',
                        questions=[],
                        evidence=[],
                        review_mode='local',
                        is_read=False,
                        created_at=base_now - timedelta(hours=rng.randint(1, 72)),
                    )
                )
        db.bulk_save_objects(intents)
        db.commit()
        for start in range(0, len(notifications), 2000):
            db.bulk_save_objects(notifications[start:start + 2000])
            db.commit()

        # 6. Announcements
        announcements = [
            Announcement(
                id=uid(),
                title=f'燕渡校园交易提醒 #{i + 1}',
                body='请在校内公共区域完成线下验货与交易，注意保护个人隐私。',
                kind='公告',
                active=True,
                created_at=base_now - timedelta(days=i + 1),
            )
            for i in range(5)
        ]
        db.bulk_save_objects(announcements)
        db.commit()

        # 7. VisitorEvents + PageDwellLogs (feeds /metrics and business-overview full-table scans)
        print(f'Creating {args.visitor_events} visitor events + {args.dwell_logs} dwell logs...')
        event_types = ['BROWSE', 'BROWSE', 'BROWSE', 'HIT_LOGIN_PROMPT', 'SEND_CODE', 'REGISTERED']
        ve_batch: list[VisitorEvent] = []
        for i in range(args.visitor_events):
            ve_batch.append(
                VisitorEvent(
                    id=uid(),
                    vid=f'ltvid{i % 5000:08d}',
                    event_type=event_types[i % len(event_types)],
                    created_at=base_now - timedelta(days=rng.randint(0, 14), minutes=rng.randint(0, 1400)),
                )
            )
            if len(ve_batch) >= 5000:
                db.bulk_save_objects(ve_batch)
                db.commit()
                ve_batch.clear()
        if ve_batch:
            db.bulk_save_objects(ve_batch)
            db.commit()

        pages = ['market', 'item_detail', 'item_detail', 'wanted', 'chat', 'publish']
        dwell_batch: list[PageDwellLog] = []
        for i in range(args.dwell_logs):
            pg = pages[i % len(pages)]
            dwell_batch.append(
                PageDwellLog(
                    id=uid(),
                    vid=f'ltvid{i % 3000:08d}',
                    user_id=student_ids[i % len(student_ids)] if i % 3 != 0 else None,
                    page=pg,
                    item_id=active_item_ids[i % len(active_item_ids)] if pg == 'item_detail' else None,
                    duration_seconds=rng.randint(5, 240),
                    created_at=base_now - timedelta(days=rng.randint(0, 14), minutes=rng.randint(0, 1400)),
                )
            )
            if len(dwell_batch) >= 5000:
                db.bulk_save_objects(dwell_batch)
                db.commit()
                dwell_batch.clear()
        if dwell_batch:
            db.bulk_save_objects(dwell_batch)
            db.commit()

        # Analyze Postgres statistics after bulk insert so planner has accurate stats
        if engine.dialect.name == 'postgresql':
            db.execute(text('ANALYZE'))
            db.commit()

    sample_image = ensure_sample_image(fixtures_path.parent / 'sample_upload.jpg')
    fixtures = {
        'generated_at': base_now.isoformat(),
        'database_url_dialect': engine.dialect.name,
        'admin_token': admin_token,
        'active_users': active_tokens,
        'login_accounts': login_accounts,
        'active_item_ids': active_item_ids[:1000],
        'search_queries': SEARCH_QUERIES,
        'deal_race': {
            'item_id': hot_item_id,
            'seller_id': hot_seller_id,
            'seller_token': hot_seller_token,
            'conversation_ids': deal_race_conv_ids,
        },
        'sample_image_path': str(sample_image),
    }
    fixtures_path.write_text(json.dumps(fixtures, ensure_ascii=False, indent=2), encoding='utf-8')
    elapsed = time.perf_counter() - t0
    print(
        f'Done in {elapsed:.1f}s -> {fixtures_path} '
        f'(users={len(users)}, items={len(items)}, convs={len(convs)}, '
        f'messages={len(messages)}, notifications={len(notifications)}, '
        f'sample_image={sample_image.stat().st_size / 1024 / 1024:.2f} MB)'
    )


def parse_args():
    p = argparse.ArgumentParser(description='Seed isolated Yandu stress-test DB')
    p.add_argument('--database-url', default=os.getenv('STRESS_DATABASE_URL', DEFAULT_PG_URL))
    p.add_argument('--fixtures', default=str(ROOT / 'loadtest/data/fixtures.json'))
    p.add_argument('--users', type=int, default=300)
    p.add_argument('--items', type=int, default=3000)
    p.add_argument('--conversations', type=int, default=1500)
    p.add_argument('--messages-per-conv', type=int, default=8)
    p.add_argument('--notifications-per-user', type=int, default=12)
    p.add_argument('--visitor-events', type=int, default=50000)
    p.add_argument('--dwell-logs', type=int, default=20000)
    p.add_argument('--seed', type=int, default=20261210)
    p.add_argument('--no-clear', action='store_true')
    p.add_argument('--reset-deals', action='store_true', help='Reset only S4 deal-race rows')
    return p.parse_args()


if __name__ == '__main__':
    seed_all(parse_args())

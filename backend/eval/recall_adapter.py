"""Offline 2.3 replay of application retrieval using a private synthetic inventory."""
from contextlib import contextmanager
from datetime import datetime
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import concepts, models, search

from .pool_schema import PoolItem

VERSION = 'app-retrieval-1'
PAGE_SIZE = 12
BUYER_LIMIT = 10
SELLER = 'synthetic-seller'


def _item(record):
    item = PoolItem.from_row(record)
    return models.Item(
        id=item.id, seller_id=SELLER, title=item.title,
        description=item.description, tags=item.tags,
        price_cents=int(item.price * 100),
        condition_grade=item.condition_grade, category=item.category,
        campus=item.campus, status='ACTIVE', embedding_model='local-keyword',
        created_at=datetime(2026, 1, 1),
    )


@contextmanager
def inventory(pool):
    """One disposable database per batch, independent of live settings and catalog."""
    engine = create_engine('sqlite:///:memory:')
    try:
        models.Base.metadata.create_all(engine)
        with Session(engine) as db, concepts.scoped_catalog(concepts.Catalog.empty(), legacy=True):
            db.add(models.User(id=SELLER, nickname='Synthetic', campus='燕园校本部', contact=''))
            db.flush()
            db.add_all(_item(record) for record in pool)
            db.flush()
            ids = {record['id'] for record in pool}
            yield lambda row, sink: _retrieve(row, sink, db, ids)
    finally:
        engine.dispose()


def _retrieve(row, sink, db, ids):
    # remote selects the pre-review candidate policy. No reviewer, parser or
    # embedding client participates in either retrieval function.
    settings = SimpleNamespace(ai_mode='remote', embedding_mode='local', demo_mode=False, threshold=0.82)
    parsed = SimpleNamespace(**({'preferences': []} | row['parsed']), embedding_model='local-keyword')
    around = search.is_around_price(row['input']['query'])
    ranked, tiers, page, total = [], {}, 1, None
    while True:
        entries, count = search.search_items_by_intent(
            db, parsed, settings, around=around, sort='recommended', page=page, size=PAGE_SIZE,
        )
        if not 0 <= count <= len(ids) or (total is not None and count != total):
            raise ValueError('Inconsistent inventory count')
        total = count
        for item, score in entries:
            ranked.append(item.id)
            tiers[item.id] = search.search_tier(score)
        if len(ranked) == total:
            break
        if len(ranked) > total or len(entries) != PAGE_SIZE:
            raise ValueError('Incomplete or inconsistent search pagination')
        page += 1

    pairs = search.recall_candidates_for_intent(db, parsed, settings, limit=BUYER_LIMIT)
    buyer_ranked = [snapshot['id'] for snapshot, _ in pairs]
    if len(buyer_ranked) > BUYER_LIMIT:
        raise ValueError('Buyer result exceeds candidate budget')
    for ranking in (ranked, buyer_ranked):
        if not ids.issuperset(ranking) or len(set(ranking)) != len(ranking):
            raise ValueError('Duplicate or unknown inventory id')
    sink.append({'node': 'recall', 'model': VERSION, 'ranked': len(ranked),
                 'buyer_ranked': len(buyer_ranked)})
    return {'ranked': ranked, 'tiers': tiers, 'buyer_ranked': buyer_ranked}

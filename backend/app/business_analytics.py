"""Queries shared by the operating dashboard and Prometheus collector."""
from datetime import timedelta

from sqlalchemy import and_, distinct, func, or_, select
from sqlalchemy.orm import with_loader_criteria

from .models import (Conversation, Intent, Item, ItemDraft, LoginSession, Notification,
                     PageDwellLog, User, Wanted)


def business_select(include_demo):
    """Build read-only analytics queries for the configured population."""
    if include_demo:
        return select

    # Use the underlying table so the Item ORM filter cannot also hide these IDs.
    items = Item.__table__
    demo_items = select(items.c.id).where(items.c.seller_id.like('demo-%'))
    filters = [
        with_loader_criteria(model, owner.not_like('demo-%'))
        for model, owner in (
            (User, User.id), (LoginSession, LoginSession.user_id),
            (Item, Item.seller_id), (ItemDraft, ItemDraft.seller_id),
            (Intent, Intent.buyer_id), (Wanted, Wanted.buyer_id),
        )
    ]
    filters.extend([
        with_loader_criteria(Conversation, and_(Conversation.buyer_id.not_like('demo-%'),
                                                Conversation.seller_id.not_like('demo-%'))),
        with_loader_criteria(Notification, and_(Notification.buyer_id.not_like('demo-%'),
                                                Notification.item_id.not_in(demo_items))),
        with_loader_criteria(PageDwellLog, and_(
            or_(PageDwellLog.user_id.is_(None), PageDwellLog.user_id.not_like('demo-%')),
            or_(PageDwellLog.item_id.is_(None), PageDwellLog.item_id.not_in(demo_items)))),
    ])

    def scoped_select(*columns):
        return select(*columns).options(*filters)

    return scoped_select


def session_counts(db, select_rows, at):
    return db.execute(
        select_rows(func.count(distinct(LoginSession.user_id)), func.count(LoginSession.token_hash))
        .where(LoginSession.expires_at > at)
    ).one()


def inquiry_metrics(db, select_rows, at):
    rows = db.execute(
        select_rows(Item.created_at, func.min(Conversation.created_at))
        .outerjoin(Conversation, Conversation.item_id == Item.id)
        .where(Item.created_at >= at - timedelta(days=30))
        .group_by(Item.id, Item.created_at)
    ).all()
    hours = [(first - listed).total_seconds() / 3600 for listed, first in rows
             if first is not None and first >= listed]
    rate = round(100 * sum(elapsed <= 72 for elapsed in hours) / len(rows), 1) if rows else 0.0
    return rate, round(sum(hours) / len(hours), 1) if hours else 0.0


def zombie_inventory(db, select_rows, at):
    rows = db.execute(
        select_rows(Item.id, Item.title, Item.price_cents, Item.category, Item.created_at,
                    func.count(Conversation.id).label('inquiries'))
        .outerjoin(Conversation, Conversation.item_id == Item.id)
        .where(Item.status == 'ACTIVE', Item.created_at <= at - timedelta(days=14))
        .group_by(Item.id, Item.title, Item.price_cents, Item.category, Item.created_at)
        .order_by(Item.created_at, Item.id)
    ).all()
    zombies = [row for row in rows if row.inquiries == 0]
    rate = round(100 * len(zombies) / len(rows), 1) if rows else 0.0
    return zombies, rate

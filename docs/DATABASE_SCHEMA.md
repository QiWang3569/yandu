# 数据库字段字典

从应用当前注册的 40 张表生成，共 290 个字段。外键列同时列出引用目标，复合主键的每个成员都标为 PK。数据库默认值和 ORM 默认值分列，字段校验及 JSON 内部结构见[数据契约](DATA_CONTRACTS.md)。

在仓库根目录运行 `python scripts/export_data_schema.py` 更新，`python scripts/export_data_schema.py --check` 检查字典是否与模型一致。生成过程仅载入模型定义，无需数据库连接。旧实例还应核对迁移版本。

## action_logs

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `actor_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `action` | VARCHAR(80) | VARCHAR(80) | 否 | — | — | — |
| `target_id` | VARCHAR(36) | VARCHAR(36) | 否 | — | — | — |
| `detail` | TEXT | TEXT | 否 | — | `''` | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## ai_telemetry_events

唯一约束或唯一索引：`(actor_id, node, event, attempt_id)`。

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `actor_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `node` | VARCHAR(32) | VARCHAR(32) | 否 | — | — | — |
| `event` | VARCHAR(40) | VARCHAR(40) | 否 | — | — | — |
| `attempt_id` | VARCHAR(128) | VARCHAR(128) | 否 | — | — | — |
| `variant` | VARCHAR(32) | VARCHAR(32) | 否 | — | — | — |
| `data` | JSON | JSON | 否 | — | — | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## announcement_reads

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `user_id` | VARCHAR(36) | VARCHAR(36) | 否 | PK，→ `users.id` | — | — |
| `announcement_id` | VARCHAR(36) | VARCHAR(36) | 否 | PK，→ `announcements.id` | — | — |
| `read_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## announcements

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `title` | VARCHAR(200) | VARCHAR(200) | 否 | — | — | — |
| `body` | TEXT | TEXT | 否 | — | — | — |
| `kind` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'公告'` | — |
| `active` | BOOLEAN | BOOLEAN | 否 | — | `True` | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## buyer_intents

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `buyer_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `raw_query` | TEXT | TEXT | 否 | — | — | — |
| `category` | VARCHAR(30) | VARCHAR(30) | 是 | — | — | — |
| `max_price_cents` | INTEGER | INTEGER | 是 | — | — | — |
| `campus` | VARCHAR(30) | VARCHAR(30) | 否 | — | `'不限校区'` | — |
| `keywords` | JSON | JSON | 否 | — | `list()` | — |
| `excluded_keywords` | JSON | JSON | 否 | — | `list()` | — |
| `preferences` | JSON | JSON | 否 | — | `list()` | — |
| `condition_grade` | VARCHAR(20) | VARCHAR(20) | 是 | — | — | — |
| `status` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'ACTIVE'` | — |
| `condition_version` | VARCHAR(36) | VARCHAR(36) | 否 | — | `uid()` | `'initial'` |
| `completed_item_id` | VARCHAR(36) | VARCHAR(36) | 是 | → `items.id` | — | — |
| `embedding` | VECTOR(1536) | JSON | 是 | — | — | — |
| `embedding_model` | VARCHAR(100) | VARCHAR(100) | 否 | — | `'local-keyword'` | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## chat_attachments

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `path` | VARCHAR(200) | VARCHAR(200) | 否 | PK，→ `uploads.path` ON DELETE CASCADE | — | — |
| `message_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `chat_messages.id` ON DELETE CASCADE | — | — |
| `position` | INTEGER | INTEGER | 否 | — | `0` | — |

## chat_email_queue

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `conversation_id` | VARCHAR(36) | VARCHAR(36) | 否 | PK，→ `conversations.id` ON DELETE CASCADE | — | — |
| `recipient_id` | VARCHAR(36) | VARCHAR(36) | 否 | PK，→ `users.id` ON DELETE CASCADE | — | — |
| `next_attempt_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | — | — |
| `attempts` | INTEGER | INTEGER | 否 | — | `0` | — |
| `last_sent_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 是 | — | — | — |
| `lease_token` | VARCHAR(36) | VARCHAR(36) | 是 | — | — | — |
| `lease_until` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 是 | — | — | — |

## chat_email_receipts

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `message_id` | VARCHAR(36) | VARCHAR(36) | 否 | PK，→ `chat_messages.id` ON DELETE CASCADE | — | — |
| `recipient_id` | VARCHAR(36) | VARCHAR(36) | 否 | PK，→ `users.id` ON DELETE CASCADE | — | — |
| `sent_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | — | — |

## chat_messages

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `conversation_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `conversations.id` | — | — |
| `sender_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `body` | TEXT | TEXT | 否 | — | — | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |
| `read_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 是 | — | — | — |
| `hidden_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 是 | — | — | — |

## chat_reports

唯一约束或唯一索引：`(reporter_id, message_id)`。

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `reporter_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `message_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `chat_messages.id` | — | — |
| `reason` | TEXT | TEXT | 否 | — | — | — |
| `status` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'OPEN'` | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |
| `reviewed_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 是 | — | — | — |

## concept_aliases

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `alias` | VARCHAR(60) | VARCHAR(60) | 否 | PK | — | — |
| `concept_id` | VARCHAR(40) | VARCHAR(40) | 否 | → `concepts.id` | — | — |
| `source` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'model'` | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## concept_jobs

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `item_id` | VARCHAR(36) | VARCHAR(36) | 否 | PK，→ `items.id` ON DELETE CASCADE | — | — |
| `status` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'PENDING'` | — |
| `attempts` | INTEGER | INTEGER | 否 | — | `0` | — |
| `available_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |
| `error_code` | VARCHAR(40) | VARCHAR(40) | 否 | — | `''` | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## concept_proposals

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `item_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `items.id` ON DELETE CASCADE | — | — |
| `model` | VARCHAR(100) | VARCHAR(100) | 否 | — | — | — |
| `prompt_version` | VARCHAR(20) | VARCHAR(20) | 否 | — | — | — |
| `payload` | JSON | JSON | 否 | — | — | — |
| `status` | VARCHAR(20) | VARCHAR(20) | 否 | — | — | — |
| `reason` | VARCHAR(120) | VARCHAR(120) | 否 | — | `''` | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## concepts

唯一约束或唯一索引：`(name)`。

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(40) | VARCHAR(40) | 否 | PK | — | — |
| `name` | VARCHAR(40) | VARCHAR(40) | 否 | — | — | — |
| `definition` | TEXT | TEXT | 否 | — | `''` | — |
| `parent_id` | VARCHAR(40) | VARCHAR(40) | 是 | → `concepts.id` | — | — |
| `category` | VARCHAR(30) | VARCHAR(30) | 是 | — | — | — |
| `source` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'model'` | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## conversations

唯一约束或唯一索引：`(item_id, buyer_id)`。

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `item_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `items.id` | — | — |
| `buyer_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `seller_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |
| `last_message_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |
| `deal_status` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'NONE'` | — |
| `buyer_deleted_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 是 | — | — | — |
| `seller_deleted_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 是 | — | — | — |

## email_challenges

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `email` | VARCHAR(254) | VARCHAR(254) | 否 | PK | — | — |
| `challenge_id` | VARCHAR(36) | VARCHAR(36) | 否 | — | `uid()` | — |
| `code_hash` | VARCHAR(64) | VARCHAR(64) | 否 | — | — | — |
| `expires_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | — | — |
| `sent_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | — | — |
| `window_started_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | — | — |
| `sends_in_window` | INTEGER | INTEGER | 否 | — | `1` | — |
| `attempts` | INTEGER | INTEGER | 否 | — | `0` | — |

## favorites

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `user_id` | VARCHAR(36) | VARCHAR(36) | 否 | PK，→ `users.id` | — | — |
| `item_id` | VARCHAR(36) | VARCHAR(36) | 否 | PK，→ `items.id` | — | — |

## feedback_attachments

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `path` | VARCHAR(200) | VARCHAR(200) | 否 | PK，→ `uploads.path` | — | — |
| `feedback_id` | VARCHAR(36) | VARCHAR(36) | 是 | → `feedbacks.id` | — | — |
| `user_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## feedback_notices

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `user_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `feedback_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `feedbacks.id` | — | — |
| `body` | VARCHAR(200) | VARCHAR(200) | 否 | — | — | — |
| `is_read` | BOOLEAN | BOOLEAN | 否 | — | `False` | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## feedback_replies

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `feedback_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `feedbacks.id` | — | — |
| `author_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `is_staff` | BOOLEAN | BOOLEAN | 否 | — | `False` | — |
| `body` | TEXT | TEXT | 否 | — | — | — |
| `status` | VARCHAR(20) | VARCHAR(20) | 是 | — | — | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## feedbacks

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `user_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `category` | VARCHAR(20) | VARCHAR(20) | 否 | — | — | — |
| `body` | TEXT | TEXT | 否 | — | — | — |
| `page_path` | VARCHAR(500) | VARCHAR(500) | 否 | — | `''` | — |
| `status` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'OPEN'` | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |
| `updated_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## item_concepts

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `item_id` | VARCHAR(36) | VARCHAR(36) | 否 | PK，→ `items.id` ON DELETE CASCADE | — | — |
| `concept_id` | VARCHAR(40) | VARCHAR(40) | 否 | PK，→ `concepts.id` | — | — |
| `source` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'model'` | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## item_drafts

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `seller_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `raw` | TEXT | TEXT | 否 | — | — | — |
| `title` | VARCHAR(120) | VARCHAR(120) | 是 | — | — | — |
| `description` | TEXT | TEXT | 是 | — | — | — |
| `category` | VARCHAR(30) | VARCHAR(30) | 是 | — | — | — |
| `price_cents` | INTEGER | INTEGER | 是 | — | — | — |
| `campus` | VARCHAR(30) | VARCHAR(30) | 否 | — | `'燕园校本部'` | — |
| `condition_grade` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'95新'` | — |
| `tags` | JSON | JSON | 否 | — | `list()` | — |
| `images` | JSON | JSON | 否 | — | `list()` | — |
| `clarification` | TEXT | TEXT | 是 | — | — | — |
| `text_telemetry` | JSON | JSON | 是 | — | — | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |
| `updated_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## items

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `seller_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `title` | VARCHAR(120) | VARCHAR(120) | 否 | — | — | — |
| `description` | TEXT | TEXT | 否 | — | `''` | — |
| `category` | VARCHAR(30) | VARCHAR(30) | 否 | — | — | — |
| `tags` | JSON | JSON | 否 | — | `list()` | — |
| `price_cents` | INTEGER | INTEGER | 否 | — | — | — |
| `campus` | VARCHAR(30) | VARCHAR(30) | 否 | — | — | — |
| `condition_grade` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'95新'` | — |
| `images` | JSON | JSON | 否 | — | `list()` | — |
| `art` | VARCHAR(30) | VARCHAR(30) | 否 | — | `'box'` | — |
| `status` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'ACTIVE'` | — |
| `embedding` | VECTOR(1536) | JSON | 是 | — | — | — |
| `embedding_model` | VARCHAR(100) | VARCHAR(100) | 否 | — | `'local-keyword'` | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## login_sessions

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `token_hash` | VARCHAR(64) | VARCHAR(64) | 否 | PK | — | — |
| `user_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `expires_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | — | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |
| `refreshed_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## match_jobs

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `kind` | VARCHAR(20) | VARCHAR(20) | 否 | — | — | — |
| `target_id` | VARCHAR(36) | VARCHAR(36) | 否 | — | — | — |
| `item_id` | VARCHAR(36) | VARCHAR(36) | 是 | — | — | — |
| `status` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'PENDING'` | — |
| `attempts` | INTEGER | INTEGER | 否 | — | `0` | — |
| `available_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |
| `error_code` | VARCHAR(40) | VARCHAR(40) | 否 | — | `''` | — |

## match_notifications

唯一约束或唯一索引：`(intent_id, item_id)`。

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `buyer_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `intent_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `buyer_intents.id` | — | — |
| `item_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `items.id` | — | — |
| `score` | FLOAT | FLOAT | 否 | — | — | — |
| `reason` | TEXT | TEXT | 否 | — | — | — |
| `verdict` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'MATCH'` | — |
| `questions` | JSON | JSON | 否 | — | `list()` | — |
| `evidence` | JSON | JSON | 否 | — | `list()` | — |
| `review_mode` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'local'` | — |
| `is_read` | BOOLEAN | BOOLEAN | 否 | — | `False` | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## page_dwell_logs

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `vid` | VARCHAR(64) | VARCHAR(64) | 否 | — | — | — |
| `user_id` | VARCHAR(36) | VARCHAR(36) | 是 | → `users.id` ON DELETE SET NULL | — | — |
| `page` | VARCHAR(64) | VARCHAR(64) | 否 | — | — | — |
| `item_id` | VARCHAR(36) | VARCHAR(36) | 是 | → `items.id` ON DELETE CASCADE | — | — |
| `duration_seconds` | INTEGER | INTEGER | 否 | — | — | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | `now()` |

## password_attempts

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `key` | VARCHAR(80) | VARCHAR(80) | 否 | PK | — | — |
| `attempts` | INTEGER | INTEGER | 否 | — | `0` | — |
| `window_started_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | — | — |

## recall_embedding_cache

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `key` | VARCHAR(64) | VARCHAR(64) | 否 | PK | — | — |
| `vector` | JSON | JSON | 否 | — | — | — |

## recall_rounds

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `intent_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `buyer_intents.id` | — | — |
| `condition_version` | VARCHAR(36) | VARCHAR(36) | 否 | — | — | — |
| `job_id` | VARCHAR(36) | VARCHAR(36) | 是 | — | — | — |
| `captured_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |
| `completed_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 是 | — | — | — |
| `scoped_item_id` | VARCHAR(36) | VARCHAR(36) | 是 | — | — | — |
| `spec` | JSON | JSON | 否 | — | — | — |
| `inventory` | JSON | JSON | 否 | — | — | — |
| `candidate_limit` | INTEGER | INTEGER | 否 | — | — | — |
| `threshold` | FLOAT | FLOAT | 否 | — | — | — |
| `served_ids` | JSON | JSON | 否 | — | — | — |
| `keyword_ids` | JSON | JSON | 否 | — | — | — |
| `vector_ids` | JSON | JSON | 是 | — | — | — |
| `review_verdicts` | JSON | JSON | 否 | — | `dict()` | — |
| `review_status` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'pending'` | — |
| `review_variant` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'local'` | — |
| `shadow_model` | VARCHAR(100) | VARCHAR(100) | 否 | — | — | — |
| `shadow_status` | VARCHAR(24) | VARCHAR(24) | 否 | — | — | — |
| `shadow_attempts` | INTEGER | INTEGER | 否 | — | `0` | — |
| `shadow_next_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## recall_selections

唯一约束或唯一索引：`(intent_id, condition_version, item_id)`。

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `intent_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `buyer_intents.id` | — | — |
| `condition_version` | VARCHAR(36) | VARCHAR(36) | 否 | — | — | — |
| `item_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `items.id` | — | — |
| `round_id` | VARCHAR(36) | VARCHAR(36) | 是 | → `recall_rounds.id` | — | — |
| `status` | VARCHAR(24) | VARCHAR(24) | 否 | — | — | — |
| `source` | VARCHAR(20) | VARCHAR(20) | 否 | — | — | — |
| `selected_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## reports

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `reporter_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `item_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `items.id` | — | — |
| `reason` | TEXT | TEXT | 否 | — | — | — |
| `risk` | VARCHAR(20) | VARCHAR(20) | 否 | — | — | — |
| `evidence` | JSON | JSON | 否 | — | — | — |
| `status` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'OPEN'` | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## sale_feedback

唯一约束或唯一索引：`(reporter_id, item_id)`。

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `reporter_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `item_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `items.id` | — | — |
| `status` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'OPEN'` | — |
| `read_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 是 | — | — | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## trade_reviews

唯一约束或唯一索引：`(conversation_id, reviewer_id)`。

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `conversation_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `conversations.id` | — | — |
| `item_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `items.id` | — | — |
| `reviewer_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `reviewee_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `rating` | INTEGER | INTEGER | 否 | — | — | — |
| `body` | TEXT | TEXT | 否 | — | `''` | — |
| `tags` | JSON | JSON | 否 | — | `list()` | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## uploads

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `path` | VARCHAR(200) | VARCHAR(200) | 否 | PK | — | — |
| `user_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `uploaded_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 是 | — | — | — |

## user_blocks

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `blocker_id` | VARCHAR(36) | VARCHAR(36) | 否 | PK，→ `users.id` | — | — |
| `blocked_id` | VARCHAR(36) | VARCHAR(36) | 否 | PK，→ `users.id` | — | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |

## users

唯一约束或唯一索引：`(email)`。

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `nickname` | VARCHAR(50) | VARCHAR(50) | 否 | — | — | — |
| `campus` | VARCHAR(30) | VARCHAR(30) | 否 | — | — | — |
| `role` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'student'` | — |
| `contact` | VARCHAR(100) | VARCHAR(100) | 否 | — | `''` | — |
| `email` | VARCHAR(254) | VARCHAR(254) | 是 | — | — | — |
| `email_notifications` | BOOLEAN | BOOLEAN | 否 | — | `True` | `true` |
| `password_hash` | VARCHAR(255) | VARCHAR(255) | 是 | — | — | — |
| `bio` | VARCHAR(160) | VARCHAR(160) | 否 | — | `''` | — |
| `avatar_color` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'sage'` | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | `now()` |

## visitor_events

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `vid` | VARCHAR(32) | VARCHAR(32) | 否 | — | — | — |
| `event_type` | VARCHAR(30) | VARCHAR(30) | 否 | — | — | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | `now()` |

## wanted_posts

唯一约束或唯一索引：`(intent_id)`。

| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |
|---|---|---|---|---|---|---|
| `id` | VARCHAR(36) | VARCHAR(36) | 否 | PK | `uid()` | — |
| `buyer_id` | VARCHAR(36) | VARCHAR(36) | 否 | → `users.id` | — | — |
| `title` | VARCHAR(120) | VARCHAR(120) | 否 | — | — | — |
| `description` | TEXT | TEXT | 否 | — | — | — |
| `category` | VARCHAR(30) | VARCHAR(30) | 是 | — | — | — |
| `budget_cents` | INTEGER | INTEGER | 是 | — | — | — |
| `campus` | VARCHAR(30) | VARCHAR(30) | 否 | — | — | — |
| `status` | VARCHAR(20) | VARCHAR(20) | 否 | — | `'ACTIVE'` | — |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | DATETIME | 否 | — | `now()` | — |
| `intent_id` | VARCHAR(36) | VARCHAR(36) | 是 | → `buyer_intents.id` | — | — |

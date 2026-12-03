"""Generate or check the Markdown dictionary from the registered application tables."""
import argparse
import sys
from pathlib import Path

from sqlalchemy import UniqueConstraint
from sqlalchemy.dialects import postgresql, sqlite

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

# Import the database entry point so mail and recall tables are registered too.
from app.database import Base


def default_text(default):
    if default is None:
        return '—'
    value = default.arg
    if callable(value):
        return f'`{value.__name__}()`'
    if isinstance(value, str):
        return f'`{value!r}`'
    return f'`{value}`'


def render():
    tables = sorted(Base.metadata.tables.values(), key=lambda table: table.name)
    fields = sum(len(table.columns) for table in tables)
    dialects = (postgresql.dialect(), sqlite.dialect())
    lines = [
        '# 数据库字段字典', '',
        f'从应用当前注册的 {len(tables)} 张表生成，共 {fields} 个字段。'
        '外键列同时列出引用目标，复合主键的每个成员都标为 PK。'
        '数据库默认值和 ORM 默认值分列，字段校验及 JSON 内部结构见[数据契约](DATA_CONTRACTS.md)。', '',
        '在仓库根目录运行 `python scripts/export_data_schema.py` 更新，'
        '`python scripts/export_data_schema.py --check` 检查字典是否与模型一致。'
        '生成过程仅载入模型定义，无需数据库连接。旧实例还应核对迁移版本。', '',
    ]
    for table in tables:
        lines += [f'## {table.name}', '']
        unique = {tuple(c.name for c in obj.columns) for obj in table.constraints if isinstance(obj, UniqueConstraint)}
        unique.update(tuple(c.name for c in index.columns) for index in table.indexes if index.unique)
        if unique:
            groups = ['(' + ', '.join(group) + ')' for group in sorted(unique)]
            lines += ['唯一约束或唯一索引：' + '、'.join(f'`{group}`' for group in groups) + '。', '']
        lines += ['| 字段 | PostgreSQL | SQLite | 可为空 | 键及引用 | ORM 默认 | 数据库默认 |',
                  '|---|---|---|---|---|---|---|']
        for column in table.columns:
            pg_type, sqlite_type = (column.type.compile(dialect=d) for d in dialects)
            keys = ['PK'] if column.primary_key else []
            for fk in sorted(column.foreign_keys, key=lambda fk: fk.target_fullname):
                rule = f' ON DELETE {fk.ondelete}' if fk.ondelete else ''
                keys.append(f'→ `{fk.target_fullname}`{rule}')
            cells = [f'`{column.name}`', pg_type, sqlite_type, '是' if column.nullable else '否',
                     '，'.join(keys) or '—', default_text(column.default), default_text(column.server_default)]
            lines.append('| ' + ' | '.join(cells) + ' |')
        lines.append('')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='exit 1 for a missing or outdated dictionary')
    args = parser.parse_args()
    target = ROOT / 'docs/DATABASE_SCHEMA.md'
    content = render()
    if args.check:
        if target.is_file() and target.read_text(encoding='utf-8') == content:
            return 0
        print('数据库字段字典需要更新，请运行 python scripts/export_data_schema.py', file=sys.stderr)
        return 1
    target.write_text(content, encoding='utf-8')
    return 0


if __name__ == '__main__':
    sys.exit(main())

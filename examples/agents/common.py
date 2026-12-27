"""Bounded dataset reads and durable JSON files shared by the agent recipes."""
import json
import os
from pathlib import Path
import tempfile


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', dir=path.parent, encoding='utf-8', delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def bounded_items(dataset, *, page_size=25, max_pages=4):
    """Fail before returning a partial dataset, so callers cannot advance state."""
    if not 1 <= page_size <= 1000 or not 1 <= max_pages <= 100:
        raise ValueError('page_size must be 1..1000; max_pages must be 1..100')
    rows = []
    # Dataset.get().itemCount can lag after SUCCEEDED; read actual items instead.
    total = None
    for _ in range(max_pages):
        offset = len(rows)
        page = dataset.list_items(offset=offset, limit=page_size, skip_hidden=True, skip_empty=False)
        if total is None:
            total = page.total
        if page.offset != offset or page.total != total or offset + len(page.items) > total:
            raise ValueError('Changed dataset or unexpected page position. Retry the same run.')
        if total > page_size * max_pages:
            raise ValueError('Dataset exceeds page budget; raise the budget and resume the saved run')
        rows.extend(page.items)
        if total == len(rows):
            return rows
        if not page.items:
            raise ValueError('Dataset ended before the reported total')
    raise ValueError('Cannot prove dataset complete within page budget; increase max_pages and resume')

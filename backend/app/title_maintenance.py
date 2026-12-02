"""Apply durable title requests without taking over worker dispatch or recovery."""

import asyncio
import logging

from shared.db import session

logger = logging.getLogger(__name__)


def reconcile_once():
    from backend.app.job_title import reconcile_pending_titles
    from backend.app.services import manifest

    with session() as db:
        changed = reconcile_pending_titles(db)
        if changed:
            db.commit()
            for job in changed:
                manifest(db, job)


async def maintain_titles():
    """Independent of startup maintenance; multiple APIs serialize via queue locks."""
    while True:
        await asyncio.sleep(2)
        work = asyncio.create_task(asyncio.to_thread(reconcile_once))
        try:
            # A cancelled API must let its short database transaction finish
            # before releasing its environment and shutting down the app.
            await asyncio.shield(work)
        except asyncio.CancelledError:
            try:
                await work
            except Exception:
                logger.exception("Title update failed during API shutdown")
            raise
        except Exception:
            logger.exception("Title update could not be reconciled; checking again later")

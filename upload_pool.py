"""Configurable upload concurrency for PyroFork.

PyroFork hardcodes ``pool_size = 3`` sessions and ``workers_count = 4`` per
session for files larger than 10 MiB, i.e. 12 in-flight 512 KiB
``upload.saveBigFilePart`` calls.  The values live inside
``save_file()`` in site-packages, so the only clean way to change them is to
replace the method once at import time.

Environment variables (all optional):

``UPLOAD_POOL_SIZE``
    Media sessions opened per upload.  Default ``8``.
``UPLOAD_WORKERS_PER_SESSION``
    Concurrent parts per session.  Default ``4`` (PyroFork's value).
``UPLOAD_QUEUE_SIZE``
    Prefetch depth of the producer queue.  Default ``pool * workers`` so the
    workers can actually stay busy at higher concurrency.

Everything else mirrors PyroFork 2.2.11 exactly, except that a ``FloodWait``
on one part is retried instead of being logged and dropped (which would leave
a hole in the uploaded file).
"""

import asyncio
import functools
import inspect
import io
import logging
import math
import os
from hashlib import md5
from pathlib import PurePath
from typing import BinaryIO, Callable, Union

import pyrogram
from pyrogram import StopTransmission, raw
from pyrogram.errors import FloodWait
from pyrogram.methods.advanced.save_file import SaveFile
from pyrogram.session import Session

log = logging.getLogger(__name__)

POOL_SIZE = max(1, int(os.environ.get("UPLOAD_POOL_SIZE", "8")))
WORKERS_PER_SESSION = max(1, int(os.environ.get("UPLOAD_WORKERS_PER_SESSION", "4")))
QUEUE_SIZE = max(
    1,
    int(os.environ.get("UPLOAD_QUEUE_SIZE", str(POOL_SIZE * WORKERS_PER_SESSION))),
)


async def save_file(
    self: "pyrogram.Client",
    path: Union[str, BinaryIO],
    file_id: int = None,
    file_part: int = 0,
    progress: Callable = None,
    progress_args: tuple = (),
):
    """Upload a file onto Telegram servers, without sending a message.

    Drop-in replacement for :meth:`pyrogram.methods.advanced.save_file.SaveFile.save_file`
    with a configurable session pool.
    """
    if path is None:
        return None

    async def worker(session):
        while True:
            data = await queue.get()

            if data is None:
                return

            while True:
                try:
                    await session.invoke(data)
                    break
                except FloodWait as e:
                    log.warning(
                        "Upload flood wait: retrying part in %ss", e.value
                    )
                    await asyncio.sleep(e.value + 1)
                except Exception as e:
                    log.error(e)
                    break

    part_size = 512 * 1024

    if isinstance(path, (str, PurePath)):
        fp = open(path, "rb")
    elif isinstance(path, io.IOBase):
        fp = path
    else:
        raise ValueError(
            "Invalid file. Expected a file path as string or a binary (not text) file pointer"
        )

    file_name = getattr(fp, "name", "file.jpg")

    fp.seek(0, os.SEEK_END)
    file_size = fp.tell()
    fp.seek(0)

    if file_size == 0:
        raise ValueError("File size equals to 0 B")

    file_size_limit_mib = 4000 if self.me.is_premium else 2000

    if file_size > file_size_limit_mib * 1024 * 1024:
        raise ValueError(f"Can't upload files bigger than {file_size_limit_mib} MiB")

    file_total_parts = int(math.ceil(file_size / part_size))
    is_big = file_size > 10 * 1024 * 1024
    pool_size = POOL_SIZE if is_big else 1
    workers_count = WORKERS_PER_SESSION if is_big else 1
    queue_size = QUEUE_SIZE if is_big else 1
    is_missing_part = file_id is not None
    file_id = file_id or self.rnd_id()
    md5_sum = md5() if not is_big and not is_missing_part else None
    pool = [
        Session(
            self,
            await self.storage.dc_id(),
            await self.storage.auth_key(),
            await self.storage.test_mode(),
            is_media=True,
        )
        for _ in range(pool_size)
    ]
    workers = [
        self.loop.create_task(worker(session))
        for session in pool
        for _ in range(workers_count)
    ]
    queue = asyncio.Queue(queue_size)

    try:
        for session in pool:
            await session.start()

        fp.seek(part_size * file_part)

        while True:
            chunk = fp.read(part_size)

            if not chunk:
                if not is_big and not is_missing_part:
                    md5_sum = "".join([hex(i)[2:].zfill(2) for i in md5_sum.digest()])
                break

            if is_big:
                rpc = raw.functions.upload.SaveBigFilePart(
                    file_id=file_id,
                    file_part=file_part,
                    file_total_parts=file_total_parts,
                    bytes=chunk,
                )
            else:
                rpc = raw.functions.upload.SaveFilePart(
                    file_id=file_id,
                    file_part=file_part,
                    bytes=chunk,
                )

            await queue.put(rpc)

            if is_missing_part:
                return

            if not is_big and not is_missing_part:
                md5_sum.update(chunk)

            file_part += 1

            if progress:
                func = functools.partial(
                    progress,
                    min(file_part * part_size, file_size),
                    file_size,
                    *progress_args,
                )

                if inspect.iscoroutinefunction(progress):
                    await func()
                else:
                    await self.loop.run_in_executor(self.executor, func)
    except StopTransmission:
        raise
    except Exception as e:
        log.error(e, exc_info=True)
    else:
        if is_big:
            return raw.types.InputFileBig(
                id=file_id,
                parts=file_total_parts,
                name=file_name,
            )
        else:
            return raw.types.InputFile(
                id=file_id,
                parts=file_total_parts,
                name=file_name,
                md5_checksum=md5_sum,
            )
    finally:
        for _ in workers:
            await queue.put(None)

        await asyncio.gather(*workers)

        for session in pool:
            await session.stop()

        if isinstance(path, (str, PurePath)):
            fp.close()


def install_upload_pool():
    """Replace PyroFork's save_file with the configurable version."""
    SaveFile.save_file = save_file
    log.info(
        "Upload pool patched: %d sessions x %d workers (queue %d)",
        POOL_SIZE,
        WORKERS_PER_SESSION,
        QUEUE_SIZE,
    )

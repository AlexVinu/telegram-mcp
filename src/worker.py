"""User-session worker for Linux and Windows."""
import asyncio
import sys
import time

import access
import dot_live
import host
import local_sync


def windows_job():
    """Ensure Task Scheduler stop also terminates the child tunnel processes."""
    import win32api
    import win32job
    job = win32job.CreateJobObject(None, None)
    kind = win32job.JobObjectExtendedLimitInformation
    limits = win32job.QueryInformationJobObject(job, kind)
    limits['BasicLimitInformation']['LimitFlags'] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job, kind, limits)
    win32job.AssignProcessToJobObject(job, win32api.GetCurrentProcess())
    return job


async def periodic():
    while True:
        await local_sync.sync()
        deadline = time.time() + 300
        while (remaining := deadline - time.time()) > 0:
            await asyncio.sleep(min(5, remaining))


def main():
    with (access.HOME / 'worker.lock').open('a') as lock:
        host.exclusive(lock)
        live = '--live' in sys.argv
        if live and sys.platform == 'win32':
            job = windows_job()  # Keep the handle alive for the lifetime of the worker.
        asyncio.run(dot_live.main() if live else periodic())


if __name__ == '__main__':
    main()

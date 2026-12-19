"""One Telegram session shared cooperatively with settings and stdio reads."""
import asyncio
import signal
import sys
import time
from telethon import events, errors
import access
import local_sync
import dot_events
import dot_tunnel


def incoming(uid, msg):
    if (msg.out and msg.chat_id != uid) or msg.action or msg.ttl_period or msg.chat_id is None:
        return
    chat=str(msg.chat_id)
    if chat not in dot_events.allowed()[1]:
        return
    dot_events.enqueue(uid,chat,[dict(id=msg.id,date=msg.date.isoformat(),outgoing=msg.out,
                                  sender_id=msg.sender_id,text=msg.message or '')])


async def telegram(wake):
    while True:
        try:
            async with access.connect(live=True) as (client,uid):
                if uid!=access.snapshot()[0]:
                    raise PermissionError
                async def receive(event):
                    incoming(uid,event.message)
                    wake.set()
                client.add_event_handler(receive,events.NewMessage())
                next_sync=0
                last=time.time()
                while client.is_connected() and not (access.HOME/'yield-session').exists():
                    t=time.time()
                    if t>=next_sync or t-last>15:
                        await local_sync.sync(session=(client,uid))
                        wake.set()
                        next_sync=time.time()+300
                    last=time.time()
                    await asyncio.sleep(.5)
            await asyncio.sleep(2)
        except BlockingIOError:
            await asyncio.sleep(2)
        except errors.FloodWaitError as exc:
            await asyncio.sleep(exc.seconds+1)
        except Exception as exc:
            access.save('listener.json',dict(error=type(exc).__name__,stamp=time.time()))
            await asyncio.sleep(30)


async def deliver(wake):
    while True:
        wake.clear()
        await asyncio.to_thread(dot_events.drain)
        try:
            await asyncio.wait_for(wake.wait(),timeout=5)
        except TimeoutError:
            pass


async def main(session_key=None):
    wake=asyncio.Event()
    task=asyncio.current_task()
    if sys.platform != "win32":
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM,task.cancel)
    async with asyncio.TaskGroup() as group:
        group.create_task(dot_tunnel.run(session_key))
        policy=access.load('access.json')
        if policy.get('auto') and policy.get('chats'):
            group.create_task(telegram(wake))
            group.create_task(deliver(wake))


if __name__=='__main__':
    try:
        asyncio.run(main())
    except asyncio.CancelledError:
        pass

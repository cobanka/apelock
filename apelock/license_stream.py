# -*- coding: utf-8 -*-
"""授权中心 SSE 事件总线（P1c）。

只做进程内广播：签发/续期/吊销/心跳事件按 tenant_id 分发给
``/api/stream`` 订阅者。刻意不引入 Redis/MQ——私有化单进程中心的
边界保持不变，跨进程扩展是部署层的事。
"""
import collections
import json
import queue
import threading
import time


class EventHub:
    """线程安全的租户级 SSE 广播器。"""

    def __init__(self, max_queue: int = 128):
        self.max_queue = int(max_queue)
        self._subs = collections.defaultdict(list)
        self._lock = threading.Lock()
        self._seq = 0

    def subscribe(self, tenant: str = "") -> queue.Queue:
        q = queue.Queue(maxsize=self.max_queue)
        with self._lock:
            self._subs[tenant or "*"].append(q)
        return q

    def unsubscribe(self, q: queue.Queue, tenant: str = "") -> None:
        with self._lock:
            key = tenant or "*"
            if q in self._subs.get(key, []):
                self._subs[key].remove(q)

    def publish(self, event: str, data=None, tenant: str = "") -> int:
        with self._lock:
            self._seq += 1
            seq = self._seq
            targets = list(self._subs.get(tenant or "*", []))
            targets += list(self._subs.get("*", [])) \
                if tenant else []
        payload = json.dumps({"event": event, "tenant": tenant,
                              "data": data or {}, "seq": seq},
                             ensure_ascii=False, sort_keys=True)
        frame = ("id: %d\nevent: %s\ndata: %s\n\n"
                 % (seq, event, payload))
        sent = 0
        for q in targets:
            try:
                q.put_nowait(frame)
                sent += 1
            except queue.Full:
                try:
                    q.get_nowait()          # 丢最旧，保留最新状态
                    q.put_nowait(frame)
                    sent += 1
                except queue.Empty:
                    pass
        return sent

    def stream(self, tenant: str = "", heartbeat: int = 15):
        """生成器：SSE 帧；超时发注释行保活。"""
        q = self.subscribe(tenant)
        try:
            yield ": connected\n\n"
            while True:
                try:
                    yield q.get(timeout=max(1, int(heartbeat)))
                except queue.Empty:
                    yield ": keepalive %d\n\n" % int(time.time())
        finally:
            self.unsubscribe(q, tenant)

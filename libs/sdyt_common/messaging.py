"""RabbitMQ yardımcıları: saga komutları ve olayları tek bir topic exchange üzerinden akar.

Korelasyon ID'si her mesajın `correlation_id` özelliğinde taşınır; tüketici bunu log bağlamına
geri koyar. Böylece tek bir satın almanın izi tüm servis loglarında aynı ID ile bulunur.
"""
import json
import logging
import os
import threading
import time
import uuid
from typing import Callable

import pika
from pika.exceptions import AMQPError

from .correlation import correlation_id

EXCHANGE = "sdyt.saga"
DEAD_LETTER_EXCHANGE = "sdyt.dlx"
DEAD_LETTER_QUEUE = "dead-letters"

# Kuyruk -> dinlediği routing key'ler. Topoloji hem yayıncı hem tüketici tarafından
# tanımlanır; böylece tüketici henüz ayağa kalkmamışsa bile mesaj kuyrukta bekler.
QUEUES: dict[str, list[str]] = {
    "event.commands": ["reserve.seat", "release.seat"],
    "payment.commands": ["process.payment", "refund.payment"],
    "ticket.saga": ["seat.*", "payment.*", "event.cancelled"],
    "notification.events": ["ticket.confirmed", "ticket.cancelled", "ticket.refunded"],
}

log = logging.getLogger("mq")


def _params(heartbeat: int | None = None) -> pika.URLParameters:
    params = pika.URLParameters(os.environ["RABBITMQ_URL"])
    if heartbeat is not None:
        params.heartbeat = heartbeat
    return params


def declare_topology(channel) -> None:
    channel.exchange_declare(EXCHANGE, exchange_type="topic", durable=True)
    channel.exchange_declare(DEAD_LETTER_EXCHANGE, exchange_type="fanout", durable=True)
    channel.queue_declare(DEAD_LETTER_QUEUE, durable=True)
    channel.queue_bind(DEAD_LETTER_QUEUE, DEAD_LETTER_EXCHANGE)
    for queue, keys in QUEUES.items():
        channel.queue_declare(queue, durable=True,
                              arguments={"x-dead-letter-exchange": DEAD_LETTER_EXCHANGE})
        for key in keys:
            channel.queue_bind(queue, EXCHANGE, routing_key=key)


def _ids(payload: dict) -> dict:
    return {k: payload[k] for k in ("ticketId", "eventId", "paymentId") if payload.get(k) is not None}


class Publisher:
    """İş parçacığı güvenli yayıncı. Bağlantı koparsa yeniden bağlanıp tekrar dener."""

    def __init__(self):
        self._lock = threading.Lock()
        self._conn = None
        self._channel = None

    def _get_channel(self):
        if self._conn is None or self._conn.is_closed or self._channel is None or self._channel.is_closed:
            self._conn = pika.BlockingConnection(_params(heartbeat=0))
            self._channel = self._conn.channel()
            declare_topology(self._channel)
            self._channel.confirm_delivery()
        return self._channel

    def publish(self, routing_key: str, payload: dict) -> None:
        props = pika.BasicProperties(
            content_type="application/json",
            delivery_mode=2,  # kalıcı mesaj
            correlation_id=correlation_id.get(),
            message_id=str(uuid.uuid4()),
            type=routing_key,
        )
        body = json.dumps(payload).encode()
        with self._lock:
            for attempt in (1, 2, 3):
                try:
                    self._get_channel().basic_publish(EXCHANGE, routing_key, body, props)
                    break
                except (AMQPError, OSError):
                    self._conn = None
                    if attempt == 3:
                        raise
                    time.sleep(0.5)
        log.info("message published", extra={"fields": {"routingKey": routing_key, **_ids(payload)}})


_publisher = Publisher()
publish = _publisher.publish


class Consumer(threading.Thread):
    """Bir kuyruğu arka planda dinler; routing key'e göre ilgili handler'ı çağırır."""

    def __init__(self, queue: str, handlers: dict[str, Callable[[dict], None]]):
        super().__init__(daemon=True, name=f"mq-{queue}")
        self.queue = queue
        self.handlers = handlers

    def run(self) -> None:
        while True:
            try:
                conn = pika.BlockingConnection(_params(heartbeat=600))
                channel = conn.channel()
                declare_topology(channel)
                channel.basic_qos(prefetch_count=1)
                channel.basic_consume(self.queue, self._on_message)
                log.info("consumer started", extra={"fields": {"queue": self.queue}})
                channel.start_consuming()
            except Exception as exc:
                log.warning("consumer connection lost, retrying",
                            extra={"fields": {"queue": self.queue, "error": str(exc)}})
                time.sleep(3)

    def _on_message(self, channel, method, props, body) -> None:
        token = correlation_id.set(props.correlation_id or str(uuid.uuid4()))
        key = method.routing_key
        try:
            payload = json.loads(body)
            log.info("message received", extra={"fields": {"routingKey": key, **_ids(payload)}})
            handler = self.handlers.get(key)
            if handler is not None:
                handler(payload)
            channel.basic_ack(method.delivery_tag)
        except Exception:
            # İşlenemeyen mesaj dead-letter kuyruğuna düşer; sonsuz döngüye girmez.
            log.exception("message handling failed", extra={"fields": {"routingKey": key}})
            channel.basic_nack(method.delivery_tag, requeue=False)
        finally:
            correlation_id.reset(token)

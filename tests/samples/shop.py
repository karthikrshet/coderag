"""Orders for the shop."""
from __future__ import annotations

import json
from .money import Money, add as add_money


class Base:
    def save(self) -> None:
        json.dumps({})


class Order(Base):
    """One order of a customer."""

    @property
    def total(self) -> Money:
        return add_money(self.items)

    def checkout(self, gateway: Gateway) -> bool:
        self.save()
        helper()
        return gateway.charge(self.total)


class Gateway:
    def charge(self, amount):
        return retry(lambda: send(amount))


async def helper(): ...


def retry(work):
    return work()


def send(amount):
    order = Order()
    order.checkout(None)

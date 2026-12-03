"""Routes for a device's push opt-in, under `/push`."""

from fastapi import APIRouter
from pydantic import BaseModel

from ea.push import public_key
from ea.store import PushSubscription, Store


class PushKey(BaseModel):
    """The daemon's VAPID public key, for `pushManager.subscribe`."""

    public_key: str


class Keys(BaseModel):
    """The two secrets of a browser's subscription."""

    p256dh: str
    auth: str


class NewSubscription(BaseModel):
    """A browser's `PushSubscription`, as its `toJSON` gives it."""

    endpoint: str
    keys: Keys


class Endpoint(BaseModel):
    """Names one device's subscription."""

    endpoint: str


class Subscribed(BaseModel):
    """Whether the device is subscribed."""

    subscribed: bool


def push_router(store: Store) -> APIRouter:
    """Routes for a device to opt in to push or out of it."""
    router = APIRouter(prefix="/push")

    @router.get("/key", response_model=PushKey)
    def key() -> PushKey:
        return PushKey(public_key=public_key(store))

    @router.post("/subscriptions", response_model=Subscribed, status_code=201)
    def subscribe(body: NewSubscription) -> Subscribed:
        store.add_push_subscription(
            PushSubscription(body.endpoint, body.keys.p256dh, body.keys.auth)
        )
        return Subscribed(subscribed=True)

    @router.post("/subscriptions/remove", response_model=Subscribed)
    def unsubscribe(body: Endpoint) -> Subscribed:
        store.remove_push_subscription(body.endpoint)
        return Subscribed(subscribed=False)

    return router

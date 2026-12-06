"""The daemon's feature routes: anyone lists, only the principal flips.

A call carrying a live agent token is refused with 409 (`ea` exit 3: a decision for the
principal), so an agent cannot widen its own reach.
"""

from typing import Annotated

from fastapi import APIRouter, Header
from pydantic import BaseModel

from ea.api_common import refuse
from ea.features import Features, FeatureState
from ea.tokens import TokenRegistry


class FeatureOut(BaseModel):
    """A feature's standing; `missing` is the next step while pending."""

    name: str
    state: str
    missing: str | None = None


class FlipOut(BaseModel):
    """One logged flip."""

    feature: str
    state: str
    missing: str | None
    by: str
    at: str


def _out(f: FeatureState) -> FeatureOut:
    return FeatureOut(name=f.name, state=f.state, missing=f.missing)


def features_router(features: Features, tokens: TokenRegistry) -> APIRouter:
    """Routes for `ea feature`."""
    router = APIRouter(prefix="/features")

    def principal_only(name: str, verb: str, authorization: str | None) -> None:
        token = (authorization or "").removeprefix("Bearer ").strip()
        if token and tokens.lookup(token) is not None:
            raise refuse(
                409,
                f"only the principal turns features on or off: "
                f"ask them to run `ea feature {verb} {name}`",
            )
        features.require_known(name)

    @router.get("", response_model=list[FeatureOut])
    def list_features() -> list[FeatureOut]:
        return [_out(f) for f in features.all()]

    @router.get("/log", response_model=list[FlipOut])
    def log() -> list[FlipOut]:
        return [FlipOut(**f) for f in features.flips()]  # type: ignore[arg-type]

    @router.post("/{name}/on", response_model=FeatureOut)
    def turn_on(
        name: str, authorization: Annotated[str | None, Header()] = None
    ) -> FeatureOut:
        principal_only(name, "on", authorization)
        return _out(features.turn_on(name))

    @router.post("/{name}/off", response_model=FeatureOut)
    def turn_off(
        name: str, authorization: Annotated[str | None, Header()] = None
    ) -> FeatureOut:
        principal_only(name, "off", authorization)
        return _out(features.turn_off(name))

    return router

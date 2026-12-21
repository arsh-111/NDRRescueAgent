"""Per-brand settings (G2). Session 5 moves this to YAML; until then, overrides live in BRANDS."""

from dataclasses import dataclass

from app.config import get_settings


@dataclass(frozen=True)
class Brand:
    name: str
    allow_prepaid: bool = True
    support_contact: str = ""  # empty -> the Dellivery ops desk (OPS_CONTACT)

    @property
    def contact(self) -> str:
        return self.support_contact or get_settings().ops_contact


BRANDS: dict[str, Brand] = {}


def brand(name: str) -> Brand:
    return BRANDS.get(name) or Brand(name=name)

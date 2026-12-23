"""Per-brand settings (G2), loaded once from brands.yaml next to this file."""

from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from app.config import get_settings

ACTIONS = ("reschedule", "address_update", "prepaid_switch", "rto")
LANGUAGES = ("en", "hinglish", "hi", "ta")


@dataclass(frozen=True)
class Brand:
    name: str
    tone: str = "friendly"  # friendly | formal
    languages: tuple[str, ...] = LANGUAGES
    actions: tuple[str, ...] = ACTIONS
    support_contact: str = ""  # empty -> the Dellivery ops desk (OPS_CONTACT)

    @property
    def contact(self) -> str:
        return self.support_contact or get_settings().ops_contact

    @property
    def allow_prepaid(self) -> bool:
        return "prepaid_switch" in self.actions

    def language(self, lang: str) -> str:
        """The language to reply in: the customer's, if the brand has it enabled."""
        return lang if lang in self.languages else self.languages[0]


def _brand(name: str, raw: dict[str, Any]) -> Brand:
    tone = raw.get("tone", "friendly")
    langs = tuple(raw.get("languages") or LANGUAGES)
    actions = tuple(raw.get("actions") or ACTIONS)
    # Fail loudly on a typo in brands.yaml rather than chatting with a half-configured brand.
    if (
        tone not in ("friendly", "formal")
        or not set(langs) <= set(LANGUAGES)
        or not set(actions) <= set(ACTIONS)
    ):
        raise ValueError(
            f"brands.yaml: bad settings for {name}: tone={tone} languages={langs} actions={actions}"
        )
    return Brand(name, tone, langs, actions, str(raw.get("support_contact") or ""))


@cache
def _load() -> tuple[dict[str, Any], dict[str, Brand]]:
    data = yaml.safe_load((Path(__file__).with_name("brands.yaml")).read_text(encoding="utf-8"))
    default = data.get("default") or {}
    brands = {n: _brand(n, {**default, **(raw or {})}) for n, raw in (data.get("brands") or {}).items()}
    return default, brands


def brand(name: str) -> Brand:
    default, brands = _load()
    return brands.get(name) or _brand(name, default)

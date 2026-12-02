"""watchlist.yaml 로드/저장."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

import yaml

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_WATCHLIST = BASE_DIR / "watchlist.yaml"

DEFAULT_SETTINGS = {
    "discount_pct": 5.0,
    "keywords": ["급매", "급처"],
    "exclude_low_floor": True,
    "min_listings_for_median": 3,
    "daily_summary_hour": 9,
    "active_hours": [0, 23],
    "request_delay_sec": 2.0,
}


@dataclass
class Complex:
    name: str
    complex_no: Optional[str] = None
    search: Optional[str] = None
    area_min: float = 83.0
    area_max: float = 86.0
    target_price: Optional[int] = None  # 만원
    ref_price: Optional[int] = None  # 만원

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Watchlist:
    complexes: list[Complex] = field(default_factory=list)
    settings: dict = field(default_factory=lambda: dict(DEFAULT_SETTINGS))
    path: Path = DEFAULT_WATCHLIST

    @classmethod
    def load(cls, path: Path | str = DEFAULT_WATCHLIST) -> "Watchlist":
        path = Path(path)
        data = {}
        if path.exists():
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        complexes = [
            Complex(**{k: v for k, v in c.items() if k in Complex.__dataclass_fields__})
            for c in data.get("complexes") or []
        ]
        for c in complexes:
            if c.complex_no is not None:
                c.complex_no = str(c.complex_no)
        settings = dict(DEFAULT_SETTINGS)
        settings.update(data.get("settings") or {})
        return cls(complexes=complexes, settings=settings, path=path)

    def save(self) -> None:
        data = {
            "complexes": [c.to_dict() for c in self.complexes],
            "settings": self.settings,
        }
        self.path.write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )

    def find(self, key: str) -> Optional[Complex]:
        for c in self.complexes:
            if c.name == key or (c.complex_no and c.complex_no == str(key)):
                return c
        return None

    def add(self, c: Complex) -> None:
        if self.find(c.name) or (c.complex_no and self.find(c.complex_no)):
            raise ValueError(f"이미 등록된 단지입니다: {c.name}")
        self.complexes.append(c)

    def remove(self, key: str) -> Complex:
        c = self.find(key)
        if not c:
            raise KeyError(f"등록되지 않은 단지입니다: {key}")
        self.complexes.remove(c)
        return c

"""Bilingual application error: the API returns {"detail": {"en": ..., "ar": ...}}."""
from __future__ import annotations


class AppError(Exception):
    def __init__(self, status: int, en: str, ar: str, **extra):
        super().__init__(en)
        self.status, self.en, self.ar, self.extra = status, en, ar, extra

    def body(self) -> dict:
        return {"detail": {"en": self.en, "ar": self.ar, **self.extra}}


def not_found() -> AppError:
    return AppError(404, "Record not found", "السجل غير موجود")

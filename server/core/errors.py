"""
BookChive 전용 예외 계층.

모든 에러는 파일명/함수명/발생 단계를 context로 전달한다.
raise PostypeAccessError('구매 차단', file=url, stage='fetch') 형태로 사용.
"""


class BookChiveError(Exception):
    """모든 BookChive 예외의 기반 클래스."""

    def __init__(self, message: str = '', *, context: str = '', file: str = '', stage: str = ''):
        super().__init__(message)
        self.message = message
        self.context = context  # 발생 함수명
        self.file = file        # 처리 중인 파일명 또는 URL
        self.stage = stage      # fetch / parse / validate / write

    def __str__(self) -> str:
        parts = [self.message]
        if self.stage:
            parts.append(f'[단계: {self.stage}]')
        if self.file:
            parts.append(f'[파일: {self.file}]')
        if self.context:
            parts.append(f'[위치: {self.context}]')
        return ' '.join(parts)


# ── 크롤링 오류 ──────────────────────────────────────────────────────────────

class ScrapingError(BookChiveError):
    """크롤링/요청 실패."""


class PostypeError(ScrapingError):
    """포스타입 관련 오류."""


class PostypeAccessError(PostypeError):
    """포스타입 구매/성인 인증 차단."""


class PostDeletedError(ScrapingError):
    """삭제되거나 존재하지 않는 포스트."""


# ── 설정 오류 ─────────────────────────────────────────────────────────────────

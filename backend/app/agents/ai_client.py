from dataclasses import dataclass

from pydantic import BaseModel


@dataclass
class StructuredGeneration:
    output: BaseModel
    token_usage: dict | None


class AIServiceError(RuntimeError):
    pass

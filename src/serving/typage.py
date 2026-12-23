"""Types partagés par l’agent, vérifiés par mypy en CI."""

from collections.abc import Callable
from datetime import datetime
from typing import Any, TypeAlias


Message: TypeAlias = dict[str, Any]
Resultat: TypeAlias = dict[str, Any]
Arguments: TypeAlias = dict[str, Any]
Ligne: TypeAlias = tuple[datetime, float | None]
Appel: TypeAlias = tuple[str, Arguments]
LLM: TypeAlias = Callable[[list[Message]], Message]
Executeur: TypeAlias = Callable[[str, Arguments], Resultat]

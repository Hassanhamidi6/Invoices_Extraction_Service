"""Name → factory registry so extraction engines can be swapped by configuration."""
from collections.abc import Callable, Iterable

from app.extraction.base import FieldExtractor

ExtractorFactory = Callable[[], FieldExtractor]


class ExtractorRegistry:
    def __init__(self) -> None:
        self._factories: dict[str, ExtractorFactory] = {}

    def register(self, name: str, factory: ExtractorFactory, *, replace: bool = False) -> None:
        if name in self._factories and not replace:
            raise ValueError(f"Extractor '{name}' is already registered.")
        self._factories[name] = factory

    def available(self) -> list[str]:
        return sorted(self._factories)

    def create(self, names: Iterable[str]) -> list[FieldExtractor]:
        extractors = []
        for name in names:
            if name not in self._factories:
                raise ValueError(f"Unknown extractor '{name}'. Available: {self.available()}")
            extractors.append(self._factories[name]())
        return extractors


def build_default_registry() -> ExtractorRegistry:
    from app.extraction.rules import RuleBasedExtractor

    registry = ExtractorRegistry()
    registry.register(RuleBasedExtractor.name, RuleBasedExtractor)
    # Phase 4: registry.register("layout_model", LayoutModelExtractor)   (tier 2)
    # Phase 5: registry.register("vlm", VlmExtractor)                     (tier 3)
    return registry

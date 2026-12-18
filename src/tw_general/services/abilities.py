"""Whether a unit type has a special ability, from the Napoleon unit catalogue.

The bridge does not call this yet: a state file has cav/inf/art, not the catalogue key.
"""

from pathlib import Path

from tw_general.repositories.battle_files import UnitCatalogueRepository

_CATALOGUE_PATH = Path(__file__).resolve().parents[1] / "data" / "napoleon_units.json"


def unit_has_ability(unit_type_key: str, name: str) -> bool:
    """True when the catalogue lists `name` as a special ability of this unit type."""
    catalogue = UnitCatalogueRepository(_CATALOGUE_PATH).read()
    spec = catalogue.get(unit_type_key)
    if spec is None:
        return False
    return any(
        capability.tag == "special_ability" and capability.text == name
        for capability in spec.capabilities
    )

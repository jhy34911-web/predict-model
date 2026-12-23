"""Mass of the selected product on the model's own feed or charge basis."""
from typing import Any

FEED_KEYS = ("feed_rate_kg_h", "eo_feed_kg_h", "initial_charge_kg", "initial_eo_kg", "initial_syngas_kg", "initial_propane_kg")


def product_mass(result: dict[str, Any], feed_mass: float) -> float:
    """Use the model's specified fresh feed, never total wet outlet mass."""
    pm = result["primary_metric"]
    if pm["unit"] == "wt%":
        # Includes net H2 on methane, BTX sums, and dry-feed cracking yields.
        return feed_mass * float(pm["value"]) / 100.0
    if pm["key"] == "meg_molar_yield_pct":
        # The MEG model already converts product kmol to kg using its own MW.
        for row in result["products"]:
            if row["species"] == "C2H6O2":
                return float(row["mass_flow_kg_h"])
    raise ValueError("이 수율의 제품 질량 환산 기준이 정의되지 않았습니다.")

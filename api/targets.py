from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Body(Input):
    age: int = Field(ge=1, le=110)
    sex: Literal["female", "male"]
    height: float = Field(gt=0, le=300)
    height_unit: Literal["cm", "in"] = "cm"
    weight: float = Field(gt=0, le=700)
    weight_unit: Literal["kg", "lb"] = "kg"
    activity: Literal["sedentary", "light", "moderate", "very active", "extremely active"]
    goal: Literal["maintain", "lose", "gain"]
    override: int | None = Field(None, ge=1, le=8000)
    protein_override: float | None = Field(None, gt=0, le=500)
    fat_override: float | None = Field(None, gt=0, le=400)
    carbs_override: float | None = Field(None, ge=0, le=1000)


def rnd(v):
    return int(Decimal(str(v)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def targets(b):
    kg = b.weight * (0.45359237 if b.weight_unit == "lb" else 1)
    cm = b.height * (2.54 if b.height_unit == "in" else 1)
    if b.age < 18:
        if b.goal == "lose":
            raise HTTPException(422, "Weight-loss goals are for adults.")
        return {
            "kcal": None,
            "protein": None,
            "carbs": None,
            "fat": None,
            "warning": "You can keep a meal diary. Ask a qualified clinician about targets while growing.",
        }
    if not 25 <= kg <= 350 or not 100 <= cm <= 250:
        raise HTTPException(422, "Check height, weight and units.")
    bmr = 10 * kg + 6.25 * cm - 5 * b.age + (5 if b.sex == "male" else -161)
    tdee = (
        bmr
        * dict(
            zip(
                ("sedentary", "light", "moderate", "very active", "extremely active"),
                (1.2, 1.375, 1.55, 1.725, 1.9),
                strict=True,
            )
        )[b.activity]
    )
    floor = 1500 if b.sex == "male" else 1200
    import math

    minimum = max(floor, math.ceil(tdee - 0.01 * kg * 7700 / 7))
    planned = tdee + {"gain": 300, "maintain": 0, "lose": -500}[b.goal]
    wanted = b.override if b.override is not None else planned
    kcal = max(minimum, rnd(wanted))
    warning = (
        "This target is very low. The safer minimum is applied. Discuss a lower target with a doctor or dietitian."
        if wanted < minimum
        else None
    )
    protein = b.protein_override or kg * (1.2 if b.goal == "maintain" else 1.6)
    fat = b.fat_override or kcal * 0.30 / 9
    carbs = (kcal - protein * 4 - fat * 9) / 4 if b.carbs_override is None else b.carbs_override
    if carbs < 0 or abs(protein * 4 + fat * 9 + carbs * 4 - kcal) > max(10, kcal * 0.02):
        raise HTTPException(
            422,
            "These macros do not fit the energy target. Adjust them or use calculated macros.",
        )
    return dict(
        kcal=kcal,
        protein=rnd(protein),
        carbs=rnd(carbs),
        fat=rnd(fat),
        bmr=rnd(bmr),
        tdee=rnd(tdee),
        minimum=minimum,
        warning=warning,
    )

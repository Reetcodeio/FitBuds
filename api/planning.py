"""Generate ordinary meal combinations from traceable catalog foods."""

from datetime import timedelta
from uuid import UUID, uuid5
from fastapi import HTTPException
from pydantic import Field
from . import main
from .diary_addons import router, Plan, plan, read, write
from .food import CAT
from .targets import Input

COMBINATIONS = {
    "breakfast": [
        ["oats-dry", "banana-fruit", "greek-yogurt"],
        ["low-fat-curd", "apple", "chia-seeds"],
        ["millet-cooked", "pear", "pumpkin-seeds"],
    ],
    "lunch": [
        ["quinoa-cooked", "boiled-chana", "carrot-raw"],
        ["brown-rice", "tofu-firm", "sweet-corn"],
        ["millet-cooked", "boiled-chana", "beetroot"],
    ],
    "dinner": [
        ["brown-rice", "boiled-chana", "low-fat-curd"],
        ["quinoa-cooked", "tofu-firm", "sweet-corn"],
        ["millet-cooked", "boiled-chana", "carrot-raw"],
    ],
    "snacks": [
        ["apple", "almonds"],
        ["banana-fruit", "pumpkin-seeds"],
        ["pear", "sunflower-seeds"],
    ],
}


class Builder(Input):
    id: UUID
    start: main.Date
    days: int = Field(ge=1, le=15)
    meals: list[main.Meal] = Field(min_length=1, max_length=4)


@router.post("/plan/build")
def build(b: Builder, ctx: main.Ctx):
    old = read(ctx, "build", b.id)
    request = b.model_dump(mode="json")
    if old:
        if old["input"] != request:
            raise HTTPException(409, "Plan request changed.")
        return old["result"]
    allergies = set(ctx[2]["allergies"])
    if allergies - set(main.ALLERGENS):
        raise HTTPException(
            422, "The planner cannot filter one or more allergens in your profile."
        )

    def allowed(k):
        f = CAT[k]
        return (
            f.get("allergens") is not None
            and not allergies.intersection(f["allergens"])
            and (ctx[2]["diet"] != "Jain" or f.get("jain") is True)
            and (f.get("diet") == "vegetarian" or f.get("diet") == ctx[2]["diet"])
        )

    made = 0
    for i in range(b.days):
        day = b.start + timedelta(days=i)
        for meal in dict.fromkeys(b.meals):
            candidates = [
                combo for combo in COMBINATIONS[meal] if all(allowed(k) for k in combo)
            ]
            if not candidates:
                raise HTTPException(
                    422,
                    f"No complete {meal} combination matches these preferences. Plan foods manually.",
                )
            for k in candidates[(day.toordinal()) % len(candidates)]:
                plan(
                    Plan(
                        id=uuid5(b.id, f"{day}/{meal}/{k}"),
                        day=day,
                        meal=meal,
                        food_id=k,
                        grams=CAT[k]["portion"],
                    ),
                    ctx,
                )
                made += 1
    result = {"planned_foods": made}
    write(ctx, "build", b.id, b.start, {"input": request, "result": result})
    return result

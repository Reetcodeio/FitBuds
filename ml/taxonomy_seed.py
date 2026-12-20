"""Source of truth for the fitness-tracker visual taxonomy. Run to regenerate data/fitness_taxonomy.json.

Each class: category, display name, aliases used to match public dataset labels, and the
ingredient key in data/ingredients.json or dish id in the recipe catalog when one exists.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# category -> list of (class_id, name, [aliases], nutrition key or None)
SEED = {
    "Indian dishes": [
        ("roti", "Roti / chapati", ["chapati", "roti", "phulka"], "roti"),
        ("paratha", "Paratha", ["paratha"], "paratha"),
        ("puri", "Puri", ["puri", "poori"], "puri"),
        ("naan", "Naan", ["naan"], "naan"),
        ("plain-rice", "Plain rice", ["rice", "steamed rice", "basmati"], "plain-rice"),
        ("jeera-rice", "Jeera rice / pulao", ["pulao", "jeera rice", "pilaf"], "jeera-rice"),
        ("khichdi", "Khichdi", ["khichdi"], "khichdi"),
        ("biryani", "Biryani", ["biryani"], "biryani"),
        ("yellow-dal", "Dal", ["dal", "dhal", "dal tadka", "lentil soup"], "yellow-dal"),
        ("dal-makhani", "Dal makhani", ["dal makhani"], "dal-makhani"),
        ("rajma", "Rajma", ["rajma"], "rajma"),
        ("chole", "Chole", ["chole", "chana masala"], "chole"),
        ("kadhi", "Kadhi", ["kadhi"], "kadhi"),
        ("sambar", "Sambar", ["sambar"], "sambar"),
        ("aloo-gobi", "Aloo gobi", ["aloo gobi"], "aloo-gobi"),
        ("bhindi", "Bhindi sabzi", ["bhindi masala", "okra curry"], "bhindi"),
        ("aloo-sabzi", "Aloo sabzi", ["aloo sabzi", "potato curry"], "aloo-sabzi"),
        ("mixed-veg", "Mixed vegetable sabzi", ["mixed vegetable curry"], "mixed-veg"),
        ("baingan-bharta", "Baingan bharta", ["baingan bharta"], "baingan-bharta"),
        ("saag", "Saag", ["saag", "sarson ka saag"], "saag"),
        ("palak-paneer", "Palak paneer", ["palak paneer"], "palak-paneer"),
        ("matar-paneer", "Matar paneer", ["matar paneer"], "matar-paneer"),
        ("paneer-bhurji", "Paneer bhurji", ["paneer bhurji"], "paneer-bhurji"),
        ("egg-curry", "Egg curry", ["egg curry"], "egg-curry"),
        ("fish-curry", "Fish curry", ["fish curry"], "fish-curry"),
        ("chicken-curry", "Chicken curry", ["chicken curry"], "chicken-curry"),
        (
            "butter-chicken",
            "Butter chicken / tikka masala",
            ["butter chicken", "chicken tikka masala"],
            "butter-chicken",
        ),
        (
            "tandoori-chicken",
            "Tandoori chicken / tikka",
            ["tandoori chicken", "chicken tikka"],
            None,
        ),
        ("poha", "Poha", ["poha"], "poha"),
        ("upma", "Upma", ["upma"], "upma"),
        ("idli", "Idli", ["idli"], "idli"),
        ("dosa", "Dosa", ["dosa", "masala dosa"], "dosa"),
        ("uttapam", "Uttapam", ["uttapam"], None),
        ("vada", "Vada", ["vada", "medu vada"], None),
        ("besan-chilla", "Besan chilla", ["chilla", "besan chilla"], "besan-chilla"),
        ("raita", "Raita", ["raita"], "raita"),
        ("pakora", "Pakora", ["pakora", "bhaji"], "pakora"),
        ("samosa", "Samosa", ["samosa"], "samosa"),
        ("pav-bhaji", "Pav bhaji", ["pav bhaji"], "pav-bhaji"),
        ("momos", "Momos / dumplings", ["dumpling", "momo", "gyoza"], "momos"),
        ("kheer", "Kheer", ["kheer", "rice pudding"], "kheer"),
        ("halwa", "Halwa", ["halwa"], "halwa"),
        ("gulab-jamun", "Gulab jamun", ["gulab jamun"], "gulab-jamun"),
        ("jalebi", "Jalebi", ["jalebi"], None),
        ("ladoo", "Ladoo", ["laddu", "ladoo"], None),
        ("chai", "Chai", ["chai", "masala chai", "masala tea"], "chai"),
        ("lassi", "Lassi / buttermilk", ["lassi", "buttermilk", "chaas"], "chaas"),
    ],
    "Protein foods": [
        ("chicken-breast", "Chicken breast", ["chicken breast", "grilled chicken"], "chicken"),
        (
            "chicken-pieces",
            "Chicken (other cuts)",
            ["chicken", "fried chicken", "roast chicken"],
            "chicken_thigh",
        ),
        ("egg", "Egg (whole)", ["egg", "eggs"], "egg"),
        ("boiled-egg", "Boiled egg", ["boiled egg", "deviled egg", "hard boiled egg"], "egg"),
        ("omelette", "Omelette", ["omelette"], "omelette"),
        ("fried-egg", "Fried egg", ["fried egg"], "egg"),
        (
            "scrambled-eggs",
            "Scrambled eggs / bhurji",
            ["scrambled eggs", "anda bhurji"],
            "anda-bhurji",
        ),
        (
            "paneer",
            "Paneer cubes",
            ["paneer", "cottage cheese", "queso fresco"],
            "paneer_proxy",
        ),
        ("tofu", "Tofu", ["tofu"], "tofu"),
        ("fish", "Fish", ["fish", "fish fillet", "fried fish"], "fish"),
        ("salmon", "Salmon", ["salmon"], "salmon"),
        ("shrimp", "Prawns / shrimp", ["shrimp", "prawn"], "shrimp"),
        ("mutton", "Mutton / lamb", ["lamb", "mutton", "lamb chop"], "lamb"),
        ("beef-steak", "Steak / beef", ["steak", "beef"], None),
        ("pork", "Pork", ["pork", "bacon", "ham"], None),
        ("sausage", "Sausage", ["sausage", "hot dog"], None),
        ("protein-shake", "Protein shake", ["protein shake", "whey", "protein powder"], None),
        ("protein-bar", "Protein / granola bar", ["protein bar", "granola bar"], None),
        ("greek-yogurt", "Yogurt / curd", ["yogurt", "greek yogurt", "curd", "dahi"], "curd"),
        ("sprouts", "Sprouts", ["sprouts", "bean sprouts"], None),
        ("soya-chunks", "Soya chunks", ["soya chunks", "textured vegetable protein"], None),
    ],
    "Grains and carbs": [
        ("brown-rice", "Brown rice", ["brown rice"], None),
        ("fried-rice", "Fried rice", ["fried rice"], "fried-rice"),
        ("oatmeal", "Oats / oatmeal", ["oatmeal", "porridge", "oats"], "oats"),
        (
            "muesli",
            "Muesli / cereal",
            ["muesli", "breakfast cereal", "granola", "corn flakes"],
            None,
        ),
        (
            "bread",
            "Bread / toast",
            ["bread", "toast", "white bread", "whole wheat bread"],
            None,
        ),
        ("pasta", "Pasta", ["pasta", "spaghetti", "macaroni"], None),
        ("noodles", "Noodles", ["noodle", "instant noodles", "ramen", "chow mein"], None),
        ("quinoa", "Quinoa", ["quinoa"], None),
        ("potato", "Potato", ["potato", "boiled potato", "mashed potato"], "potato"),
        ("sweet-potato", "Sweet potato", ["sweet potato"], None),
        ("corn", "Corn", ["corn", "sweet corn", "maize"], "corn"),
        ("sandwich", "Sandwich", ["sandwich", "submarine sandwich"], None),
        ("wrap", "Wrap / roll", ["wrap", "burrito", "kathi roll", "frankie"], None),
        ("pancake", "Pancake", ["pancake"], None),
    ],
    "Fruits": [
        (k, n, a, u)
        for k, n, a, u in [
            ("apple", "Apple", ["apple"], None),
            ("banana", "Banana", ["banana"], "banana"),
            ("orange", "Orange", ["orange", "mandarin orange", "tangerine"], None),
            ("mango", "Mango", ["mango"], None),
            ("grapes", "Grapes", ["grape"], None),
            ("watermelon", "Watermelon", ["watermelon"], None),
            ("papaya", "Papaya", ["papaya"], None),
            ("pineapple", "Pineapple", ["pineapple"], None),
            ("pomegranate", "Pomegranate", ["pomegranate"], None),
            ("guava", "Guava", ["guava"], None),
            ("strawberry", "Strawberry", ["strawberry"], None),
            (
                "berries",
                "Blueberries / berries",
                ["blueberry", "raspberry", "blackberry"],
                None,
            ),
            ("kiwi", "Kiwi", ["kiwifruit", "kiwi"], None),
            ("pear", "Pear", ["pear"], None),
            ("peach", "Peach", ["peach"], None),
            ("lemon", "Lemon / lime", ["lemon", "lime", "lemon juice", "lime juice"], "lemon"),
            ("avocado", "Avocado", ["avocado"], None),
            ("dates", "Dates", ["date", "date palm"], None),
            ("coconut", "Coconut", ["coconut"], "coconut_dry"),
            ("melon", "Melon", ["cantaloupe", "melon", "honeydew"], None),
            ("cherry", "Cherry", ["cherry"], None),
        ]
    ],
    "Vegetables": [
        ("tomato", "Tomato", ["tomato"], "tomato"),
        ("onion", "Onion", ["onion"], "onion"),
        ("cucumber", "Cucumber", ["cucumber"], "cucumber"),
        ("carrot", "Carrot", ["carrot"], "carrot"),
        ("cauliflower", "Cauliflower", ["cauliflower"], "gobi"),
        ("cabbage", "Cabbage", ["cabbage"], "cabbage"),
        ("broccoli", "Broccoli", ["broccoli"], None),
        (
            "spinach",
            "Spinach / leafy greens",
            ["spinach", "leaf vegetable", "kale", "mixed greens", "greens", "arugula"],
            "spinach",
        ),
        ("okra", "Okra", ["okra"], "okra"),
        ("eggplant", "Eggplant", ["eggplant"], "eggplant"),
        ("peas", "Peas", ["pea", "green peas"], "peas"),
        (
            "green-beans",
            "Green beans",
            ["green bean", "common bean", "string bean"],
            "beans_green",
        ),
        ("capsicum", "Capsicum / bell pepper", ["bell pepper", "capsicum"], "pepper"),
        ("mushroom", "Mushroom", ["mushroom", "edible mushroom"], "mushroom"),
        ("lettuce", "Lettuce", ["lettuce"], None),
        ("beetroot", "Beetroot", ["beetroot", "beet"], None),
        ("bottle-gourd", "Bottle gourd", ["bottle gourd", "calabash"], "lauki"),
        ("bitter-gourd", "Bitter gourd", ["bitter melon", "bitter gourd"], "karela"),
        ("pumpkin", "Pumpkin", ["pumpkin", "winter squash"], "pumpkin"),
        ("radish", "Radish", ["radish", "daikon"], None),
        ("zucchini", "Zucchini", ["zucchini"], None),
        ("garlic", "Garlic", ["garlic"], "garlic"),
        ("ginger", "Ginger", ["ginger"], "ginger"),
        (
            "green-chili",
            "Green chili",
            ["chili pepper", "green chili pepper", "jalapeño"],
            "green_chili",
        ),
        ("coriander-leaves", "Coriander leaves", ["coriander", "cilantro"], "coriander_leaves"),
        # Moved from Indian dishes: most salad photos are not Indian, and it skewed that category.
        ("salad", "Salad", ["salad", "green salad"], "salad"),
    ],
    "Legumes, nuts and seeds": [
        ("lentils", "Lentils (raw)", ["lentil"], "lentil_raw"),
        ("chickpeas", "Chickpeas (raw or boiled)", ["chickpea"], "chana_raw"),
        ("kidney-beans", "Kidney beans", ["kidney bean"], "rajma_raw"),
        ("peanuts", "Peanuts", ["peanut"], "peanut"),
        ("peanut-butter", "Peanut butter", ["peanut butter"], None),
        ("almonds", "Almonds", ["almond"], "almond"),
        ("cashews", "Cashews", ["cashew"], "cashew"),
        ("walnuts", "Walnuts", ["walnut"], None),
        (
            "seeds",
            "Chia / flax / pumpkin seeds",
            ["chia", "flax", "pumpkin seed", "sunflower seed"],
            None,
        ),
        ("sesame", "Sesame", ["sesame"], "sesame"),
    ],
    "Dairy and fats": [
        ("milk", "Milk", ["milk"], "milk"),
        ("cheese", "Cheese", ["cheese", "cheddar cheese", "mozzarella"], None),
        ("butter", "Butter", ["butter"], "butter"),
        ("ghee", "Ghee", ["ghee", "clarified butter"], "ghee"),
        (
            "cooking-oil",
            "Cooking oil",
            ["cooking oil", "vegetable oil", "olive oil", "oil"],
            "oil",
        ),
        ("cream", "Cream", ["cream", "whipped cream"], "cream"),
        ("ice-cream", "Ice cream", ["ice cream", "frozen dessert", "kulfi"], None),
    ],
    "Spices and staples": [
        ("turmeric", "Turmeric", ["turmeric"], "turmeric"),
        ("cumin", "Cumin", ["cumin"], "cumin"),
        ("chili-powder", "Red chili powder", ["chili powder", "paprika"], "chili_powder"),
        ("cardamom", "Cardamom", ["cardamom"], "cardamom"),
        ("cinnamon", "Cinnamon", ["cinnamon"], "cinnamon"),
        ("cloves", "Cloves", ["clove"], "cloves"),
        ("black-pepper", "Black pepper", ["black pepper"], "black_pepper"),
        ("mustard-seeds", "Mustard seeds", ["mustard seed", "mustard plant"], "mustard_seed"),
        ("salt", "Salt", ["salt"], "salt"),
        ("sugar", "Sugar", ["sugar", "sugar cube"], "sugar"),
        ("honey", "Honey", ["honey"], "honey"),
        ("flour", "Flour / atta", ["flour", "whole wheat flour"], "atta"),
        ("masala", "Mixed masala", ["masala", "garam masala"], None),
    ],
    "Drinks": [
        ("coffee", "Coffee", ["coffee", "espresso", "cappuccino", "latte"], None),
        ("tea", "Tea", ["tea", "green tea", "black tea"], "tea"),
        ("juice", "Juice", ["juice", "orange juice"], None),
        ("smoothie", "Smoothie", ["smoothie"], None),
        ("soft-drink", "Soft drink", ["soft drink", "cola", "soda"], None),
        ("beer", "Beer", ["beer"], None),
        ("wine", "Wine", ["wine"], None),
        ("coconut-water", "Coconut water", ["coconut water"], None),
        ("water", "Water", ["drinking water", "water bottle", "bottled water"], None),
    ],
    "Snacks, sweets and fast food": [
        ("pizza", "Pizza", ["pizza"], None),
        ("burger", "Burger", ["hamburger", "burger", "cheeseburger"], None),
        ("french-fries", "French fries", ["french fries"], None),
        ("chips", "Chips / namkeen", ["potato chip", "chips", "namkeen"], None),
        ("biscuits", "Biscuits / cookies", ["cookie", "biscuit", "cracker"], None),
        ("chocolate", "Chocolate", ["chocolate", "chocolate bar"], None),
        ("cake", "Cake / pastry", ["cake", "pastry", "muffin", "cupcake"], None),
        ("doughnut", "Doughnut", ["doughnut"], None),
        ("popcorn", "Popcorn", ["popcorn"], None),
        ("soup", "Soup", ["soup"], None),
        ("packaged-food", "Packaged product", ["packaged goods", "packaged food"], None),
    ],
    "Not food": [
        ("not-food", "Not food", [], None),
        # Live animals are not food. Kept apart from the chicken and fish dishes so that a photo
        # of a hen, a rooster or an aquarium can never teach or test a food class.
        (
            "live-chicken",
            "Live chicken or hen",
            ["live chicken", "hen", "rooster", "live poultry"],
            None,
        ),
        ("live-fish", "Live fish", ["live fish", "aquarium fish"], None),
    ],
}

# Reporting tags for evaluation slices; a class can carry several. Every class in Indian dishes
# also gets "indian". "healthy" and "junk" never overlap. They describe what a class usually is,
# for slicing results; the nutrition shown to people still comes from its nutrition key.
TAGS = {
    "chicken-dish": [
        "chicken-breast",
        "chicken-pieces",
        "chicken-curry",
        "butter-chicken",
        "tandoori-chicken",
    ],
    "live-animal": ["live-chicken", "live-fish"],
    # Composed dishes that are not Indian.
    "international-dish": [
        "pizza",
        "burger",
        "pasta",
        "noodles",
        "sandwich",
        "wrap",
        "fried-rice",
        "pancake",
        "soup",
        "salad",
    ],
    # Minimally processed plant foods, lean protein, whole grains and dal-type staples.
    "healthy": [
        "lentils",
        "chickpeas",
        "kidney-beans",
        "peanuts",
        "almonds",
        "cashews",
        "walnuts",
        "seeds",
        "sesame",
        "chicken-breast",
        "egg",
        "boiled-egg",
        "fish",
        "salmon",
        "shrimp",
        "tofu",
        "greek-yogurt",
        "sprouts",
        "soya-chunks",
        "brown-rice",
        "oatmeal",
        "quinoa",
        "yellow-dal",
        "rajma",
        "chole",
        "sambar",
        "idli",
        "khichdi",
        "water",
        "coconut-water",
    ],
    # Deep-fried, sugar-heavy or ultra-processed foods and sugary drinks.
    "junk": [
        "pizza",
        "burger",
        "french-fries",
        "chips",
        "biscuits",
        "chocolate",
        "cake",
        "doughnut",
        "ice-cream",
        "soft-drink",
        "samosa",
        "pakora",
        "vada",
        "puri",
        "jalebi",
        "gulab-jamun",
        "ladoo",
        "halwa",
        "sausage",
    ],
}
# Every fruit and vegetable is also tagged healthy.
HEALTHY_CATEGORIES = ("Fruits", "Vegetables")


def class_tags(cid, category):
    tags = {tag for tag, ids in TAGS.items() if cid in ids}
    if category == "Indian dishes":
        tags.add("indian")
    if category in HEALTHY_CATEGORIES:
        tags.add("healthy")
    return sorted(tags)


def build():
    from api.food import CAT, ING

    classes = []
    seen = set()
    tagged = {cid for ids in TAGS.values() for cid in ids}
    for cat, items in SEED.items():
        for cid, name, aliases, key in items:
            if cid in seen:
                raise ValueError("duplicate class " + cid)
            seen.add(cid)
            if key and key not in ING and key not in CAT:
                raise ValueError(f"{cid}: unknown nutrition key {key}")
            classes.append(
                {
                    "id": cid,
                    "name": name,
                    "category": cat,
                    "aliases": aliases,
                    "nutrition_key": key,
                    "nutrition_kind": None
                    if not key
                    else ("ingredient" if key in ING else "dish"),
                    "tags": class_tags(cid, cat),
                }
            )
    if tagged - seen:
        raise ValueError("tags name unknown classes: " + ", ".join(sorted(tagged - seen)))
    both = [c["id"] for c in classes if {"healthy", "junk"} <= set(c["tags"])]
    if both:
        raise ValueError("healthy and junk overlap: " + ", ".join(both))
    out = {"version": "2026-12-20", "classes": classes}
    (ROOT / "data/fitness_taxonomy.json").write_text(
        json.dumps(out, indent=1, ensure_ascii=False) + "\n"
    )
    return out


if __name__ == "__main__":
    t = build()
    print(len(t["classes"]), "classes")

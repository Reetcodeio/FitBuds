"""Create the fixed food vocabulary used by the local CLIP image encoder."""

import argparse
import json
from pathlib import Path

# Short visual names and ordinary catalog search terms. One line is one food concept.
FOODS = """
banana
apple
pear
peach
orange
grapes
strawberries
blueberries
mango
pineapple
watermelon
kiwi
avocado
pomegranate
dates
raisins
tomato
cucumber
carrots
broccoli
cauliflower
green beans
green peas
sweet corn
spinach
mushrooms
bell pepper
cabbage
asparagus
roasted vegetables
green salad
baked potato
mashed potatoes
sweet potato
french fries
potato chips
almonds
cashews
peanuts
pistachios
walnuts
rice
brown rice
quinoa
oatmeal
breakfast cereal
granola
lentil soup
dal tadka
chickpea curry
black beans
kidney beans
tofu
tempeh
paneer curry
butter chicken
grilled chicken
fried chicken
chicken wings
steak
hamburger
meatballs
salmon
grilled fish
shrimp
canned tuna
sushi
hard boiled egg
fried egg
scrambled eggs
omelette
bacon
sausage
cheese
plain yogurt
cottage cheese
pizza
pasta with tomato sauce
spaghetti
lasagna
macaroni and cheese
noodles
ramen
fried rice
sandwich
toast
white bread
whole wheat bread
croissant
bagel
flatbread
roti
naan
paratha
dosa
idli
samosa
biryani
khichdi
pakora
pav bhaji
pancakes
waffles
tacos
burrito
quesadilla
dumplings
spring rolls
hummus
falafel
vegetable soup
ice cream
chocolate cake
cookies
chocolate
brownies
doughnut
muffin
cheesecake
popcorn
coffee
tea
milk
orange juice
""".strip().splitlines()
BACKGROUND = [
    "an empty plate",
    "an empty table",
    "a person",
    "a room",
    "a landscape",
    "printed text on paper",
    "a product label with writing",
    "a building",
    "a computer",
    "a hand",
    "cutlery",
    "a blank image",
    "a glass of water",
    "an object that is not food",
]


def main():
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("text_onnx", type=Path)
    p.add_argument("tokenizer_json", type=Path)
    p.add_argument("--out", type=Path, default=Path("ml/plate-model"))
    args = p.parse_args()
    tokenizer = Tokenizer.from_file(str(args.tokenizer_json))
    tokenizer.enable_padding(pad_id=49407, pad_token="<|endoftext|>")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    model = ort.InferenceSession(
        str(args.text_onnx), options, providers=["CPUExecutionProvider"]
    )
    labels = FOODS + BACKGROUND
    prompts = [
        ("a photo of " + label + " on a plate" if i < len(FOODS) else "a photo of " + label)
        for i, label in enumerate(labels)
    ]
    vectors = []
    for i in range(0, len(prompts), 12):
        batch = tokenizer.encode_batch(prompts[i : i + 12])
        tokens = np.asarray([x.ids for x in batch], dtype=np.int64)
        output = model.run(["text_embeds"], {"input_ids": tokens})[0]
        vectors.append(output / np.maximum(1e-8, np.linalg.norm(output, axis=1, keepdims=True)))
    args.out.mkdir(parents=True, exist_ok=True)
    np.save(
        args.out / "labels.npy", np.concatenate(vectors).astype("float32"), allow_pickle=False
    )
    (args.out / "vocabulary.json").write_text(
        json.dumps({"foods": FOODS, "background": BACKGROUND}, indent=2) + "\n"
    )
    print(f"{len(FOODS)} food labels and {len(BACKGROUND)} background labels.")


if __name__ == "__main__":
    main()

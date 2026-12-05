"""Load the jewelry catalogue into ItemsTable. Safe to re-run (it overwrites by item_id).

    python seed_items.py

Prices are whole rupees (DynamoDB does not accept Python floats).
Put matching image files in static/images/. Missing images fall back to a placeholder.
Items marked (sample) are placeholders - edit the names, weights and prices freely.
"""
import os
import boto3

REGION = os.environ.get("AWS_REGION", "ap-southeast-2")
table = boto3.resource("dynamodb", region_name=REGION).Table("ItemsTable")

ITEMS = [
    # item_id, name, category, metal, weight_g, price, image
    ("kasu-double-layer", "Double Layer Kasu Mala", "kasu-mala", "22K Gold", 140, 160000, "kasu_double_layer.jpg"),
    ("kasu-round-coin", "Round Coin Kasu Mala", "kasu-mala", "24K Gold", 160, 250000, "kasu_round_coin.jpg"),
    ("kasu-heavy-antique", "Heavy Antique Kasu Mala", "kasu-mala", "22K Gold", 180, 280000, "kasu_heavy_antique.jpg"),
    ("kasu-designer", "Designer Kasu Mala", "kasu-mala", "24K Gold", 150, 230000, "kasu_designer.jpg"),  # (sample)

    ("temple-lakshmi-bridal", "Lakshmi Bridal Temple Necklace", "temple-jewelry", "18K Gold", 200, 350000, "temple_lakshmi_bridal.jpg"),
    ("temple-goddess-set", "Goddess Lakshmi Temple Set", "temple-jewelry", "18K Gold", 180, 320000, "temple_goddess_set.jpg"),
    ("temple-peacock-haram", "Peacock Temple Haram", "temple-jewelry", "22K Gold", 170, 300000, "temple_peacock_haram.jpg"),  # (sample)
    ("temple-ruby-choker", "Ruby Temple Choker", "temple-jewelry", "22K Gold", 90, 175000, "temple_ruby_choker.jpg"),  # (sample)

    ("jhumka-pearl-gold", "Pearl Gold Jhumkas", "jhumkas", "22K Gold", 90, 120000, "jhumka_pearl_gold.jpg"),
    ("jhumka-kundan", "Traditional Kundan Jhumkas", "jhumkas", "22K Gold", 85, 130000, "jhumka_kundan.jpg"),
    ("jhumka-antique-pearl", "Antique Pearl Jhumkas", "jhumkas", "22K Gold", 80, 115000, "jhumka_antique_pearl.jpg"),  # (sample)
    ("jhumka-ruby-drop", "Ruby Drop Jhumkas", "jhumkas", "18K Gold", 70, 95000, "jhumka_ruby_drop.jpg"),  # (sample)

    ("vanki-antique-emerald", "Antique Emerald Vanki", "vanki", "18K Gold", 130, 180000, "vanki_antique_emerald.jpg"),
    ("vanki-lakshmi-goddess", "Lakshmi Goddess Vanki", "vanki", "18K Gold", 125, 175000, "vanki_lakshmi_goddess.jpg"),
    ("vanki-peacock", "Peacock Design Vanki", "vanki", "18K Gold", 120, 165000, "vanki_peacock.jpg"),  # (sample)
    ("vanki-diamond-ruby", "Diamond Ruby Vanki", "vanki", "18K Gold", 110, 210000, "vanki_diamond_ruby.jpg"),  # (sample)
]


def main():
    with table.batch_writer() as batch:
        for item_id, name, category, metal, weight, price, image in ITEMS:
            batch.put_item(Item=dict(item_id=item_id, name=name, category=category,
                                     metal=metal, weight_g=weight, price=price, image=image))
    print(f"Loaded {len(ITEMS)} items into ItemsTable")


if __name__ == "__main__":
    main()

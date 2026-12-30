
import requests
import os
import re

BASE_URL = "https://drop.novaengel.com/api"
USER = os.environ["NOVA_USER"]
PASS = os.environ["NOVA_PASS"]

TIMEOUT = 30


def login():
    r = requests.post(
        f"{BASE_URL}/login",
        json={
            "user": USER,
            "password": PASS
        },
        timeout=TIMEOUT
    )

    r.raise_for_status()

    data = r.json()

    if not data.get("Token"):
        raise ValueError("Token Nova Engel absent de la réponse.")

    return data["Token"]


def get_stock(token):
    r = requests.get(
        f"{BASE_URL}/stock/update/{token}",
        timeout=TIMEOUT
    )

    r.raise_for_status()

    return {
    str(p["Id"]).strip().lstrip("'").strip(): int(p["Stock"])
    for p in r.json()
}


def numeric_order_number(name):
    number = re.sub(r"\D", "", str(name))

    if not number:
        raise ValueError("Référence de commande invalide.")

    return number[-15:]


def send_order_to_novaengel(order):

    token = login()
    stock = get_stock(token)

    line_items = order.get("line_items", [])

    if not line_items:
        raise ValueError("La commande ne contient aucun produit.")

    lines = []
    rejected_items = []

    for item in line_items:

        sku = str(item.get("sku") or "").strip().lstrip("'").strip()
        quantity = int(item.get("quantity", 0))

        if not sku or not sku.isdigit() or quantity <= 0:
            rejected_items.append(sku or "SKU absent")
            continue

        if sku not in stock:
            rejected_items.append(sku)
            continue

        if stock[sku] < quantity:
            rejected_items.append(sku)
            continue

        lines.append({
            "productId": int(sku),
            "units": quantity
        })

    if rejected_items:
        raise ValueError(
            f"Produits non envoyés : {', '.join(rejected_items)}"
        )

    if not lines:
        raise ValueError("Aucun produit valide à envoyer.")

    shipping = order.get("shipping_address")

    if not shipping:
        raise ValueError("Adresse de livraison absente.")

    payload = [{
        "orderNumber": numeric_order_number(order.get("name", "")),
        "lines": lines,
        "name": shipping.get("first_name") or "",
        "secondName": shipping.get("last_name") or "",
        "street": shipping.get("address1") or "",
        "city": shipping.get("city") or "",
        "postalCode": shipping.get("zip") or "",
        "country": shipping.get("country_code") or ""
    }]

    r = requests.post(
        f"{BASE_URL}/orders/sendv2/{token}",
        json=payload,
        timeout=TIMEOUT
    )

    r.raise_for_status()

    return r.json()

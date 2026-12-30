
import os
import re
import logging
import requests

BASE_URL = "https://drop.novaengel.com/api"

USER = os.environ["NOVA_USER"]
PASSWORD = os.environ["NOVA_PASS"]

TIMEOUT = 30


def login():
    """Connexion à l'API Nova Engel et récupération du token."""

    response = requests.post(
        f"{BASE_URL}/login",
        json={
            "user": USER,
            "password": PASSWORD
        },
        timeout=TIMEOUT
    )

    response.raise_for_status()

    data = response.json()
    token = data.get("Token") or data.get("token")

    if not token:
        raise ValueError("Token Nova Engel introuvable dans la réponse.")

    logging.info("Connexion Nova Engel réussie.")

    return token


def get_stock(token):
    """Récupération du stock Nova Engel : Id, Stock et Price."""

    response = requests.get(
        f"{BASE_URL}/stock/update/{token}",
        timeout=TIMEOUT
    )

    response.raise_for_status()

    products = response.json()

    stock = {}

    for product in products:
        product_id = product.get("Id")

        if product_id is None:
            continue

        stock[str(product_id).strip()] = {
            "stock": float(product.get("Stock", 0) or 0),
            "price": float(product.get("Price", 0) or 0)
        }

    logging.info(
        "Stock Nova Engel récupéré : %s produits.",
        len(stock)
    )

    return stock


def numeric_order_number(name):
    """Conserve uniquement les chiffres du numéro de commande."""

    number = re.sub(r"\D", "", str(name))

    if not number:
        raise ValueError("Numéro de commande Shopify invalide.")

    return number[-15:]


def send_order_to_novaengel(order):
    """Vérifie les produits et transmet uniquement les lignes admissibles."""

    try:
        logging.info(
            "Préparation de la commande %s",
            order.get("name")
        )

        # 1. Connexion Nova Engel
        token = login()

        # 2. Récupération du stock
        stock = get_stock(token)

        # 3. Vérification des produits Shopify
        lines = []
        ignored_products = []

        for item in order.get("line_items", []):

            sku = str(item.get("sku") or "").strip()
            quantity = int(item.get("quantity", 0) or 0)

            if not sku:
                ignored_products.append({
                    "sku": None,
                    "reason": "SKU absent"
                })
                continue

            if quantity <= 0:
                ignored_products.append({
                    "sku": sku,
                    "reason": "Quantité invalide"
                })
                continue

            product = stock.get(sku)

            if product is None:
                logging.warning(
                    "Produit ignoré : SKU=%s absent de Nova Engel.",
                    sku
                )

                ignored_products.append({
                    "sku": sku,
                    "reason": "Produit absent de Nova Engel"
                })
                continue

            available_stock = product["stock"]

            if available_stock < quantity:
                logging.warning(
                    "Produit ignoré : SKU=%s, stock=%s, demandé=%s.",
                    sku,
                    available_stock,
                    quantity
                )

                ignored_products.append({
                    "sku": sku,
                    "reason": "Stock insuffisant",
                    "available": available_stock,
                    "requested": quantity
                })
                continue

            lines.append({
                "productId": int(sku),
                "units": quantity
            })

            logging.info(
                "Produit accepté : SKU=%s, quantité=%s.",
                sku,
                quantity
            )

        # 4. Ne pas envoyer une commande vide
        if not lines:
            logging.warning(
                "Commande %s non envoyée : aucun produit admissible.",
                order.get("name")
            )

            return {
                "status": "no_eligible_products",
                "order": order.get("name"),
                "sent_products": 0,
                "ignored_products": ignored_products
            }

        # 5. Vérification de l'adresse de livraison
        shipping = order.get("shipping_address")

        if not shipping:
            raise ValueError(
                "Adresse de livraison absente de la commande Shopify."
            )

        # 6. Préparation du payload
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

        # 7. Envoi vers Nova Engel
        response = requests.post(
            f"{BASE_URL}/orders/sendv2/{token}",
            json=payload,
            timeout=TIMEOUT
        )

        response.raise_for_status()

        try:
            nova_response = response.json()
        except ValueError:
            nova_response = response.text

        logging.info(
            "Réponse Nova Engel pour %s : %s",
            order.get("name"),
            nova_response
        )

        return {
            "status": "sent",
            "order": order.get("name"),
            "sent_products": len(lines),
            "ignored_products": ignored_products,
            "nova_response": nova_response
        }

    except requests.exceptions.RequestException:
        logging.exception(
            "Erreur de communication avec Nova Engel."
        )
        raise

    except Exception:
        logging.exception(
            "Erreur pendant le traitement de la commande %s.",
            order.get("name")
        )
        raise


import requests
import os
import re
import json
import logging

BASE_URL = "https://drop.novaengel.com/api"

USER = os.environ.get("NOVA_USER")
PASS = os.environ.get("NOVA_PASS")

TIMEOUT = 30

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# ==========================================
# NORMALISATION DES REFERENCES
# ==========================================

def normalize_sku(value):
    """
    Supprime les espaces et les apostrophes
    placées au début ou à la fin d'une référence.
    """
    return str(value or "").strip().strip("'").strip()


# ==========================================
# CORRESPONDANCE SKU SHOPIFY / NOVA ENGEL
# ==========================================

def get_sku_mapping():
    """
    NOVA_SKU_MAP doit être une variable Render
    contenant un JSON de correspondance.

    Exemple :
    {
        "LENS-PROTECT-2YR": "12345",
        "CASE-LEATHER-PREM": "67890"
    }
    """
    raw_mapping = os.environ.get("NOVA_SKU_MAP", "{}")

    try:
        mapping = json.loads(raw_mapping)
    except json.JSONDecodeError:
        raise ValueError("La variable NOVA_SKU_MAP contient un JSON invalide.")

    if not isinstance(mapping, dict):
        raise ValueError("NOVA_SKU_MAP doit être un objet JSON.")

    return {
        normalize_sku(key): normalize_sku(value)
        for key, value in mapping.items()
    }


# ==========================================
# CONNEXION NOVA ENGEL
# ==========================================

def login():

    if not USER or not PASS:
        raise ValueError(
            "Variables NOVA_USER ou NOVA_PASS manquantes sur Render."
        )

    response = requests.post(
        f"{BASE_URL}/login",
        json={
            "user": USER,
            "password": PASS
        },
        timeout=TIMEOUT
    )

    response.raise_for_status()

    data = response.json()
    token = data.get("Token") or data.get("token")

    if not token:
        raise ValueError("Token Nova Engel absent de la réponse.")

    logger.info("Connexion à Nova Engel réussie.")

    return token


# ==========================================
# RECUPERATION DU STOCK
# ==========================================

def get_stock(token):

    response = requests.get(
        f"{BASE_URL}/stock/update/{token}",
        timeout=TIMEOUT
    )

    response.raise_for_status()

    products = response.json()

    if not isinstance(products, list):
        raise ValueError("Format de stock Nova Engel inattendu.")

    stock = {}

    for product in products:

        product_id = normalize_sku(product.get("Id"))

        if not product_id:
            continue

        try:
            quantity = int(float(product.get("Stock", 0)))
        except (ValueError, TypeError):
            logger.warning(
                "Stock invalide pour le produit %s",
                product_id
            )
            continue

        stock[product_id] = quantity

    logger.info(
        "Stock Nova Engel récupéré : %s références",
        len(stock)
    )

    return stock


# ==========================================
# NUMERO DE COMMANDE
# ==========================================

def numeric_order_number(name):

    number = re.sub(r"\D", "", str(name))

    if not number:
        raise ValueError(
            f"Référence de commande invalide : {name}"
        )

    return number[-15:]


# ==========================================
# ENVOI DE COMMANDE
# ==========================================

def send_order_to_novaengel(order):

    if not isinstance(order, dict):
        raise ValueError("Données de commande invalides.")

    order_name = order.get("name") or "Commande inconnue"

    logger.info("Préparation de la commande %s", order_name)

    # Connexion API
    token = login()

    # Récupération stock
    stock = get_stock(token)

    # Correspondance des SKU
    sku_mapping = get_sku_mapping()

    line_items = order.get("line_items", [])

    if not line_items:
        raise ValueError("La commande ne contient aucun produit.")

    lines = []
    rejected_items = []

    # Vérification des produits
    for item in line_items:

        shopify_sku = normalize_sku(item.get("sku"))

        try:
            quantity = int(item.get("quantity", 0))
        except (ValueError, TypeError):
            quantity = 0

        if not shopify_sku:
            rejected_items.append("SKU absent")
            continue

        if quantity <= 0:
            rejected_items.append(
                f"{shopify_sku} : quantité invalide"
            )
            continue

        # Recherche d'un identifiant Nova Engel
        nova_id = sku_mapping.get(shopify_sku, shopify_sku)

        if not nova_id.isdigit():
            rejected_items.append(
                f"{shopify_sku} : identifiant Nova Engel "
                "non configuré ou non numérique"
            )
            continue

        if nova_id not in stock:
            rejected_items.append(
                f"{shopify_sku} : ID {nova_id} absent du stock Nova Engel"
            )
            continue

        available = stock[nova_id]

        if available < quantity:
            rejected_items.append(
                f"{shopify_sku} : stock insuffisant "
                f"(disponible={available}, demandé={quantity})"
            )
            continue

        lines.append({
            "productId": int(nova_id),
            "units": quantity
        })

        logger.info(
            "Produit accepté : Shopify SKU=%s, Nova ID=%s, quantité=%s",
            shopify_sku,
            nova_id,
            quantity
        )

    # Ne jamais envoyer une commande partielle
    if rejected_items:

        message = "Produits non envoyés : " + " | ".join(rejected_items)

        logger.error(
            "Commande %s rejetée : %s",
            order_name,
            message
        )

        raise ValueError(message)

    if not lines:
        raise ValueError("Aucun produit valide à envoyer.")

    # ======================================
    # ADRESSE DE LIVRAISON
    # ======================================

    shipping = order.get("shipping_address")

    if not shipping:
        shipping = order.get("billing_address")

    if not shipping:
        raise ValueError("Adresse de livraison et adresse de facturation absentes.")

    first_name = shipping.get("first_name") or ""
    last_name = shipping.get("last_name") or ""
    address = shipping.get("address1") or ""
    city = shipping.get("city") or ""
    postal_code = shipping.get("zip") or ""
    country = shipping.get("country_code") or ""

    if not address or not city:
        raise ValueError(
            "Adresse de livraison incomplète : rue ou ville absente."
        )

    # ======================================
    # PAYLOAD NOVA ENGEL
    # ======================================

    payload = [{
        "orderNumber": numeric_order_number(order_name),
        "lines": lines,
        "name": first_name,
        "secondName": last_name,
        "street": address,
        "city": city,
        "postalCode": postal_code,
        "country": country
    }]

    logger.info(
        "Envoi de la commande %s vers Nova Engel : %s produits",
        order_name,
        len(lines)
    )

    # ======================================
    # ENVOI API
    # ======================================

    response = requests.post(
        f"{BASE_URL}/orders/sendv2/{token}",
        json=payload,
        timeout=TIMEOUT
    )

    response.raise_for_status()

    try:
        result = response.json()
    except ValueError:
        result = {
            "http_status": response.status_code,
            "response": response.text
        }

    logger.info(
        "Réponse Nova Engel pour %s : %s",
        order_name,
        result
    )

    return result

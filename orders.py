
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
    Normalise une référence Shopify ou Nova Engel.
    Supprime les espaces et les apostrophes aux extrémités.
    """
    return str(value or "").strip().strip("'").strip()


# ==========================================
# MAPPING SHOPIFY / NOVA ENGEL
# ==========================================

def get_sku_mapping():
    """
    Variable Render NOVA_SKU_MAP :

    Exemple :
    {
        "LENS-PROTECT-2YR": "REFERENCE_NOVA",
        "CASE-LEATHER-PREM": "REFERENCE_NOVA"
    }

    La valeur correspond à la Reference Nova Engel.
    Le code retrouvera ensuite le véritable Id.
    """

    raw_mapping = os.environ.get("NOVA_SKU_MAP", "{}")

    try:
        mapping = json.loads(raw_mapping)
    except json.JSONDecodeError:
        raise ValueError(
            "La variable NOVA_SKU_MAP contient un JSON invalide."
        )

    if not isinstance(mapping, dict):
        raise ValueError(
            "NOVA_SKU_MAP doit être un objet JSON."
        )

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
        raise ValueError(
            "Token Nova Engel absent de la réponse."
        )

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
        raise ValueError(
            "Format de stock Nova Engel inattendu."
        )

    products_by_id = {}
    products_by_reference = {}

    for product in products:

        if not isinstance(product, dict):
            continue

        product_id = normalize_sku(product.get("Id"))
        reference = normalize_sku(product.get("Reference"))

        try:
            stock_quantity = int(
                float(product.get("Stock", 0))
            )
        except (ValueError, TypeError):
            logger.warning(
                "Stock invalide pour le produit ID=%s",
                product_id
            )
            continue

        if not product_id:
            continue

        product_data = {
            "id": product_id,
            "reference": reference,
            "stock": stock_quantity
        }

        products_by_id[product_id] = product_data

        if reference:
            products_by_reference[reference] = product_data

    logger.info(
        "Stock Nova Engel récupéré : %s produits.",
        len(products_by_id)
    )

    logger.info(
        "Produits avec Reference disponible dans l'API : %s.",
        len(products_by_reference)
    )

    if products:
        logger.info(
            "Champs disponibles dans un produit API : %s",
            list(products[0].keys())
        )

    return {
        "by_id": products_by_id,
        "by_reference": products_by_reference
    }


# ==========================================
# RECHERCHE D'UN PRODUIT NOVA ENGEL
# ==========================================

def find_nova_product(shopify_sku, stock, sku_mapping):

    # Référence éventuellement définie manuellement
    search_value = sku_mapping.get(
        shopify_sku,
        shopify_sku
    )

    search_value = normalize_sku(search_value)

    if not search_value:
        return None

    # 1. Recherche par Reference Nova Engel
    product = stock["by_reference"].get(search_value)

    if product:
        return product

    # 2. Recherche directe par Id Nova Engel
    product = stock["by_id"].get(search_value)

    if product:
        return product

    return None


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
        raise ValueError(
            "Données de commande invalides."
        )

    order_name = order.get("name") or "Commande inconnue"

    logger.info(
        "Préparation de la commande %s",
        order_name
    )

    # Connexion
    token = login()

    # Récupération du stock
    stock = get_stock(token)

    # Correspondance des SKU
    sku_mapping = get_sku_mapping()

    line_items = order.get("line_items", [])

    if not line_items:
        raise ValueError(
            "La commande ne contient aucun produit."
        )

    products_to_send = {}
    rejected_items = []

    # ======================================
    # RECHERCHE ET VALIDATION DES PRODUITS
    # ======================================

    for item in line_items:

        shopify_sku = normalize_sku(
            item.get("sku")
        )

        try:
            quantity = int(item.get("quantity", 0))
        except (ValueError, TypeError):
            quantity = 0

        if not shopify_sku:
            rejected_items.append(
                "SKU absent"
            )
            continue

        if quantity <= 0:
            rejected_items.append(
                f"{shopify_sku} : quantité invalide"
            )
            continue

        product = find_nova_product(
            shopify_sku,
            stock,
            sku_mapping
        )

        if not product:

            rejected_items.append(
                f"{shopify_sku} : produit introuvable "
                "dans le stock Nova Engel. Vérifier Reference et Id."
            )

            continue

        nova_id = product["id"]
        available = product["stock"]

        # Regroupement des lignes ayant le même produit
        if nova_id not in products_to_send:

            products_to_send[nova_id] = {
                "quantity": 0,
                "available": available,
                "references": []
            }

        products_to_send[nova_id]["quantity"] += quantity

        products_to_send[nova_id]["references"].append(
            shopify_sku
        )

        logger.info(
            "Produit identifié : Shopify SKU=%s, "
            "Nova Reference=%s, Nova ID=%s",
            shopify_sku,
            product["reference"],
            nova_id
        )

    # ======================================
    # VERIFICATION DU STOCK TOTAL
    # ======================================

    lines = []

    for nova_id, product_data in products_to_send.items():

        quantity = product_data["quantity"]
        available = product_data["available"]

        if available < quantity:

            references = ", ".join(
                product_data["references"]
            )

            rejected_items.append(
                f"{references} : stock insuffisant "
                f"(disponible={available}, demandé={quantity})"
            )

            continue

        lines.append({
            "productId": int(nova_id),
            "units": quantity
        })

    # Aucune commande partielle
    if rejected_items:

        message = (
            "Produits non envoyés : "
            + " | ".join(rejected_items)
        )

        logger.error(
            "Commande %s rejetée : %s",
            order_name,
            message
        )

        raise ValueError(message)

    if not lines:
        raise ValueError(
            "Aucun produit valide à envoyer."
        )

    # ======================================
    # ADRESSE DE LIVRAISON
    # ======================================

    shipping = (
        order.get("shipping_address")
        or order.get("billing_address")
    )

    if not shipping:
        raise ValueError(
            "Adresse de livraison et de facturation absentes."
        )

    first_name = shipping.get("first_name") or ""
    last_name = shipping.get("last_name") or ""
    address = shipping.get("address1") or ""
    city = shipping.get("city") or ""
    postal_code = shipping.get("zip") or ""
    country = shipping.get("country_code") or ""

    if not address or not city:
        raise ValueError(
            "Adresse incomplète : rue ou ville absente."
        )

    # ======================================
    # PREPARATION DU PAYLOAD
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
        "Transmission de la commande %s : %s produits.",
        order_name,
        len(lines)
    )

    # ======================================
    # ENVOI VERS NOVA ENGEL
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

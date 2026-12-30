
import requests
import os
import re
import csv
import json
import logging

BASE_URL = "https://drop.novaengel.com/api"
TIMEOUT = 30

USER = os.environ.get("NOVA_USER")
PASS = os.environ.get("NOVA_PASS")

CSV_FILE = os.environ.get(
    "NOVA_PRODUCTS_CSV",
    os.path.join(os.path.dirname(__file__), "nova_products.csv")
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# ==========================================
# NORMALISATION
# ==========================================

def normalize_sku(value):
    return str(value or "").strip().strip("'").strip()


# ==========================================
# MAPPING MANUEL SHOPIFY -> NOVA ID
# ==========================================

def get_sku_mapping():
    """
    NOVA_SKU_MAP contient les correspondances manuelles
    des SKU Shopify vers les ID numériques Nova Engel.

    Exemple :
    {
        "LENS-PROTECT-2YR": "123456",
        "CASE-LEATHER-PREM": "789012"
    }
    """

    raw = os.environ.get("NOVA_SKU_MAP", "{}")

    try:
        mapping = json.loads(raw)
    except json.JSONDecodeError:
        raise ValueError("NOVA_SKU_MAP contient un JSON invalide.")

    if not isinstance(mapping, dict):
        raise ValueError("NOVA_SKU_MAP doit être un objet JSON.")

    return {
        normalize_sku(key): normalize_sku(value)
        for key, value in mapping.items()
    }


# ==========================================
# LECTURE EXPORT CSV NOVA ENGEL
# ==========================================

def get_products_mapping():
    """
    Construit la correspondance :
    Reference Nova Engel -> Id Nova Engel

    Le fichier CSV doit être placé à côté de orders.py.
    """

    mapping = {}

    if not os.path.isfile(CSV_FILE):
        logger.warning(
            "Export Nova Engel introuvable : %s. "
            "Seuls les ID directs et mappings manuels seront utilisables.",
            CSV_FILE
        )
        return mapping

    try:
        with open(
            CSV_FILE,
            mode="r",
            encoding="cp1252",
            errors="replace",
            newline=""
        ) as file:

            reader = csv.DictReader(file)

            required_columns = {"Reference", "Id"}

            if not required_columns.issubset(
                set(reader.fieldnames or [])
            ):
                raise ValueError(
                    "Le CSV doit contenir les colonnes Reference et Id."
                )

            for row in reader:

                reference = normalize_sku(row.get("Reference"))
                product_id = normalize_sku(row.get("Id"))

                if not reference or not product_id:
                    continue

                if not product_id.isdigit():
                    continue

                if reference in mapping and mapping[reference] != product_id:
                    logger.warning(
                        "Reference dupliquée dans le CSV : %s",
                        reference
                    )
                    continue

                mapping[reference] = product_id

    except (OSError, csv.Error) as error:
        raise ValueError(
            f"Impossible de lire le CSV Nova Engel : {error}"
        )

    logger.info(
        "Correspondances CSV Nova Engel chargées : %s",
        len(mapping)
    )

    return mapping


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

    logger.info("Connexion Nova Engel réussie.")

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

    stock = {}

    for product in products:

        if not isinstance(product, dict):
            continue

        product_id = normalize_sku(product.get("Id"))

        if not product_id:
            continue

        try:
            quantity = int(float(product.get("Stock", 0)))
        except (ValueError, TypeError):
            logger.warning(
                "Stock invalide pour ID Nova Engel %s",
                product_id
            )
            continue

        stock[product_id] = max(0, quantity)

    logger.info(
        "Stock Nova Engel récupéré : %s produits.",
        len(stock)
    )

    return stock


# ==========================================
# RECHERCHE ID NOVA ENGEL
# ==========================================

def find_nova_id(shopify_sku, stock, csv_mapping, manual_mapping):

    # 1. SKU identique à un ID Nova Engel
    if shopify_sku in stock:
        return shopify_sku

    # 2. Correspondance manuelle Shopify -> ID Nova Engel
    manual_id = manual_mapping.get(shopify_sku)

    if manual_id and manual_id.isdigit():
        return manual_id

    # 3. SKU Shopify identique à la Reference du CSV
    csv_id = csv_mapping.get(shopify_sku)

    if csv_id:
        return csv_id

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
        raise ValueError("Données de commande invalides.")

    order_name = order.get("name") or "Commande inconnue"

    logger.info(
        "Préparation de la commande %s",
        order_name
    )

    # Connexion API
    token = login()

    # Récupération du stock
    stock = get_stock(token)

    # Correspondances
    csv_mapping = get_products_mapping()
    manual_mapping = get_sku_mapping()

    line_items = order.get("line_items", [])

    if not line_items:
        raise ValueError(
            "La commande ne contient aucun produit."
        )

    products = {}
    ignored = []

    # ======================================
    # RECHERCHE DES PRODUITS
    # ======================================

    for item in line_items:

        shopify_sku = normalize_sku(item.get("sku"))

        try:
            quantity = int(item.get("quantity", 0))
        except (ValueError, TypeError):
            quantity = 0

        if not shopify_sku:
            ignored.append("Produit sans SKU")
            logger.warning("Produit ignoré : SKU absent.")
            continue

        if quantity <= 0:
            ignored.append(shopify_sku)
            logger.warning(
                "Produit ignoré : %s, quantité invalide.",
                shopify_sku
            )
            continue

        nova_id = find_nova_id(
            shopify_sku,
            stock,
            csv_mapping,
            manual_mapping
        )

        if not nova_id:
            ignored.append(shopify_sku)
            logger.warning(
                "Produit ignoré : %s absent de Nova Engel.",
                shopify_sku
            )
            continue

        # Vérification présence dans l'API de stock
        if nova_id not in stock:
            ignored.append(shopify_sku)
            logger.warning(
                "Produit ignoré : SKU=%s, ID Nova=%s absent de l'API.",
                shopify_sku,
                nova_id
            )
            continue

        # Regroupement des lignes du même produit
        if nova_id not in products:

            products[nova_id] = {
                "quantity": 0,
                "references": []
            }

        products[nova_id]["quantity"] += quantity

        products[nova_id]["references"].append(
            shopify_sku
        )

    # ======================================
    # VERIFICATION DU STOCK
    # ======================================

    lines = []

    for nova_id, product in products.items():

        requested = product["quantity"]
        available = stock[nova_id]

        references = ", ".join(product["references"])

        # Stock nul ou insuffisant : ignorer le produit
        if available < requested:

            ignored.append(references)

            logger.warning(
                "Produit ignoré : SKU=%s, Nova ID=%s, "
                "stock disponible=%s, demandé=%s.",
                references,
                nova_id,
                available,
                requested
            )

            continue

        lines.append({
            "productId": int(nova_id),
            "units": requested
        })

        logger.info(
            "Produit accepté : SKU=%s, Nova ID=%s, "
            "stock=%s, quantité=%s.",
            references,
            nova_id,
            available,
            requested
        )

    # ======================================
    # AUCUN PRODUIT A ENVOYER
    # ======================================

    if not lines:

        logger.warning(
            "Commande %s non envoyée : aucun produit admissible.",
            order_name
        )

        return {
            "status": "no_eligible_products",
            "order": order_name,
            "sent_products": 0,
            "ignored_products": ignored
        }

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
        "Transmission de la commande %s : %s produits acceptés, "
        "%s produits ignorés.",
        order_name,
        len(lines),
        len(ignored)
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

    return {
        "status": "sent",
        "order": order_name,
        "sent_products": len(lines),
        "ignored_products": ignored,
        "nova_response": result
    }


from flask import Flask, jsonify, request
import logging
import os
from orders import send_order_to_novaengel

app = Flask(__name__)

# Configuration des logs
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)


# ==========================================
# PAGE PRINCIPALE
# ==========================================

@app.route("/", methods=["GET"])
def home():
    return """
    <html>
    <head>
        <meta charset="UTF-8">
        <title>Nova Engel Connector</title>
    </head>
    <body>
        <h2>Nova Engel Connector READY</h2>
        <p>Le serveur fonctionne correctement.</p>
    </body>
    </html>
    """


# ==========================================
# PAGE APPLICATION SHOPIFY
# ==========================================

@app.route("/admin-button", methods=["GET", "HEAD"])
def admin_button():

    logging.info("Ouverture de Sync Nova Engel depuis Shopify")

    return """
    <!DOCTYPE html>
    <html lang="fr">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Sync Nova Engel</title>
        <style>
            body {
                font-family: Arial, sans-serif;
                background: #f6f6f7;
                margin: 0;
                padding: 30px;
                color: #202223;
            }
            .container {
                max-width: 700px;
                margin: 40px auto;
                background: white;
                padding: 30px;
                border-radius: 10px;
                box-shadow: 0 2px 8px rgba(0,0,0,0.08);
            }
            h2 { margin-top: 0; }
            .status {
                background: #e3f1e8;
                color: #176b36;
                padding: 15px;
                border-radius: 6px;
                margin-top: 20px;
            }
        </style>
    </head>
    <body>
        <div class="container">
            <h2>Sync Nova Engel</h2>
            <p>Bienvenue dans votre application de synchronisation Nova Engel.</p>
            <div class="status">
                <strong>Connexion au serveur réussie.</strong>
                <p>Nova Engel Connector fonctionne correctement.</p>
            </div>
        </div>
    </body>
    </html>
    """


# ==========================================
# RÉCEPTION DES COMMANDES SHOPIFY
# ==========================================

@app.route("/shopify/order-created", methods=["POST"])
def shopify_order_created():

    logging.info("Webhook Shopify reçu")

    # Vérifier le format JSON
    if not request.is_json:
        logging.error("Webhook refusé : contenu non JSON")
        return jsonify({
            "status": "error",
            "message": "Le contenu doit être au format JSON."
        }), 400

    order = request.get_json(silent=True)

    if not isinstance(order, dict):
        logging.error("Webhook refusé : données JSON invalides")
        return jsonify({
            "status": "error",
            "message": "Données de commande invalides."
        }), 400

    order_reference = order.get("name", "Sans référence")

    logging.info("Commande Shopify reçue : %s", order_reference)

    # Vérification minimale des données nécessaires
    if not order.get("line_items"):
        logging.error("Commande %s sans produits", order_reference)
        return jsonify({
            "status": "error",
            "message": "La commande ne contient aucun produit."
        }), 400

    try:
        logging.info(
            "Début de transmission vers Nova Engel : %s",
            order_reference
        )

        result = send_order_to_novaengel(order)

        logging.info(
            "Réponse Nova Engel pour %s : %s",
            order_reference,
            result
        )

        return jsonify({
            "status": "ok",
            "order": order_reference,
            "result": result
        }), 200

    except Exception:
        logging.exception(
            "Échec de transmission vers Nova Engel pour %s",
            order_reference
        )

        return jsonify({
            "status": "error",
            "message": "Erreur lors du traitement de la commande."
        }), 500


# ==========================================
# DÉMARRAGE DU SERVEUR
# ==========================================

if __name__ == "__main__":

    port = int(os.environ.get("PORT", 8080))

    app.run(
        host="0.0.0.0",
        port=port
    )

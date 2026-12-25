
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

            h2 {
                margin-top: 0;
            }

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

    order = request.get_json(silent=True)

    if not order:
        logging.error("Invalid Shopify payload")

        return jsonify({
            "status": "error",
            "message": "Invalid Shopify payload"
        }), 400

    logging.info(
        "Commande Shopify reçue : %s",
        order.get("name", "Sans référence")
    )

    try:

        result = send_order_to_novaengel(order)

        logging.info("Résultat Nova Engel : %s", result)

        return jsonify({
            "status": "ok",
            "result": result
        }), 200

    except Exception:

        logging.exception("Erreur lors de l'envoi vers Nova Engel")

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

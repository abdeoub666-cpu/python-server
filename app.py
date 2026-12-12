
from flask import Flask
import os

app = Flask(__name__)

@app.route("/")
def home():
    return "Python Server is Running Successfully!"

@app.route("/status")
def status():
    return {
        "status": "online",
        "server": "Python"
    }

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

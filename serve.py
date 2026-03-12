from waitress import serve
from app import app

if __name__ == '__main__':
    print("Swarga Server running on port 5010...")
    serve(
        app,
        host='0.0.0.0',
        port=5010,
        threads=16,
        connection_limit=1000,
        channel_timeout=30
    )
from app import app
from models import db, Kategori

def init_swarga_db():
    with app.app_context():
        # Create all tables based on SQLAlchemy models
        db.create_all()
        
        # Seed categories if empty
        if Kategori.query.count() == 0:
            seed = [
                ('Hukum', 'hukum'),
                ('Kesehatan', 'kesehatan'),
                ('Pendidikan', 'pendidikan'),
                ('Transportasi', 'transportasi'),
                ('Lingkungan', 'lingkungan'),
                ('Lainnya', 'lainnya'),
            ]
            for nama, slug in seed:
                db.session.add(Kategori(nama=nama, slug=slug))
            db.session.commit()
            print("✅ Kategori seeded!")

        print("✅ Database SQLAlchemy siap tempur!")

if __name__ == '__main__':
    init_swarga_db()

if __name__ == '__main__':
    init_swarga_db()

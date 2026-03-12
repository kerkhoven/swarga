from app import app
from models import db, Instansi, LaporanUmum, LaporanLike, Review, Kategori
from sqlalchemy import func, desc, or_, and_

with app.app_context():
    try:
        print("Testing DB connection...")
        print(f"Instansi count: {Instansi.query.count()}")
        print(f"Laporan count: {LaporanUmum.query.count()}")
        print(f"Kategori count: {Kategori.query.count()}")
        
        # Test complex query from index()
        avg_formula = (Review.skor_pelayanan + Review.skor_fasilitas + Review.skor_kebersihan + func.coalesce(Review.skor_informasi, Review.skor_pelayanan)) / 4.0
        rating_summary_row = db.session.query(func.count(Review.id).label('total_rev'), func.avg(avg_formula).label('avg_total')).first()
        print(f"Rating Summary: {rating_summary_row.total_rev}, {rating_summary_row.avg_total}")
        
        print("Diagnostic SUCCESS: Queries ran without error.")
    except Exception as e:
        print(f"Diagnostic FAILED: {str(e)}")
        import traceback
        traceback.print_exc()

from flask import Flask, render_template, request, jsonify, session, redirect, url_for, flash
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.exceptions import RequestEntityTooLarge
import os
import time
import re
import json
import uuid
from models import db, User, Kategori, Instansi, Review, LaporanUmum, LaporanLike, LaporanComment, InstansiAlias
from sqlalchemy import func, or_, and_, desc
from PIL import Image as PILImage
import io

app = Flask(__name__)

import urllib.parse
import urllib.request
import urllib.error
@app.template_filter('urlencode')
def urlencode_filter(s):
    if s is None:
        return ''
    return urllib.parse.quote_plus(str(s))

@app.template_filter('fmt_dt')
def fmt_dt_filter(value, fmt='%Y-%m-%d %H:%M'):
    if value is None:
        return ''
    try:
        if hasattr(value, 'strftime'):
            return value.strftime(fmt)
    except Exception:
        return str(value)
    return str(value)

@app.template_filter('time_ago')
def time_ago_filter(value):
    if value is None:
        return ''
    try:
        from datetime import datetime
        now = datetime.utcnow()
        dt = value
        if hasattr(dt, 'tzinfo') and dt.tzinfo is not None:
            dt = dt.replace(tzinfo=None)
        delta = now - dt
        seconds = int(delta.total_seconds())
        if seconds < 0:
            seconds = 0
        minute = 60
        hour = 60 * minute
        day = 24 * hour
        week = 7 * day
        month = 30 * day
        year = 365 * day
        if seconds < 45:
            return 'baru saja'
        if seconds < 90:
            return '1 menit yang lalu'
        if seconds < 45 * minute:
            return f'{seconds // minute} menit yang lalu'
        if seconds < 90 * minute:
            return '1 jam yang lalu'
        if seconds < 22 * hour:
            return f'{seconds // hour} jam yang lalu'
        if seconds < 36 * hour:
            return '1 hari yang lalu'
        if seconds < 25 * day:
            return f'{seconds // day} hari yang lalu'
        if seconds < 45 * day:
            return '1 bulan yang lalu'
        if seconds < 345 * day:
            return f'{seconds // month} bulan yang lalu'
        if seconds < 545 * day:
            return '1 tahun yang lalu'
        return f'{seconds // year} tahun yang lalu'
    except Exception:
        return str(value)

# --- CONFIGURATION ---
app.secret_key = os.environ.get('SWARGA_SECRET_KEY', 'bekasi_berbenah_2026_kece')
UPLOAD_FOLDER = 'static/uploads'
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = int(os.environ.get('SWARGA_MAX_UPLOAD_BYTES', str(6 * 1024 * 1024)))
app.config['TEMPLATES_AUTO_RELOAD'] = True
app.jinja_env.auto_reload = True

# Database Configuration (PostgreSQL supported)
# Contoh: postgresql://user:password@localhost/swarga
default_db_url = 'sqlite:///' + os.path.join(os.path.abspath(os.path.dirname(__file__)), 'swarga.db')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', default_db_url)
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db.init_app(app)

if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

def _ensure_sqlite_schema():
    uri = app.config.get('SQLALCHEMY_DATABASE_URI') or ''
    if not uri.startswith('sqlite:///'):
        return
    import sqlite3
    path = uri[len('sqlite:///'):]
    if path.startswith('/') and len(path) > 2 and path[2] == ':':
        path = path[1:]
    conn = sqlite3.connect(path)
    cur = conn.cursor()
    try:
        cols = [row[1] for row in cur.execute("PRAGMA table_info(t_laporan_umum)").fetchall()]
        if 'visibility' not in cols:
            cur.execute("ALTER TABLE t_laporan_umum ADD COLUMN visibility TEXT DEFAULT 'public'")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS t_laporan_comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                laporan_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                komentar TEXT NOT NULL,
                is_anonymous INTEGER DEFAULT 0,
                waktu DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(laporan_id) REFERENCES t_laporan_umum(id),
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        """)
        com_cols = [row[1] for row in cur.execute("PRAGMA table_info(t_laporan_comments)").fetchall()]
        if 'is_anonymous' not in com_cols:
            cur.execute("ALTER TABLE t_laporan_comments ADD COLUMN is_anonymous INTEGER DEFAULT 0")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_laporan_comments_laporan_time ON t_laporan_comments(laporan_id, waktu)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_laporan_comments_user_time ON t_laporan_comments(user_id, waktu)")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS t_geo_cache (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lat_round REAL NOT NULL,
                lng_round REAL NOT NULL,
                kecamatan TEXT,
                kelurahan TEXT,
                address TEXT,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_geo_cache_latlng ON t_geo_cache(lat_round, lng_round)")
        conn.commit()
    finally:
        conn.close()

with app.app_context():
    db.create_all()
    _ensure_sqlite_schema()

@app.errorhandler(RequestEntityTooLarge)
def _handle_file_too_large(e):
    if request.path == '/submit_laporan':
        return jsonify({"status": "error", "message": "Ukuran foto terlalu besar."}), 413
    return jsonify({"error": "payload_too_large"}), 413

def _allowed_image(filename):
    ext = (filename.rsplit('.', 1)[-1] if '.' in filename else '').lower()
    return ext in {'jpg', 'jpeg', 'png', 'webp'}

def _compress_image(file, target_size_kb=800):
    img = PILImage.open(file)
    if img.mode != 'RGB':
        img = img.convert('RGB')
    
    # Resize if too large
    max_dim = 1600
    if img.width > max_dim or img.height > max_dim:
        img.thumbnail((max_dim, max_dim), PILImage.LANCZOS)
    
    output = io.BytesIO()
    quality = 85
    img.save(output, format='JPEG', quality=quality, optimize=True)
    
    # Iteratively reduce quality if still too large
    while output.tell() > target_size_kb * 1024 and quality > 20:
        quality -= 5
        output = io.BytesIO()
        img.save(output, format='JPEG', quality=quality, optimize=True)
    
    output.seek(0)
    return output

_KAT_ORDER = ['hukum', 'kesehatan', 'pendidikan', 'transportasi', 'lingkungan', 'lainnya']

def _get_kategori():
    return Kategori.query.all() # Simple for now, order is handled by _KAT_ORDER in template if needed

def _slug_to_kategori_text(slug):
    m = {
        'hukum': 'Hukum',
        'kesehatan': 'Kesehatan',
        'pendidikan': 'Pendidikan',
        'transportasi': 'Transportasi',
        'lingkungan': 'Lingkungan',
        'lainnya': 'Lainnya',
    }
    return m.get((slug or '').lower())

def _level_for_laporan_count(cnt):
    cnt = int(cnt or 0)
    if cnt <= 5:
        return 'Pendatang Baru'
    if cnt <= 20:
        return 'Warga Asli'
    if cnt <= 50:
        return 'Jagoan Komplek'
    if cnt <= 150:
        return 'Lurah Digital'
    if cnt <= 300:
        return 'Camat Online'
    if cnt <= 500:
        return 'Penguasa Kalimalang'
    return 'Jawara Bekasi'

def _redirect_back(default_endpoint='index', **kwargs):
    ref = request.referrer
    if ref:
        return redirect(ref)
    return redirect(url_for(default_endpoint, **kwargs))

def _is_admin():
    return session.get('role') == 'admin'

def _laporan_visibility_enabled():
    return os.environ.get('SWARGA_ENABLE_LAPORAN_VISIBILITY', '0') == '1'

def _server_reverse_geocode_enabled():
    return os.environ.get('SWARGA_ENABLE_SERVER_REVERSE_GEOCODE', '1') == '1'

def _reverse_geocode_nominatim(lat, lng):
    try:
        url = f"https://nominatim.openstreetmap.org/reverse?format=jsonv2&lat={lat}&lon={lng}"
        req = urllib.request.Request(url)
        req.add_header("User-Agent", "swarga/1.0")
        with urllib.request.urlopen(req, timeout=6) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
        data = json.loads(raw or "{}")
        addr = data.get("address") or {}
        kec = addr.get("city_district") or addr.get("district") or addr.get("county") or ""
        kel = addr.get("suburb") or addr.get("village") or addr.get("hamlet") or addr.get("neighbourhood") or ""
        display = data.get("display_name") or ""
        return {"kecamatan": kec, "kelurahan": kel, "address": display}
    except Exception:
        return None

def _geo_cache_get(lat, lng):
    try:
        lat_r = round(float(lat), 4)
        lng_r = round(float(lng), 4)
    except Exception:
        return None
    try:
        row = db.session.execute(
            db.text("SELECT kecamatan, kelurahan, address FROM t_geo_cache WHERE lat_round=:la AND lng_round=:lo LIMIT 1"),
            {"la": lat_r, "lo": lng_r},
        ).fetchone()
        if not row:
            return None
        return {"kecamatan": row[0] or "", "kelurahan": row[1] or "", "address": row[2] or ""}
    except Exception:
        return None

def _geo_cache_put(lat, lng, kecamatan, kelurahan, address):
    try:
        lat_r = round(float(lat), 4)
        lng_r = round(float(lng), 4)
    except Exception:
        return
    try:
        db.session.execute(
            db.text(
                "INSERT OR REPLACE INTO t_geo_cache(lat_round, lng_round, kecamatan, kelurahan, address, updated_at) VALUES (:la,:lo,:kec,:kel,:ad,CURRENT_TIMESTAMP)"
            ),
            {"la": lat_r, "lo": lng_r, "kec": kecamatan or "", "kel": kelurahan or "", "ad": address or ""},
        )
        db.session.commit()
    except Exception:
        db.session.rollback()

# --- 1. HOME (INDEX GUEST & USER) ---
@app.route('/')
def index():
    try:
        query = request.args.get('q')
        kat = request.args.get('kat')
        kec = request.args.get('kec')
        kel = request.args.get('kel')
        isu = request.args.get('isu')
        try:
            lp = int(request.args.get('lp', '1'))
            if lp < 1: lp = 1
        except ValueError:
            lp = 1
        
        # 1. Instansi List
        inst_query = Instansi.query
        if query:
            inst_query = inst_query.filter(or_(Instansi.nama.ilike(f'%{query}%'), Instansi.kategori.ilike(f'%{query}%')))
        if kat:
            inst_query = inst_query.filter(Instansi.kategori.ilike(f'%{kat}%'))
        if kec:
            inst_query = inst_query.filter(Instansi.kecamatan.ilike(f'%{kec}%'))
        if kel:
            inst_query = inst_query.filter(Instansi.kelurahan.ilike(f'%{kel}%'))
        
        instansi = inst_query.order_by(Instansi.nama).limit(10).all()
        
        # 2. Latest Laporan with like & comment count
        lap_query = db.session.query(
            LaporanUmum,
            func.count(func.distinct(LaporanLike.id)).label('likes_count'),
            func.count(func.distinct(LaporanComment.id)).label('comments_count')
        )\
        .outerjoin(LaporanLike, LaporanLike.laporan_id == LaporanUmum.id)\
        .outerjoin(LaporanComment, LaporanComment.laporan_id == LaporanUmum.id)\
        .group_by(LaporanUmum.id)

        if 'user_id' in session:
            lap_query = lap_query.filter(or_(LaporanUmum.visibility == None, LaporanUmum.visibility == "", LaporanUmum.visibility == "public", LaporanUmum.user_id == session['user_id']))
        else:
            lap_query = lap_query.filter(or_(LaporanUmum.visibility == None, LaporanUmum.visibility == "", LaporanUmum.visibility == "public"))
        
        if kec:
            lap_query = lap_query.filter(LaporanUmum.kecamatan.ilike(f'%{kec}%'))
        if kel:
            lap_query = lap_query.filter(LaporanUmum.kelurahan.ilike(f'%{kel}%'))
        if isu:
            lap_query = lap_query.filter(LaporanUmum.kategori_isu.ilike(f'%{isu}%'))
        
        total_lap_cnt = lap_query.count()
        latest_laporan_rows = lap_query.order_by(desc(LaporanUmum.waktu)).offset((lp-1)*5).limit(5).all()
        
        # Map results to something template-friendly
        latest_laporan = []
        for lap, likes_cnt, com_cnt in latest_laporan_rows:
            lap.likes_count = likes_cnt
            lap.comments_count = com_cnt
            latest_laporan.append(lap)
            
        lap_paging = {
            'page': lp,
            'has_prev': lp > 1,
            'has_next': ((lp-1)*5 + len(latest_laporan)) < total_lap_cnt
        }
        
        kategori = _get_kategori()
        
        # 3. Top Stats
        top_kec = db.session.query(LaporanUmum.kecamatan.label('name'), func.count(LaporanUmum.id).label('total'))\
                    .filter(and_(LaporanUmum.kecamatan != None, LaporanUmum.kecamatan != ""))\
                    .group_by(LaporanUmum.kecamatan).order_by(desc(func.count(LaporanUmum.id))).limit(3).all()

        top_kel = db.session.query(LaporanUmum.kelurahan.label('name'), func.count(LaporanUmum.id).label('total'))\
                    .filter(and_(LaporanUmum.kelurahan != None, LaporanUmum.kelurahan != ""))\
                    .group_by(LaporanUmum.kelurahan).order_by(desc(func.count(LaporanUmum.id))).limit(3).all()

        top_isu = db.session.query(LaporanUmum.kategori_isu.label('name'), func.count(LaporanUmum.id).label('total'))\
                    .filter(and_(LaporanUmum.kategori_isu != None, LaporanUmum.kategori_isu != ""))\
                    .group_by(LaporanUmum.kategori_isu).order_by(desc(func.count(LaporanUmum.id))).limit(3).all()
        
        # 4. Rating Summary
        avg_formula = (func.cast(func.coalesce(Review.skor_pelayanan,0), db.Float) + func.coalesce(Review.skor_fasilitas,0) + func.coalesce(Review.skor_kebersihan,0) + func.coalesce(Review.skor_informasi, Review.skor_pelayanan, 0)) / 4.0
        res = db.session.query(func.count(Review.id), func.avg(avg_formula)).first()
        rating_summary = {'total_rev': res[0] or 0, 'avg_total': res[1] or 0}

        # 5. User Specific Info
        user_data = {}
        if 'user_id' in session:
            uid = session['user_id']
            lap_cnt = LaporanUmum.query.filter_by(user_id=uid).count()
            user_data['points'] = lap_cnt * 5
            user_data['level'] = _level_for_laporan_count(lap_cnt)
            user_data['laporan_count'] = lap_cnt
            
            liked_ids = {r.laporan_id for r in LaporanLike.query.filter_by(user_id=uid).all()}
            user_data['liked_ids'] = liked_ids
            
            # Satset & Cuek List
            sat_base = db.session.query(
                Instansi.nama,
                func.avg(avg_formula).label('avg_rate'),
                func.count(Review.id).label('total_rev')
            ).join(Review).group_by(Instansi.id, Instansi.nama)
            
            if kat: sat_base = sat_base.filter(Instansi.kategori.ilike(f'%{kat}%'))
            if kec: sat_base = sat_base.filter(Instansi.kecamatan.ilike(f'%{kec}%'))
            
            satset_list = sat_base.having(and_(func.count(Review.id) > 0, func.avg(avg_formula) >= 3.0))\
                                 .order_by(desc(func.avg(avg_formula))).limit(5).all()
            cuek_list = sat_base.having(and_(func.count(Review.id) > 0, func.avg(avg_formula) < 3.0))\
                               .order_by(func.avg(avg_formula)).limit(5).all()
            
            return render_template('index_user.html',
                                   instansi=instansi, latest_laporan=latest_laporan, lap_paging=lap_paging,
                                   satset_list=satset_list, cuek_list=cuek_list, kategori=kategori,
                                   selected_kat=kat, selected_kec=kec, selected_kel=kel, selected_isu=isu,
                                   top_kec=top_kec, top_kel=top_kel, top_isu=top_isu,
                                   rating_summary=rating_summary, active_page='home', **user_data)
        
        return render_template('index_guest.html',
                               instansi=instansi, latest_laporan=latest_laporan, lap_paging=lap_paging,
                               kategori=kategori, selected_kat=kat, selected_kec=kec, selected_kel=kel, selected_isu=isu,
                               top_kec=top_kec, top_kel=top_kel, top_isu=top_isu,
                               rating_summary=rating_summary, active_page='home')
    except Exception as e:
        print(f"ERROR DI INDEX: {str(e)}")
        import traceback
        traceback.print_exc()
        return f"Internal Server Error: {str(e)}", 500

# --- 2. REGISTER ---
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        nama = request.form['nama']
        email = request.form['email']
        password = generate_password_hash(request.form['password'])
        
        try:
            new_user = User(nama=nama, email=email, password=password)
            db.session.add(new_user)
            db.session.commit()
            flash('Daftar berhasil. Silahkan login.', 'success')
            return redirect(url_for('login'))
        except Exception:
            db.session.rollback()
            flash('Email sudah terdaftar.', 'error')
            return redirect(url_for('register'))
    return render_template('register.html')

# --- 3. LOGIN ---
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        
        user = User.query.filter_by(email=email).first()
        
        if user and check_password_hash(user.password, password):
            session['user_id'] = user.id
            session['nama'] = user.nama
            session['role'] = user.role
            return redirect(url_for('index'))
        else:
            flash('Email atau password salah.', 'error')
            return redirect(url_for('login'))
    return render_template('login.html')

# --- 4. LOGOUT ---
@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('index'))

# --- 5. DETAIL & RATING ---
@app.route('/instansi/<id_instansi>')
def detail_instansi(id_instansi):
    instansi = Instansi.query.get_or_404(id_instansi)
    
    avg_formula = (Review.skor_pelayanan + Review.skor_fasilitas + Review.skor_kebersihan + func.coalesce(Review.skor_informasi, Review.skor_pelayanan)) / 4.0
    
    rating = db.session.query(
        func.avg(Review.skor_pelayanan).label('p'),
        func.avg(Review.skor_fasilitas).label('f'),
        func.avg(func.coalesce(Review.skor_informasi, Review.skor_pelayanan)).label('info'),
        func.avg(Review.skor_kebersihan).label('k')
    ).filter_by(instansi_id=id_instansi).first()
    
    reviews = Review.query.filter_by(instansi_id=id_instansi).order_by(desc(Review.waktu)).limit(10).all()
    
    return render_template('detail.html', i=instansi, r=rating, reviews=reviews, active_page='home')

# --- 6. SUBMIT REVIEW ---
@app.route('/submit_review', methods=['POST'])
def submit_review():
    if 'user_id' not in session:
        flash('Login dulu untuk kirim review.', 'error')
        return redirect(url_for('login'))
        
    instansi_id = request.form.get('instansi_id', '').strip()
    if not instansi_id:
        flash('Instansi belum dipilih.', 'error')
        return _redirect_back()
        
    if instansi_id.startswith('JSON|'):
        try:
            _, source, scope, kc, nm = instansi_id.split('|', 4)
        except ValueError:
            flash('Instansi JSON tidak valid.', 'error')
            return _redirect_back()
            
        source = (source or '').upper()
        kat_text = {'POLISI': 'Hukum', 'PUSKESMAS': 'Kesehatan'}.get(source, 'Lainnya')
        
        # check existing
        norm_nm = _normalize_name(nm)
        exist = Instansi.query.filter(and_(func.lower(Instansi.kecamatan) == kc.lower(), Instansi.search_name_normalized == norm_nm)).first()
        
        if exist:
            instansi_id = exist.id
        else:
            nid_prefix = {'POLISI': 'POL', 'PUSKESMAS': 'PUS'}.get(source, 'EXT')
            nid = f"{nid_prefix}.{uuid.uuid4().hex[:12]}"
            new_inst = Instansi(id=nid, nama=nm, kategori=kat_text, wilayah=scope, kecamatan=kc, verified=1, search_name_normalized=norm_nm)
            db.session.add(new_inst)
            db.session.commit()
            instansi_id = nid
            
    try:
        p = int(request.form.get('pelayanan', ''))
        f = int(request.form.get('fasilitas', ''))
        info = int(request.form.get('informasi', request.form.get('pelayanan', '')))
        k = int(request.form.get('kebersihan', ''))
    except ValueError:
        flash('Nilai bintang tidak valid.', 'error')
        return _redirect_back()
        
    if not (1 <= p <= 5 and 1 <= f <= 5 and 1 <= info <= 5 and 1 <= k <= 5):
        flash('Nilai bintang harus 1-5.', 'error')
        return _redirect_back()
        
    komen = request.form.get('komentar', '').strip()
    if not komen:
        flash('Komentar tidak boleh kosong.', 'error')
        return _redirect_back()
        
    user_id = session['user_id']
    
    # Check if user already reviewed this instansi
    already = Review.query.filter_by(user_id=user_id, instansi_id=instansi_id).first()
    if already:
        flash('Kamu sudah pernah memberi review untuk instansi ini.', 'error')
        return redirect(url_for('detail_instansi', id_instansi=instansi_id))

    try:
        new_rev = Review(instansi_id=instansi_id, user_id=user_id, skor_pelayanan=p, skor_fasilitas=f, skor_informasi=info, skor_kebersihan=k, komentar=komen)
        db.session.add(new_rev)
        db.session.commit()
    except Exception:
        db.session.rollback()
        flash('Gagal kirim: data tidak lengkap. Coba ulangi.', 'error')
        return _redirect_back()
        
    flash('Review berhasil terkirim.', 'success')
    return redirect(url_for('detail_instansi', id_instansi=instansi_id))

# --- 7. SUBMIT LAPORAN CEKREK ---
@app.route('/submit_laporan', methods=['POST'])
def submit_laporan():
    if 'user_id' not in session:
        return jsonify({"status": "error", "message": "Login dulu bro!"}), 401
        
    foto = request.files.get('foto')
    lat, lng = request.form.get('lat'), request.form.get('lng')
    deskripsi = request.form.get('deskripsi')
    user_id = session.get('user_id')
    kecamatan = request.form.get('kecamatan')
    kelurahan = request.form.get('kelurahan')
    kategori_isu = request.form.get('kategori_isu')
    visibility = request.form.get('visibility')
    
    if not foto:
        return jsonify({"status": "error", "message": "Fotonya mana bro?"}), 400
    if not _allowed_image(foto.filename or ''):
        return jsonify({"status": "error", "message": "Format foto harus JPG/PNG/WEBP."}), 400
    
    try:
        lat_f = float(lat)
        lng_f = float(lng)
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "Lokasi tidak valid."}), 400
        
    deskripsi = (deskripsi or '').strip()
    if not deskripsi:
        return jsonify({"status": "error", "message": "Deskripsi tidak boleh kosong."}), 400
    kategori_isu = (kategori_isu or '').strip()
    if not kategori_isu:
        return jsonify({"status": "error", "message": "Kategori isu wajib diisi."}), 400
    if len(kategori_isu) > 100:
        return jsonify({"status": "error", "message": "Kategori isu terlalu panjang."}), 400

    kecamatan = (kecamatan or '').strip()
    kelurahan = (kelurahan or '').strip()
    if _server_reverse_geocode_enabled() and (not kecamatan or not kelurahan):
        cached = _geo_cache_get(lat_f, lng_f)
        if cached:
            kecamatan = kecamatan or (cached.get('kecamatan') or '').strip()
            kelurahan = kelurahan or (cached.get('kelurahan') or '').strip()
        else:
            geo = _reverse_geocode_nominatim(lat_f, lng_f)
            if geo:
                kecamatan = kecamatan or (geo.get('kecamatan') or '').strip()
                kelurahan = kelurahan or (geo.get('kelurahan') or '').strip()
                _geo_cache_put(lat_f, lng_f, kecamatan, kelurahan, geo.get('address') or '')

    vis = 'public'
    if _laporan_visibility_enabled():
        v = (visibility or '').strip().lower()
        if v in {'public', 'private'}:
            vis = v
        
    # Image compression & storage
    filename = f"laporan_{time.time_ns()}_{secure_filename(foto.filename)}"
    compressed_foto = _compress_image(foto)
    with open(os.path.join(app.config['UPLOAD_FOLDER'], filename), 'wb') as f:
        f.write(compressed_foto.getbuffer())
        
    try:
        new_lap = LaporanUmum(
            foto_path=filename, lat=lat_f, lng=lng_f, user_id=user_id, 
            deskripsi=deskripsi, kecamatan=kecamatan, 
            kelurahan=kelurahan, kategori_isu=kategori_isu, visibility=vis
        )
        db.session.add(new_lap)
        db.session.commit()
    except Exception:
        db.session.rollback()
        return jsonify({"status": "error", "message": "Gagal menyimpan laporan."}), 500
        
    return jsonify({"status": "success", "message": "Laporan Cekrek Berhasil dikirim!"})

@app.route('/laporan/<int:laporan_id>/like', methods=['POST'])
def toggle_laporan_like(laporan_id):
    if 'user_id' not in session:
        return jsonify({"error": "forbidden"}), 403
    uid = session['user_id']
    
    like = LaporanLike.query.filter_by(laporan_id=laporan_id, user_id=uid).first()
    if like:
        db.session.delete(like)
        liked = False
    else:
        new_like = LaporanLike(laporan_id=laporan_id, user_id=uid)
        db.session.add(new_like)
        liked = True
    
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        return jsonify({"error": "failed"}), 500
        
    cnt = LaporanLike.query.filter_by(laporan_id=laporan_id).count()
    return jsonify({"liked": liked, "likes": cnt})

@app.route('/laporan/<int:laporan_id>')
def laporan_detail(laporan_id):
    lap = LaporanUmum.query.get_or_404(laporan_id)
    if (lap.visibility or 'public') != 'public':
        if 'user_id' not in session:
            return jsonify({"error": "forbidden"}), 403
        if session.get('user_id') != lap.user_id:
            return jsonify({"error": "forbidden"}), 403
    likes_count = LaporanLike.query.filter_by(laporan_id=laporan_id).count()
    is_liked = False
    if 'user_id' in session:
        is_liked = LaporanLike.query.filter_by(laporan_id=laporan_id, user_id=session['user_id']).first() is not None
    comments = db.session.query(LaporanComment, User.nama.label('user_nama'))\
        .join(User, User.id == LaporanComment.user_id)\
        .filter(LaporanComment.laporan_id == laporan_id)\
        .order_by(desc(LaporanComment.waktu))\
        .limit(50).all()
    out_comments = []
    for c, nm in comments:
        c.user_nama = 'Anonymous' if int(getattr(c, 'is_anonymous', 0) or 0) == 1 else nm
        out_comments.append(c)
    comments_count = LaporanComment.query.filter_by(laporan_id=laporan_id).count()
    return render_template('laporan_detail.html', lap=lap, likes_count=likes_count, is_liked=is_liked, comments=out_comments, comments_count=comments_count, active_page='home')

@app.route('/laporan/<int:laporan_id>/comment', methods=['POST'])
def laporan_comment(laporan_id):
    if 'user_id' not in session:
        return jsonify({"error": "forbidden"}), 403
    lap = LaporanUmum.query.get_or_404(laporan_id)
    if (lap.visibility or 'public') != 'public':
        if session.get('user_id') != lap.user_id:
            return jsonify({"error": "forbidden"}), 403
    text = (request.form.get('komentar') or '').strip()
    if request.is_json:
        try:
            payload = request.get_json(silent=True) or {}
            if not text:
                text = (payload.get('komentar') or '').strip()
        except Exception:
            pass
    if not text:
        return jsonify({"error": "empty"}), 400
    if len(text) > 500:
        return jsonify({"error": "too_long"}), 400
    anon_raw = (request.form.get('anonymous') or '').strip().lower()
    is_anon = 1 if anon_raw in {'1', 'true', 'on', 'yes'} else 0
    c = LaporanComment(laporan_id=laporan_id, user_id=session['user_id'], komentar=text, is_anonymous=is_anon)
    db.session.add(c)
    db.session.commit()
    return jsonify({"ok": True})

@app.route('/laporan/<int:laporan_id>/edit', methods=['GET', 'POST'])
def laporan_edit(laporan_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    lap = LaporanUmum.query.get_or_404(laporan_id)
    if session.get('user_id') != lap.user_id:
        return jsonify({"error": "forbidden"}), 403

    if request.method == 'GET':
        return render_template('laporan_edit.html', lap=lap, active_page='home')

    deskripsi = (request.form.get('deskripsi') or '').strip()
    kategori_isu = (request.form.get('kategori_isu') or '').strip()
    foto = request.files.get('foto')

    if not deskripsi:
        flash('Deskripsi tidak boleh kosong.', 'error')
        return redirect(url_for('laporan_edit', laporan_id=laporan_id))
    if not kategori_isu:
        flash('Kategori isu wajib diisi.', 'error')
        return redirect(url_for('laporan_edit', laporan_id=laporan_id))
    if len(kategori_isu) > 100:
        flash('Kategori isu terlalu panjang.', 'error')
        return redirect(url_for('laporan_edit', laporan_id=laporan_id))

    old_foto = lap.foto_path
    new_filename = None
    if foto and foto.filename:
        if not _allowed_image(foto.filename or ''):
            flash('Format foto harus JPG/PNG/WEBP.', 'error')
            return redirect(url_for('laporan_edit', laporan_id=laporan_id))
        new_filename = f"laporan_{time.time_ns()}_{secure_filename(foto.filename)}"
        compressed_foto = _compress_image(foto)
        with open(os.path.join(app.config['UPLOAD_FOLDER'], new_filename), 'wb') as f:
            f.write(compressed_foto.getbuffer())

    try:
        lap.deskripsi = deskripsi
        lap.kategori_isu = kategori_isu
        if new_filename:
            lap.foto_path = new_filename
        db.session.commit()
    except Exception:
        db.session.rollback()
        if new_filename:
            try:
                os.remove(os.path.join(app.config['UPLOAD_FOLDER'], new_filename))
            except Exception:
                pass
        flash('Gagal menyimpan perubahan.', 'error')
        return redirect(url_for('laporan_edit', laporan_id=laporan_id))

    if new_filename and old_foto and old_foto != new_filename:
        try:
            os.remove(os.path.join(app.config['UPLOAD_FOLDER'], old_foto))
        except Exception:
            pass

    flash('Laporan berhasil diperbarui.', 'success')
    return redirect(url_for('laporan_detail', laporan_id=laporan_id))

@app.route('/laporan/<int:laporan_id>/delete', methods=['POST'])
def laporan_delete(laporan_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    lap = LaporanUmum.query.get_or_404(laporan_id)
    if session.get('user_id') != lap.user_id:
        return jsonify({"error": "forbidden"}), 403

    foto_path = lap.foto_path
    try:
        LaporanLike.query.filter_by(laporan_id=laporan_id).delete(synchronize_session=False)
        LaporanComment.query.filter_by(laporan_id=laporan_id).delete(synchronize_session=False)
        db.session.delete(lap)
        db.session.commit()
    except Exception:
        db.session.rollback()
        flash('Gagal menghapus laporan.', 'error')
        return redirect(url_for('laporan_detail', laporan_id=laporan_id))

    if foto_path:
        try:
            os.remove(os.path.join(app.config['UPLOAD_FOLDER'], foto_path))
        except Exception:
            pass

    flash('Laporan berhasil dihapus.', 'success')
    return _redirect_back(default_endpoint='profile')

@app.route('/history')
def history():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    uid = session['user_id']
    tab = request.args.get('tab', 'reviews')
    q = request.args.get('q', '')
    date_from = request.args.get('from', '')
    date_to = request.args.get('to', '')
    try:
        page = int(request.args.get('page', '1') or '1')
    except ValueError:
        page = 1
    if page < 1: page = 1
    try:
        per_page = int(request.args.get('per_page', '10') or '10')
    except ValueError:
        per_page = 10
    if per_page > 50: per_page = 50
    
    offset = (page - 1) * per_page
    
    if tab == 'reviews':
        query = Review.query.join(Instansi).filter(Review.user_id == uid)
        if q:
            query = query.filter(or_(Review.komentar.ilike(f'%{q}%'), Instansi.nama.ilike(f'%{q}%')))
        if date_from:
            query = query.filter(func.date(Review.waktu) >= date_from)
        if date_to:
            query = query.filter(func.date(Review.waktu) <= date_to)
            
        total = query.count()
        # Add instansi name to the result
        reviews_data = db.session.query(Review, Instansi.nama.label('instansi_nama'))\
                    .join(Instansi)\
                    .filter(Review.user_id == uid)\
                    .order_by(desc(Review.waktu))\
                    .offset(offset).limit(per_page).all()
        # Flatten for template
        processed_reviews = []
        for r, name in reviews_data:
            r.instansi_nama = name
            processed_reviews.append(r)
        reviews = processed_reviews
        laporan = []
    else:
        query = LaporanUmum.query.filter_by(user_id=uid)
        if q:
            query = query.filter(LaporanUmum.deskripsi.ilike(f'%{q}%'))
        if date_from:
            query = query.filter(func.date(LaporanUmum.waktu) >= date_from)
        if date_to:
            query = query.filter(func.date(LaporanUmum.waktu) <= date_to)
            
        total = query.count()
        laporan = query.order_by(desc(LaporanUmum.waktu)).offset(offset).limit(per_page).all()
        reviews = []
        
    total_pages = max(1, (total + per_page - 1) // per_page)
    return render_template('history.html', 
                           reviews=reviews, laporan=laporan, tab=tab, 
                           q=q, date_from=date_from, date_to=date_to, 
                           page=page, per_page=per_page, total_pages=total_pages, total=total,
                           active_page='profile')

# --- 8. RANKING, EXPLORE, PROFILE, WELCOME ---
@app.route('/ranking')
def ranking():
    kat = request.args.get('kat')
    
    avg_formula = (Review.skor_pelayanan + Review.skor_fasilitas + Review.skor_kebersihan + func.coalesce(Review.skor_informasi, Review.skor_pelayanan)) / 4.0
    
    query = db.session.query(
        Instansi.id, Instansi.nama, Instansi.kecamatan, Instansi.kategori,
        func.avg(avg_formula).label('avg_skor'),
        func.count(Review.id).label('total_rev')
    ).outerjoin(Review).group_by(Instansi.id).having(func.count(Review.id) > 0)
    
    if kat:
        query = query.filter(Instansi.kategori.ilike(f'%{kat}%'))
        
    top_instansi = query.order_by(desc('avg_skor')).limit(10).all()
    best = query.order_by(desc('avg_skor')).first()
    worst = query.order_by('avg_skor').first()
    
    kategori = _get_kategori()
    return render_template('ranking.html', top=top_instansi, best=best, worst=worst, kategori=kategori, selected_kat=kat, active_page='ranking')

@app.route('/explore')
def explore():
    try:
        limit = int(request.args.get('limit', '800') or '800')
    except ValueError:
        limit = 800
    if limit < 1: limit = 1
    if limit > 2000: limit = 2000
    
    query = LaporanUmum.query
    if 'user_id' in session:
        query = query.filter(or_(LaporanUmum.visibility == None, LaporanUmum.visibility == "", LaporanUmum.visibility == "public", LaporanUmum.user_id == session['user_id']))
    else:
        query = query.filter(or_(LaporanUmum.visibility == None, LaporanUmum.visibility == "", LaporanUmum.visibility == "public"))
    laporan = query.order_by(desc(LaporanUmum.waktu)).limit(limit).all()
    return render_template('explore.html', laporan=laporan, active_page='explore')

@app.route('/profile')
def profile():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    uid = session['user_id']

    total_laporan = LaporanUmum.query.filter_by(user_id=uid).count()
    grouped = db.session.query(LaporanUmum.status, func.count(LaporanUmum.id)).filter(LaporanUmum.user_id == uid).group_by(LaporanUmum.status).all()
    raw_counts = {}
    for st, cnt in grouped:
        raw_counts[(st or '').strip().lower()] = int(cnt or 0)

    def _pick(*keys):
        s = 0
        for k in keys:
            s += raw_counts.get((k or '').strip().lower(), 0)
        return s

    stats = {
        'menunggu': _pick('terlapor', 'menunggu', 'laporan diterima', 'diterima'),
        'koordinasi': _pick('koordinasi'),
        'disposisi': _pick('disposisi'),
        'proses': _pick('proses', 'diproses'),
        'selesai': _pick('selesai'),
        'ditolak': _pick('ditolak'),
        'diulas': 0,
        'belum_diulas': 0,
    }

    aktif_q = LaporanUmum.query.filter(LaporanUmum.user_id == uid).filter(or_(LaporanUmum.status == None, func.lower(LaporanUmum.status).notlike('%selesai%'))).order_by(desc(LaporanUmum.waktu))
    aktif = aktif_q.limit(5).all()

    selesai_q = LaporanUmum.query.filter(LaporanUmum.user_id == uid).filter(func.lower(func.coalesce(LaporanUmum.status, '')).like('%selesai%')).order_by(desc(LaporanUmum.waktu))
    selesai = selesai_q.limit(5).all()

    belum_diulas = []

    return render_template('profile.html', active_page='profile', total_laporan=total_laporan, stats=stats, aktif=aktif, selesai=selesai, belum_diulas=belum_diulas)

@app.route('/welcome')
def landing():
    return render_template('landing.html')

@app.route('/lapor')
def lapor_page():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    return render_template('post_laporan.html', active_page='home')

@app.route('/review')
def review_page():
    if 'user_id' not in session:
        return redirect(url_for('login'))
        
    kat = (request.args.get('kat') or '').strip().lower()
    if not kat:
        return redirect(url_for('review_page', kat='hukum'))
    if kat not in _KAT_ORDER:
        return redirect(url_for('review_page', kat='hukum'))
        
    kategori = _get_kategori()
    kat_text = _slug_to_kategori_text(kat)
    
    query = Instansi.query
    if kat_text and kat != 'lainnya':
        query = query.filter(func.lower(Instansi.kategori) == kat_text.lower())
    elif kat == 'lainnya':
        known = ['hukum', 'kesehatan', 'pendidikan', 'transportasi', 'lingkungan']
        query = query.filter(or_(Instansi.kategori == None, Instansi.kategori == "", func.lower(Instansi.kategori).notin_(known)))
    
    instansi = query.order_by(Instansi.nama).all()

    extras = []
    if kat == 'hukum':
        try:
            for scope, file_name in [('Kota Bekasi', 'kotabekasi-polisi.json'), ('Kab Bekasi', 'kabbekasi-polisi.json')]:
                with open(os.path.join('data', file_name), 'r', encoding='utf-8') as f:
                    data_full = json.load(f)
                    data = data_full.get('polres_metro_bekasi_kota' if 'kota' in file_name else 'polres_metro_bekasi_kabupaten')
                if not data: continue
                pusat = data.get('pusat')
                if pusat:
                    extras.append({'id': f"JSON|POLISI|{scope}|-|{pusat.get('nama')}", 'nama': pusat.get('nama'), 'kategori': 'Hukum', 'kecamatan': scope, 'alamat': pusat.get('alamat')})
                for p in data.get('polsek', []):
                    extras.append({'id': f"JSON|POLISI|{scope}|{p.get('kecamatan')}|{p.get('nama')}", 'nama': p.get('nama'), 'kategori': 'Hukum', 'kecamatan': p.get('kecamatan'), 'alamat': p.get('alamat')})
        except Exception: pass
    if kat == 'kesehatan':
        try:
            with open(os.path.join('data', 'puskesmas.json'), 'r', encoding='utf-8') as f:
                pj = json.load(f)
            dp = (pj.get('data_puskesmas') or {})
            for scope, key in [('Kota Bekasi', 'kota_bekasi'), ('Kab Bekasi', 'kabupaten_bekasi')]:
                for p in (dp.get(key) or []):
                    extras.append({'id': f"JSON|PUSKESMAS|{scope}|{p.get('kecamatan')}|{p.get('nama')}", 'nama': p.get('nama'), 'kategori': 'Kesehatan', 'kecamatan': p.get('kecamatan'), 'alamat': p.get('alamat')})
        except Exception: pass

    seen = set()
    combined = []
    for row in instansi:
        key = (_normalize_name(row.nama), (row.kecamatan or '').lower())
        if key not in seen:
            seen.add(key)
            combined.append(row)
    for row in extras:
        key = (_normalize_name(row['nama']), (row['kecamatan'] or '').lower())
        if key not in seen:
            seen.add(key)
            combined.append(row)
            
    return render_template('post_review.html', instansi=combined, kategori=kategori, selected_kat=kat, active_page='home')

@app.route('/sync/polisi')
def sync_polisi():
    if 'user_id' not in session: return jsonify({"error": "forbidden"}), 403
    if not _is_admin(): return jsonify({"error": "admin_only"}), 403
    if request.args.get('confirm') != '1': return jsonify({"error": "confirm_required"}), 400
    
    inserted = 0
    updated = 0
    try:
        files = [('Kota Bekasi', 'kotabekasi-polisi.json'), ('Kab Bekasi', 'kabbekasi-polisi.json')]
        for scope, fname in files:
            with open(os.path.join('data', fname), 'r', encoding='utf-8') as f:
                data_full = json.load(f)
                data = data_full.get('polres_metro_bekasi_kota' if 'kota' in fname else 'polres_metro_bekasi_kabupaten')
            if not data: continue
            
            def process_item(nm, kc, sc):
                nonlocal inserted, updated
                nn = _normalize_name(nm)
                ex = Instansi.query.filter(and_(func.lower(Instansi.kecamatan) == kc.lower(), Instansi.search_name_normalized == nn)).first()
                if ex:
                    ex.kategori = 'Hukum'
                    ex.wilayah = sc
                    updated += 1
                else:
                    nid = f"POL.{uuid.uuid4().hex[:12]}"
                    new_inst = Instansi(id=nid, nama=nm, kategori='Hukum', wilayah=sc, kecamatan=kc, verified=1, search_name_normalized=nn)
                    db.session.add(new_inst)
                    inserted += 1

            pusat = data.get('pusat')
            if pusat: process_item(pusat.get('nama'), scope, scope)
            for p in data.get('polsek', []): process_item(p.get('nama'), p.get('kecamatan'), scope)
            
        db.session.commit()
    except Exception:
        db.session.rollback()
        return jsonify({"error": "sync_failed"}), 500
    return jsonify({"inserted": inserted, "updated": updated})

def _normalize_name(s):
    s = s or ''
    s = s.lower()
    s = re.sub(r'[^a-z0-9\s]', ' ', s)
    s = re.sub(r'\s+', ' ', s).strip()
    repl = [('sd negeri','sdn'),('smp negeri','smpn'),('sma negeri','sman')]
    for a,b in repl:
        s = s.replace(a,b)
    return s

def _similarity(a, b):
    ta = set(_normalize_name(a).split())
    tb = set(_normalize_name(b).split())
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    union = len(ta | tb)
    return inter / union

@app.route('/instansi/new', methods=['GET','POST'])
def instansi_new():
    if 'user_id' not in session: return redirect(url_for('login'))
    if request.method == 'POST':
        nama = request.form.get('nama','').strip()
        kategori = request.form.get('kategori','').strip()
        kec = request.form.get('kecamatan','').strip()
        kel = request.form.get('kelurahan','').strip()
        lat, lng = request.form.get('lat'), request.form.get('lng')
        
        if not nama or not kategori or not kec:
            flash('Data instansi tidak lengkap.', 'error')
            return _redirect_back(default_endpoint='instansi_new')
            
        candidates = Instansi.query.filter(and_(Instansi.kategori.ilike(f'%{kategori}%'), Instansi.kecamatan.ilike(f'%{kec}%'))).all()
        best, best_score = None, 0.0
        for c in candidates:
            sc = _similarity(nama, c.nama)
            if sc > best_score: best, best_score = c, sc
            
        if best and best_score >= 0.7:
            new_alias = InstansiAlias(alias=nama, alias_norm=_normalize_name(nama), canonical_id=best.id, confidence=best_score, created_by=session.get('user_id'))
            db.session.add(new_alias)
            db.session.commit()
            return redirect(url_for('detail_instansi', id_instansi=best.id))
            
        nid = f"USR.{uuid.uuid4().hex[:12]}"
        sn = _normalize_name(nama)
        new_inst = Instansi(id=nid, nama=nama, kategori=kategori, wilayah='Kota Bekasi', kecamatan=kec, kelurahan=kel, verified=0, created_by=session.get('user_id'), lat=lat, lng=lng, search_name_normalized=sn)
        new_alias = InstansiAlias(alias=nama, alias_norm=sn, canonical_id=nid, confidence=1.0, created_by=session.get('user_id'))
        db.session.add(new_inst)
        db.session.add(new_alias)
        db.session.commit()
        return redirect(url_for('detail_instansi', id_instansi=nid))
        
    kategori = _get_kategori()
    selected = request.args.get('kat')
    return render_template('post_instansi.html', kategori=kategori, selected_kat=selected, active_page='home')

@app.route('/jobs/instansi_soft_merge')
def instansi_soft_merge():
    if 'user_id' not in session: return jsonify({"error": "forbidden"}), 403
    if not _is_admin(): return jsonify({"error": "admin_only"}), 403
    if request.args.get('confirm') != '1': return jsonify({"error": "confirm_required"}), 400
    
    unv = Instansi.query.filter_by(verified=0).all()
    merged = 0
    for u in unv:
        candidates = Instansi.query.filter(and_(Instansi.verified == 1, func.lower(Instansi.kategori) == u.kategori.lower(), func.lower(Instansi.kecamatan) == u.kecamatan.lower())).all()
        best, best_score = None, 0.0
        for c in candidates:
            sc = _similarity(u.nama, c.nama)
            if sc > best_score: best, best_score = c, sc
            
        if best and best_score >= 0.9:
            Review.query.filter_by(instansi_id=u.id).update({Review.instansi_id: best.id})
            new_alias = InstansiAlias(alias=u.nama, alias_norm=_normalize_name(u.nama), canonical_id=best.id, confidence=best_score, created_by=u.created_by)
            db.session.add(new_alias)
            db.session.delete(u)
            merged += 1
            
    db.session.commit()
    return jsonify({"merged": merged})

@app.route('/lokasi/kota')
def lokasi_kota():
    try:
        with open(os.path.join('data','kotabekasi-keckel.json'), 'r', encoding='utf-8') as f:
            data = json.load(f)
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": "lokasi_failed"}), 500

@app.route('/lokasi/kab')
def lokasi_kab():
    try:
        with open(os.path.join('data','kabbekasi-keckel.json'), 'r', encoding='utf-8') as f:
            data = json.load(f)
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": "lokasi_failed"}), 500

if __name__ == '__main__':
    app.run(
        host=os.environ.get('HOST', '0.0.0.0'),
        debug=(os.environ.get('FLASK_DEBUG') == '1'),
        port=int(os.environ.get('PORT', '5010')),
    )

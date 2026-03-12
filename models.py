from flask_sqlalchemy import SQLAlchemy
from datetime import datetime
import uuid

db = SQLAlchemy()

class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    nama = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)
    level = db.Column(db.String(50), default='Warga Sipil')
    role = db.Column(db.String(20), default='user')
    poin = db.Column(db.Integer, default=0)
    waktu_daftar = db.Column(db.DateTime, default=datetime.utcnow)

    reviews = db.relationship('Review', backref='user', lazy=True)
    laporan = db.relationship('LaporanUmum', backref='user', lazy=True)
    likes = db.relationship('LaporanLike', backref='user', lazy=True)

class Kategori(db.Model):
    __tablename__ = 'm_kategori'
    id = db.Column(db.Integer, primary_key=True)
    nama = db.Column(db.String(100), unique=True, nullable=False)
    slug = db.Column(db.String(100), unique=True, nullable=False)

class Instansi(db.Model):
    __tablename__ = 'm_instansi'
    id = db.Column(db.String(50), primary_key=True)
    nama = db.Column(db.String(255), nullable=False)
    kategori = db.Column(db.String(100))
    wilayah = db.Column(db.String(100))
    kecamatan = db.Column(db.String(100))
    kelurahan = db.Column(db.String(100))
    verified = db.Column(db.Integer, default=0)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'))
    lat = db.Column(db.Float)
    lng = db.Column(db.Float)
    search_name_normalized = db.Column(db.Text)

    reviews = db.relationship('Review', backref='instansi', lazy=True)
    aliases = db.relationship('InstansiAlias', backref='instansi', lazy=True)

class Review(db.Model):
    __tablename__ = 't_reviews'
    id = db.Column(db.Integer, primary_key=True)
    instansi_id = db.Column(db.String(50), db.ForeignKey('m_instansi.id'))
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    skor_pelayanan = db.Column(db.Integer)
    skor_fasilitas = db.Column(db.Integer)
    skor_informasi = db.Column(db.Integer)
    skor_kebersihan = db.Column(db.Integer)
    komentar = db.Column(db.Text)
    waktu = db.Column(db.DateTime, default=datetime.utcnow)

class LaporanUmum(db.Model):
    __tablename__ = 't_laporan_umum'
    id = db.Column(db.Integer, primary_key=True)
    foto_path = db.Column(db.String(255))
    lat = db.Column(db.Float)
    lng = db.Column(db.Float)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    deskripsi = db.Column(db.Text)
    status = db.Column(db.String(50), default='Terlapor')
    visibility = db.Column(db.String(20), default='public')
    waktu = db.Column(db.DateTime, default=datetime.utcnow)
    kecamatan = db.Column(db.String(100))
    kelurahan = db.Column(db.String(100))
    kategori_isu = db.Column(db.String(100))

    likes = db.relationship('LaporanLike', backref='laporan', lazy=True)
    comments = db.relationship('LaporanComment', backref='laporan', lazy=True)

class LaporanLike(db.Model):
    __tablename__ = 't_laporan_likes'
    id = db.Column(db.Integer, primary_key=True)
    laporan_id = db.Column(db.Integer, db.ForeignKey('t_laporan_umum.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint('laporan_id', 'user_id', name='_laporan_user_uc'),)

class LaporanComment(db.Model):
    __tablename__ = 't_laporan_comments'
    id = db.Column(db.Integer, primary_key=True)
    laporan_id = db.Column(db.Integer, db.ForeignKey('t_laporan_umum.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    komentar = db.Column(db.Text, nullable=False)
    is_anonymous = db.Column(db.Integer, default=0)
    waktu = db.Column(db.DateTime, default=datetime.utcnow)

class InstansiAlias(db.Model):
    __tablename__ = 'm_instansi_aliases'
    id = db.Column(db.Integer, primary_key=True)
    alias = db.Column(db.String(255), nullable=False)
    alias_norm = db.Column(db.String(255), nullable=False)
    canonical_id = db.Column(db.String(50), db.ForeignKey('m_instansi.id'), nullable=False)
    confidence = db.Column(db.Float, default=0)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

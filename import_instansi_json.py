import json
import sys
import time
import re
from app import app
from models import db, Instansi

def norm(s):
    s = s or ''
    s = s.lower()
    s = re.sub(r'[^a-z0-9\s]', ' ', s)
    s = re.sub(r'\s+', ' ', s).strip()
    repl = [('sd negeri','sdn'),('smp negeri','smpn'),('sma negeri','sman')]
    for a,b in repl:
        s = s.replace(a,b)
    return s

def detect_kat(nm, kat):
    k = (kat or '').lower()
    n = (nm or '').lower()
    if any(x in n for x in ['puskesmas','rsud','rumah sakit','klinik']): return 'Kesehatan'
    if any(x in n for x in ['polsek','polres','kejaksaan','pengadilan','satpol']): return 'Hukum'
    if any(x in n for x in ['sman','smpn','sdn','sekol']): return 'Pendidikan'
    if 'transportasi' in k: return 'Transportasi'
    if 'lingkungan' in k: return 'Lingkungan'
    return kat or 'Pendidikan'

def main():
    if len(sys.argv) < 2:
        print("usage: python import_instansi_json.py <path_to_json>")
        return
    path = sys.argv[1]
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    with app.app_context():
        inserted = 0
        updated = 0
        for item in data:
            nama = item.get('nama')
            kategori = detect_kat(nama, item.get('kategori'))
            wilayah = item.get('wilayah') or 'Kota Bekasi'
            kec = item.get('kecamatan')
            kel = item.get('kelurahan')
            lat = item.get('lat')
            lng = item.get('lng')
            nname = norm(nama)
            
            exists = Instansi.query.filter_by(kecamatan=kec, search_name_normalized=nname).first()
            if exists:
                exists.kategori = kategori
                exists.kelurahan = kel
                exists.lat = lat
                exists.lng = lng
                exists.verified = 1
                updated += 1
            else:
                nid = item.get('id') or f"EXT.{int(time.time())}.{inserted+1}"
                new_inst = Instansi(
                    id=nid, nama=nama, kategori=kategori, wilayah=wilayah,
                    kecamatan=kec, kelurahan=kel, lat=lat, lng=lng,
                    verified=1, search_name_normalized=nname
                )
                db.session.add(new_inst)
                inserted += 1
        db.session.commit()
        print(f"ok inserted={inserted} updated={updated}")

if __name__ == '__main__':
    main()

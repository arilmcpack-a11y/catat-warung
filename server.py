#!/usr/bin/env python3
"""Catat Warung: small, localhost-first SQLite-backed shop tracker."""
from __future__ import annotations
import json, mimetypes, os, re, sqlite3, threading
from datetime import date, datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get('CATAT_WARUNG_DB', ROOT / 'data' / 'catat-warung.sqlite3'))
HOST = os.environ.get('CATAT_WARUNG_HOST', '127.0.0.1')
PORT = int(os.environ.get('CATAT_WARUNG_PORT', '8000'))
MAX_BODY = 256 * 1024
DB_LOCK = threading.RLock()
class TrackedConnection(sqlite3.Connection):
 def close(self):
  try: _OPEN_CONNECTIONS.pop(id(self), None)
  except NameError: pass
  return super().close()
_OPEN_CONNECTIONS = {}
def close_open_connections():
 for c in list(_OPEN_CONNECTIONS.values()):
  try: c.close()
  except sqlite3.Error: pass

SCHEMA = '''
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS products (
 id INTEGER PRIMARY KEY, sku TEXT UNIQUE, name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 120),
 price INTEGER NOT NULL CHECK(price >= 0), stock INTEGER NOT NULL DEFAULT 0 CHECK(stock >= 0),
 low_stock INTEGER NOT NULL DEFAULT 3 CHECK(low_stock >= 0), active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sales (
 id INTEGER PRIMARY KEY, receipt_no TEXT NOT NULL UNIQUE, total INTEGER NOT NULL CHECK(total >= 0),
 note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, voided_at TEXT, void_reason TEXT
);
CREATE TABLE IF NOT EXISTS sale_items (
 id INTEGER PRIMARY KEY, sale_id INTEGER NOT NULL REFERENCES sales(id), product_id INTEGER REFERENCES products(id),
 product_name TEXT NOT NULL, sku TEXT, unit_price INTEGER NOT NULL CHECK(unit_price >= 0),
 quantity INTEGER NOT NULL CHECK(quantity > 0), line_total INTEGER NOT NULL CHECK(line_total >= 0)
);
CREATE TABLE IF NOT EXISTS stock_movements (
 id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES products(id), kind TEXT NOT NULL CHECK(kind IN ('opening','sale','restock','adjustment','sale_void')),
 quantity_delta INTEGER NOT NULL, stock_after INTEGER NOT NULL CHECK(stock_after >= 0), note TEXT NOT NULL DEFAULT '',
 sale_id INTEGER REFERENCES sales(id), created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_sales_created ON sales(created_at);
CREATE INDEX IF NOT EXISTS idx_items_product ON sale_items(product_id);
CREATE INDEX IF NOT EXISTS idx_movements_product_created ON stock_movements(product_id, created_at);
'''

def now_iso(): return datetime.now(timezone.utc).isoformat(timespec='seconds')
def date_bounds(start, end):
 zone=ZoneInfo(os.environ.get('CATAT_WARUNG_TIMEZONE','Asia/Jakarta'))
 a=datetime.combine(date.fromisoformat(start),datetime.min.time(),tzinfo=zone).astimezone(timezone.utc).isoformat(timespec='seconds')
 b=datetime.combine(date.fromisoformat(end)+timedelta(days=1),datetime.min.time(),tzinfo=zone).astimezone(timezone.utc).isoformat(timespec='seconds')
 return a,b
def connect():
 DB_PATH.parent.mkdir(parents=True, exist_ok=True)
 c=sqlite3.connect(DB_PATH, timeout=10, isolation_level=None, factory=TrackedConnection)
 c.row_factory=sqlite3.Row; c.execute('PRAGMA foreign_keys=ON'); c.execute('PRAGMA busy_timeout=10000')
 _OPEN_CONNECTIONS[id(c)]=c
 return c

def init_db():
 with DB_LOCK:
  c=connect()
  try: c.executescript(SCHEMA)
  finally: c.close()

def bad(message, status=400): raise APIError(message, status)
class APIError(Exception):
 def __init__(self, message, status=400): self.message, self.status = message, status

def obj(body):
 try: x=json.loads(body or b'{}')
 except (json.JSONDecodeError, UnicodeDecodeError): bad('JSON tidak valid.')
 if not isinstance(x,dict): bad('Isi permintaan harus berupa objek JSON.')
 return x

def text(v, field, required=True, limit=200):
 if v is None and not required: return ''
 if not isinstance(v,str): bad(f'{field} harus berupa teks.')
 v=v.strip()
 if required and not v: bad(f'{field} wajib diisi.')
 if len(v)>limit: bad(f'{field} maksimal {limit} karakter.')
 return v

def integer(v, field, minimum=0, maximum=10**9):
 if isinstance(v,bool) or not isinstance(v,int): bad(f'{field} harus bilangan bulat.')
 if v<minimum or v>maximum: bad(f'{field} harus antara {minimum} dan {maximum}.')
 return v

def iso_date(v, field):
 try: return date.fromisoformat(v).isoformat()
 except (ValueError, TypeError): bad(f'{field} harus tanggal YYYY-MM-DD.')

def parse_id(raw):
 try:
  n=int(raw)
  if n<=0: raise ValueError
  return n
 except (ValueError,TypeError): bad('ID tidak valid.')

def product_dict(r):
 return dict(id=r['id'], sku=r['sku'], name=r['name'], price=r['price'], stock=r['stock'], low_stock=r['low_stock'], active=bool(r['active']), created_at=r['created_at'], updated_at=r['updated_at'])

class Handler(BaseHTTPRequestHandler):
 server_version='CatatWarung/1.0'
 def log_message(self, fmt,*args): print('%s - %s' % (self.address_string(),fmt%args))
 def send_json(self, status, payload):
  raw=json.dumps(payload,ensure_ascii=False).encode()
  self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Content-Length',str(len(raw))); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.end_headers(); self.wfile.write(raw)
 def read_json(self):
  try: n=int(self.headers.get('Content-Length','0'))
  except ValueError: bad('Content-Length tidak valid.')
  if n>MAX_BODY: bad('Permintaan terlalu besar.',413)
  if n<0: bad('Panjang permintaan tidak valid.')
  return obj(self.rfile.read(n))
 def do_GET(self):
  try:
   u=urlparse(self.path); path=u.path
   if path=='/api/health': self.send_json(200,{'ok':True,'database':'sqlite'}); return
   if path.startswith('/api/'):
    if path=='/api/products': self.products_get(parse_qs(u.query)); return
    if path=='/api/sales': self.sales_get(parse_qs(u.query)); return
    if path=='/api/reports/summary': self.summary_get(parse_qs(u.query)); return
    if path=='/api/settings': self.settings_get(); return
    if path=='/api/backup': self.backup_get(); return
    if path=='/api/stock-movements': self.movements_get(parse_qs(u.query)); return
    if path=='/api/reports/products': self.product_report_get(parse_qs(u.query)); return
    bad('Endpoint tidak ditemukan.',404)
   file=(ROOT/'public'/('index.html' if path=='/' else path.lstrip('/'))).resolve()
   public=(ROOT/'public').resolve()
   if public not in file.parents and file!=public: bad('Tidak ditemukan.',404)
   if not file.is_file(): bad('Tidak ditemukan.',404)
   raw=file.read_bytes(); typ=mimetypes.guess_type(file.name)[0] or 'application/octet-stream'
   self.send_response(200); self.send_header('Content-Type',typ+'; charset=utf-8'); self.send_header('Content-Length',str(len(raw))); self.send_header('X-Content-Type-Options','nosniff'); self.end_headers(); self.wfile.write(raw)
  except APIError as e: self.send_json(e.status,{'error':e.message})
  except (sqlite3.Error,OSError) as e: close_open_connections(); self.send_json(500,{'error':'Kesalahan penyimpanan. Periksa log server.'}); print('GET error:',repr(e))
 def do_POST(self): self.mutate('POST')
 def do_PUT(self): self.mutate('PUT')
 def do_DELETE(self): self.mutate('DELETE')
 def mutate(self, method):
  try:
   path=urlparse(self.path).path
   if not path.startswith('/api/'): bad('Endpoint tidak ditemukan.',404)
   payload=self.read_json() if method!='DELETE' or self.headers.get('Content-Length') else {}
   if method=='POST' and path=='/api/products': self.product_create(payload); return
   if method=='PUT' and re.fullmatch(r'/api/products/\d+',path): self.product_update(parse_id(path.rsplit('/',1)[1]),payload); return
   if method=='DELETE' and re.fullmatch(r'/api/products/\d+',path): self.product_archive(parse_id(path.rsplit('/',1)[1])); return
   if method=='POST' and path=='/api/sales': self.sale_create(payload); return
   if method=='POST' and re.fullmatch(r'/api/sales/\d+/void',path): self.sale_void(parse_id(path.split('/')[-2]),payload); return
   if method=='POST' and re.fullmatch(r'/api/products/\d+/restock',path): self.restock(parse_id(path.split('/')[-2]),payload); return
   if method=='POST' and re.fullmatch(r'/api/products/\d+/adjust',path): self.adjust_stock(parse_id(path.split('/')[-2]),payload); return
   if method=='PUT' and path=='/api/settings': self.settings_put(payload); return
   bad('Endpoint tidak ditemukan.',404)
  except APIError as e: self.send_json(e.status,{'error':e.message})
  except sqlite3.IntegrityError as e:
   close_open_connections()
   msg='SKU sudah digunakan.' if 'products.sku' in str(e) else 'Data tidak dapat disimpan karena terkait dengan catatan lain.'
   self.send_json(409,{'error':msg})
  except (sqlite3.Error,OSError) as e: close_open_connections(); self.send_json(500,{'error':'Kesalahan penyimpanan. Periksa log server.'}); print('mutation error:',repr(e))
 def products_get(self, q):
  active=q.get('active',['1'])[0]
  if active not in ('0','1','all'): bad('Parameter active tidak valid.')
  search=q.get('q',[''])[0].strip()
  if len(search)>120: bad('Pencarian maksimal 120 karakter.')
  sql='SELECT * FROM products WHERE (?="all" OR active=?) AND (name LIKE ? OR COALESCE(sku,"") LIKE ?) ORDER BY active DESC,name COLLATE NOCASE'
  with DB_LOCK:
   c=connect(); rows=c.execute(sql,(active, int(active) if active!='all' else 1, f'%{search}%', f'%{search}%')).fetchall(); c.close()
  self.send_json(200,{'products':[product_dict(r) for r in rows]})
 def product_create(self,p):
  name=text(p.get('name'),'Nama barang',limit=120); sku=text(p.get('sku'),'SKU',False,40).upper() or None
  price=integer(p.get('price'),'Harga',0,10**12); stock=integer(p.get('stock',0),'Stok',0,10**9); low=integer(p.get('low_stock',3),'Batas stok menipis',0,10**9); ts=now_iso()
  with DB_LOCK:
   c=connect(); c.execute('BEGIN IMMEDIATE')
   if sku and c.execute('SELECT 1 FROM products WHERE sku=?',(sku,)).fetchone(): c.rollback(); c.close(); bad('SKU sudah digunakan.',409)
   cur=c.execute('INSERT INTO products(sku,name,price,stock,low_stock,active,created_at,updated_at) VALUES(?,?,?,?,?,1,?,?)',(sku,name,price,stock,low,ts,ts)); pid=cur.lastrowid
   if stock: c.execute("INSERT INTO stock_movements(product_id,kind,quantity_delta,stock_after,note,created_at) VALUES(?,'opening',?,?,?,?)",(pid,stock,stock,'Stok awal',ts))
   row=c.execute('SELECT * FROM products WHERE id=?',(pid,)).fetchone(); c.commit(); c.close()
  self.send_json(201,{'product':product_dict(row)})
 def product_update(self,pid,p):
  name=text(p.get('name'),'Nama barang',limit=120); sku=text(p.get('sku'),'SKU',False,40).upper() or None; price=integer(p.get('price'),'Harga',0,10**12); low=integer(p.get('low_stock',3),'Batas stok menipis',0,10**9)
  with DB_LOCK:
   c=connect(); cur=c.execute('UPDATE products SET name=?,sku=?,price=?,low_stock=?,updated_at=? WHERE id=? AND active=1',(name,sku,price,low,now_iso(),pid))
   row=c.execute('SELECT * FROM products WHERE id=?',(pid,)).fetchone(); c.close()
  if not row: bad('Barang tidak ditemukan atau sudah diarsipkan.',404)
  self.send_json(200,{'product':product_dict(row)})
 def product_archive(self,pid):
  with DB_LOCK:
   c=connect(); cur=c.execute('UPDATE products SET active=0,updated_at=? WHERE id=? AND active=1',(now_iso(),pid)); c.close()
  if not cur.rowcount: bad('Barang tidak ditemukan atau sudah diarsipkan.',404)
  self.send_json(200,{'ok':True})
 def sale_create(self,p):
  raw=p.get('items')
  if not isinstance(raw,list) or not raw or len(raw)>100: bad('Penjualan perlu 1–100 baris barang.')
  items=[]
  for x in raw:
   if not isinstance(x,dict): bad('Baris barang tidak valid.')
   items.append((integer(x.get('product_id'),'ID barang',1),integer(x.get('quantity'),'Jumlah',1,10**6)))
  if len({i for i,q in items})!=len(items): bad('Barang yang sama tidak boleh muncul dua kali; gabungkan jumlahnya.')
  note=text(p.get('note',''),'Catatan',False,300); ts=now_iso(); receipt='CW-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f')
  with DB_LOCK:
   c=connect(); c.execute('BEGIN IMMEDIATE'); resolved=[]
   for pid,qty in items:
    r=c.execute('SELECT * FROM products WHERE id=? AND active=1',(pid,)).fetchone()
    if not r: c.rollback(); c.close(); bad(f'Barang #{pid} tidak ditemukan atau tidak aktif.',404)
    if r['stock']<qty: c.rollback(); c.close(); bad(f'Stok {r["name"]} tidak cukup (tersedia {r["stock"]}).',409)
    resolved.append((r,qty))
   total=sum(r['price']*qty for r,qty in resolved)
   if total>10**15: c.rollback(); c.close(); bad('Total transaksi terlalu besar.')
   sid=c.execute('INSERT INTO sales(receipt_no,total,note,created_at) VALUES(?,?,?,?)',(receipt,total,note,ts)).lastrowid
   saved=[]
   for r,qty in resolved:
    newstock=r['stock']-qty; line=r['price']*qty
    c.execute('UPDATE products SET stock=?,updated_at=? WHERE id=?',(newstock,ts,r['id']))
    c.execute('INSERT INTO sale_items(sale_id,product_id,product_name,sku,unit_price,quantity,line_total) VALUES(?,?,?,?,?,?,?)',(sid,r['id'],r['name'],r['sku'],r['price'],qty,line))
    c.execute("INSERT INTO stock_movements(product_id,kind,quantity_delta,stock_after,note,sale_id,created_at) VALUES(?,'sale',?,?,?,?,?)",(r['id'],-qty,newstock,receipt,sid,ts))
    saved.append({'product_id':r['id'],'name':r['name'],'quantity':qty,'unit_price':r['price'],'line_total':line,'stock_after':newstock})
   c.commit(); c.close()
  self.send_json(201,{'sale':{'id':sid,'receipt_no':receipt,'total':total,'note':note,'created_at':ts,'items':saved}})
 def sales_get(self,q):
  start=iso_date(q.get('from',[date.today().isoformat()])[0],'Tanggal awal'); end=iso_date(q.get('to',[date.today().isoformat()])[0],'Tanggal akhir')
  if start>end: bad('Tanggal awal tidak boleh melewati tanggal akhir.')
  lower,upper=date_bounds(start,end)
  with DB_LOCK:
   c=connect(); rows=c.execute('SELECT * FROM sales WHERE created_at>=? AND created_at<? ORDER BY id DESC LIMIT 500',(lower,upper)).fetchall(); result=[]
   for r in rows:
    its=c.execute('SELECT product_id,product_name,sku,unit_price,quantity,line_total FROM sale_items WHERE sale_id=? ORDER BY id',(r['id'],)).fetchall(); result.append({'id':r['id'],'receipt_no':r['receipt_no'],'total':r['total'],'note':r['note'],'created_at':r['created_at'],'voided_at':r['voided_at'],'void_reason':r['void_reason'],'items':[dict(x) for x in its]})
   c.close()
  self.send_json(200,{'sales':result,'limit':500})
 def summary_get(self,q):
  start=iso_date(q.get('from',[date.today().isoformat()])[0],'Tanggal awal'); end=iso_date(q.get('to',[date.today().isoformat()])[0],'Tanggal akhir')
  if start>end: bad('Tanggal awal tidak boleh melewati tanggal akhir.')
  lower,upper=date_bounds(start,end)
  with DB_LOCK:
   c=connect(); row=c.execute('SELECT COUNT(*) count,COALESCE(SUM(total),0) revenue FROM sales WHERE voided_at IS NULL AND created_at>=? AND created_at<?',(lower,upper)).fetchone(); qty=c.execute('SELECT COALESCE(SUM(si.quantity),0) qty FROM sale_items si JOIN sales s ON s.id=si.sale_id WHERE s.voided_at IS NULL AND s.created_at>=? AND s.created_at<?',(lower,upper)).fetchone()['qty']; low=c.execute('SELECT COUNT(*) FROM products WHERE active=1 AND stock<=low_stock').fetchone()[0]; c.close()
  self.send_json(200,{'from':start,'to':end,'transactions':row['count'],'revenue':row['revenue'],'items_sold':qty,'low_stock_products':low})
 def product_report_get(self,q):
  start=iso_date(q.get('from',[date.today().isoformat()])[0],'Tanggal awal'); end=iso_date(q.get('to',[date.today().isoformat()])[0],'Tanggal akhir')
  if start>end: bad('Tanggal awal tidak boleh melewati tanggal akhir.')
  lower,upper=date_bounds(start,end)
  with DB_LOCK:
   c=connect()
   rows=c.execute("""SELECT si.product_id,si.product_name,si.sku,
    SUM(si.quantity) quantity,SUM(si.line_total) revenue,COUNT(DISTINCT s.id) transactions
    FROM sale_items si JOIN sales s ON s.id=si.sale_id
    WHERE s.voided_at IS NULL AND s.created_at>=? AND s.created_at<?
    GROUP BY si.product_id,si.product_name,si.sku
    ORDER BY revenue DESC,quantity DESC,si.product_name COLLATE NOCASE LIMIT 500""",(lower,upper)).fetchall()
   c.close()
  self.send_json(200,{'from':start,'to':end,'products':[dict(r) for r in rows]})
 def movements_get(self,q):
  raw=q.get('product_id',[None])[0]
  try: limit=integer(int(q.get('limit',['100'])[0]),'Limit',1,500)
  except ValueError: bad('Limit harus bilangan bulat.')
  with DB_LOCK:
   c=connect()
   if raw: rows=c.execute('SELECT m.*,p.name FROM stock_movements m JOIN products p ON p.id=m.product_id WHERE m.product_id=? ORDER BY m.id DESC LIMIT ?',(parse_id(raw),limit)).fetchall()
   else: rows=c.execute('SELECT m.*,p.name FROM stock_movements m JOIN products p ON p.id=m.product_id ORDER BY m.id DESC LIMIT ?',(limit,)).fetchall()
   c.close()
  self.send_json(200,{'movements':[dict(r) for r in rows]})
 def restock(self,pid,p):
  qty=integer(p.get('quantity'),'Jumlah penerimaan',1,10**9); note=text(p.get('note',''),'Catatan',False,300) or 'Penerimaan stok'; ts=now_iso()
  with DB_LOCK:
   c=connect(); c.execute('BEGIN IMMEDIATE'); r=c.execute('SELECT * FROM products WHERE id=? AND active=1',(pid,)).fetchone()
   if not r: c.rollback(); c.close(); bad('Barang tidak ditemukan atau sudah diarsipkan.',404)
   n=r['stock']+qty
   if n>10**9: c.rollback(); c.close(); bad('Stok akan melebihi batas sistem.')
   c.execute('UPDATE products SET stock=?,updated_at=? WHERE id=?',(n,ts,pid)); c.execute("INSERT INTO stock_movements(product_id,kind,quantity_delta,stock_after,note,created_at) VALUES(?,'restock',?,?,?,?)",(pid,qty,n,note,ts)); c.commit(); c.close()
  self.send_json(200,{'ok':True,'stock':n})
 def adjust_stock(self,pid,p):
  target=integer(p.get('stock'),'Stok baru',0,10**9)
  note=text(p.get('note'),'Alasan penyesuaian',True,300)
  ts=now_iso()
  with DB_LOCK:
   c=connect(); c.execute('BEGIN IMMEDIATE')
   r=c.execute('SELECT * FROM products WHERE id=? AND active=1',(pid,)).fetchone()
   if not r: c.rollback(); c.close(); bad('Barang tidak ditemukan atau sudah diarsipkan.',404)
   delta=target-r['stock']
   if not delta: c.rollback(); c.close(); bad('Stok baru sama dengan stok saat ini.')
   c.execute('UPDATE products SET stock=?,updated_at=? WHERE id=?',(target,ts,pid))
   c.execute("INSERT INTO stock_movements(product_id,kind,quantity_delta,stock_after,note,created_at) VALUES(?,'adjustment',?,?,?,?)",(pid,delta,target,note,ts))
   c.commit(); c.close()
  self.send_json(200,{'ok':True,'stock':target,'quantity_delta':delta})
 def sale_void(self,sid,p):
  note=text(p.get('reason'),'Alasan pembatalan',True,300); ts=now_iso()
  with DB_LOCK:
   c=connect(); c.execute('BEGIN IMMEDIATE'); sale=c.execute('SELECT * FROM sales WHERE id=?',(sid,)).fetchone()
   if not sale: c.rollback(); c.close(); bad('Transaksi tidak ditemukan.',404)
   if sale['voided_at']: c.rollback(); c.close(); bad('Transaksi sudah dibatalkan.',409)
   items=c.execute('SELECT * FROM sale_items WHERE sale_id=?',(sid,)).fetchall()
   for it in items:
    if it['product_id'] is None: continue
    prod=c.execute('SELECT * FROM products WHERE id=?',(it['product_id'],)).fetchone()
    if not prod: continue
    n=prod['stock']+it['quantity']
    if n>10**9: c.rollback(); c.close(); bad('Stok melewati batas sistem.')
    c.execute('UPDATE products SET stock=?,updated_at=? WHERE id=?',(n,ts,prod['id']))
    c.execute("INSERT INTO stock_movements(product_id,kind,quantity_delta,stock_after,note,sale_id,created_at) VALUES(?,'sale_void',?,?,?,?,?)",(prod['id'],it['quantity'],n,note,sid,ts))
   c.execute('UPDATE sales SET voided_at=?,void_reason=? WHERE id=?',(ts,note,sid)); c.commit(); c.close()
  self.send_json(200,{'ok':True,'voided_at':ts})
 def backup_get(self):
  with DB_LOCK:
   c=connect(); products=[product_dict(r) for r in c.execute('SELECT * FROM products ORDER BY id').fetchall()]; sales=[]
   for r in c.execute('SELECT * FROM sales ORDER BY id').fetchall():
    its=c.execute('SELECT product_id,product_name,sku,unit_price,quantity,line_total FROM sale_items WHERE sale_id=? ORDER BY id',(r['id'],)).fetchall(); sales.append({'id':r['id'],'receipt_no':r['receipt_no'],'total':r['total'],'note':r['note'],'created_at':r['created_at'],'voided_at':r['voided_at'],'void_reason':r['void_reason'],'items':[dict(x) for x in its]})
   movements=[dict(r) for r in c.execute('SELECT m.*,p.name FROM stock_movements m JOIN products p ON p.id=m.product_id ORDER BY m.id').fetchall()]; settings={r['key']:r['value'] for r in c.execute('SELECT key,value FROM app_settings').fetchall()}; c.close()
  self.send_json(200,{'exported_at':now_iso(),'products':products,'sales':sales,'stock_movements':movements,'settings':settings})
 def settings_get(self):
  with DB_LOCK:
   c=connect(); rows=c.execute('SELECT key,value FROM app_settings').fetchall(); c.close()
  s={r['key']:r['value'] for r in rows}; self.send_json(200,{'settings':{'theme':s.get('theme','system'),'language':s.get('language','id'),'low_stock_alert':s.get('low_stock_alert','true')=='true'}})
 def settings_put(self,p):
  theme=p.get('theme'); lang=p.get('language'); alert=p.get('low_stock_alert')
  if theme not in ('system','light','dark'): bad('Tema tidak valid.')
  if lang not in ('id','en'): bad('Bahasa tidak valid.')
  if not isinstance(alert,bool): bad('Pengaturan notifikasi stok harus boolean.')
  with DB_LOCK:
   c=connect(); c.executemany('INSERT INTO app_settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',[('theme',theme),('language',lang),('low_stock_alert','true' if alert else 'false')]); c.close()
  self.send_json(200,{'settings':{'theme':theme,'language':lang,'low_stock_alert':alert}})

def main():
 init_db(); print(f'Catat Warung siap di http://{HOST}:{PORT}'); print(f'Database: {DB_PATH}')
 ThreadingHTTPServer((HOST,PORT),Handler).serve_forever()
if __name__=='__main__': main()

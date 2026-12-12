import json, os, tempfile, threading, unittest, urllib.error, urllib.request
from pathlib import Path

class AppTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory(); os.environ['CATAT_WARUNG_DB']=str(Path(cls.tmp.name)/'test.sqlite3'); os.environ['CATAT_WARUNG_PORT']='0'
  import sys; sys.path.insert(0,str(Path(__file__).resolve().parents[1])); import server
  cls.s=server; server.init_db(); cls.http=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler); cls.port=cls.http.server_address[1]; cls.thread=threading.Thread(target=cls.http.serve_forever,daemon=True); cls.thread.start(); cls.base=f'http://127.0.0.1:{cls.port}'
 @classmethod
 def tearDownClass(cls): cls.http.shutdown(); cls.http.server_close(); cls.tmp.cleanup()
 def req(self,path,method='GET',data=None):
  raw=json.dumps(data).encode() if data is not None else None; req=urllib.request.Request(self.base+path,data=raw,method=method,headers={'Content-Type':'application/json'} if raw else {})
  try:
   with urllib.request.urlopen(req) as r: return r.status,json.loads(r.read())
  except urllib.error.HTTPError as e: return e.code,json.loads(e.read())
 def setUp(self):
  with self.s.DB_LOCK:
   c=self.s.connect()
   for t in ('stock_movements','sale_items','sales','products','app_settings'): c.execute(f'DELETE FROM {t}')
   c.close()
 def test_product_persists_and_invalid_rejected(self):
  code,r=self.req('/api/products','POST',{'name':'Beras','sku':'brs1','price':15000,'stock':10,'low_stock':2}); self.assertEqual(code,201); pid=r['product']['id']
  self.assertEqual(self.req('/api/products')[1]['products'][0]['stock'],10)
  self.assertEqual(self.req('/api/products','POST',{'name':'Salah','price':1.5,'stock':2})[0],400)
  self.assertEqual(self.req('/api/products','POST',{'name':'Duplikat','sku':'BRS1','price':5,'stock':0})[0],409)
 def test_sale_stock_snapshot_history_void_and_report(self):
  pid=self.req('/api/products','POST',{'name':'Teh','price':5000,'stock':5})[1]['product']['id']
  code,sale=self.req('/api/sales','POST',{'items':[{'product_id':pid,'quantity':2}]}); self.assertEqual(code,201); sid=sale['sale']['id']; self.assertEqual(sale['sale']['total'],10000)
  self.assertEqual(self.req('/api/products')[1]['products'][0]['stock'],3)
  self.req(f'/api/products/{pid}','PUT',{'name':'Teh hijau','sku':'','price':7000,'low_stock':3})
  rows=self.req('/api/sales?from=2000-01-01&to=2099-12-31')[1]['sales']; self.assertEqual(rows[0]['items'][0]['product_name'],'Teh'); self.assertEqual(rows[0]['items'][0]['unit_price'],5000)
  self.assertEqual(self.req('/api/sales','POST',{'items':[{'product_id':pid,'quantity':4}]})[0],409)
  self.assertEqual(self.req(f'/api/sales/{sid}/void','POST',{'reason':'Salah input'})[0],200)
  self.assertEqual(self.req('/api/products')[1]['products'][0]['stock'],5)
  summary=self.req('/api/reports/summary?from=2000-01-01&to=2099-12-31')[1]; self.assertEqual(summary['transactions'],0); self.assertEqual(summary['revenue'],0)
  self.assertEqual(self.req(f'/api/sales/{sid}/void','POST',{'reason':'dobel'})[0],409)
 def test_sale_rolls_back_all_lines_when_one_invalid_stock(self):
  p1=self.req('/api/products','POST',{'name':'A','price':100,'stock':10})[1]['product']['id']; p2=self.req('/api/products','POST',{'name':'B','price':100,'stock':1})[1]['product']['id']
  code,_=self.req('/api/sales','POST',{'items':[{'product_id':p1,'quantity':2},{'product_id':p2,'quantity':2}]}); self.assertEqual(code,409)
  self.assertEqual([p['stock'] for p in self.req('/api/products')[1]['products']],[10,1])
  self.assertEqual(self.req('/api/sales?from=2000-01-01&to=2099-12-31')[1]['sales'],[])
 def test_restock_archive_and_settings(self):
  pid=self.req('/api/products','POST',{'name':'Mie','price':3000,'stock':0})[1]['product']['id']
  self.assertEqual(self.req(f'/api/products/{pid}/restock','POST',{'quantity':12,'note':'Kulakan'})[1]['stock'],12)
  self.assertEqual(self.req('/api/stock-movements')[1]['movements'][0]['kind'],'restock')
  self.assertEqual(self.req('/api/settings','PUT',{'theme':'dark','language':'en','low_stock_alert':True})[0],200)
  self.assertEqual(self.req('/api/settings')[1]['settings']['language'],'en')
  self.assertEqual(self.req(f'/api/products/{pid}','DELETE')[0],200); self.assertEqual(self.req('/api/products')[1]['products'],[])
 def test_product_sales_report_and_audited_stock_adjustment(self):
  pid=self.req('/api/products','POST',{'name':'Kopi','price':7000,'stock':8})[1]['product']['id']
  self.req('/api/sales','POST',{'items':[{'product_id':pid,'quantity':3}]})
  report=self.req('/api/reports/products?from=2000-01-01&to=2099-12-31')[1]['products']
  self.assertEqual(report[0]['quantity'],3); self.assertEqual(report[0]['revenue'],21000)
  code,result=self.req(f'/api/products/{pid}/adjust','POST',{'stock':4,'note':'Hitung fisik'})
  self.assertEqual(code,200); self.assertEqual(result['quantity_delta'],-1)
  product=self.req('/api/products')[1]['products'][0]; self.assertEqual(product['stock'],4)
  movement=self.req(f'/api/stock-movements?product_id={pid}')[1]['movements'][0]
  self.assertEqual(movement['kind'],'adjustment'); self.assertEqual(movement['quantity_delta'],-1); self.assertEqual(movement['note'],'Hitung fisik')
  self.assertEqual(self.req(f'/api/products/{pid}/adjust','POST',{'stock':4,'note':'Tidak berubah'})[0],400)
  self.assertEqual(self.req(f'/api/products/{pid}/adjust','POST',{'stock':10,'note':''})[0],400)
  self.assertEqual(self.req('/api/reports/products?from=2099-01-02&to=2099-01-01')[0],400)
 def test_local_day_date_bounds_use_store_timezone(self):
  lower,upper=self.s.date_bounds('2026-01-01','2026-01-01')
  self.assertEqual(lower,'2025-12-31T17:00:00+00:00')
  self.assertEqual(upper,'2026-01-01T17:00:00+00:00')
 def test_backup_contains_product_sales_and_movements(self):
  pid=self.req('/api/products','POST',{'name':'Susu','price':4000,'stock':5})[1]['product']['id']
  self.req('/api/sales','POST',{'items':[{'product_id':pid,'quantity':1}]})
  code,b=self.req('/api/backup'); self.assertEqual(code,200)
  self.assertEqual(len(b['products']),1); self.assertEqual(len(b['sales']),1); self.assertGreaterEqual(len(b['stock_movements']),2)
 def test_bad_date_and_json(self):
  self.assertEqual(self.req('/api/sales?from=bad&to=bad')[0],400)
  req=urllib.request.Request(self.base+'/api/products',data=b'{bad',method='POST',headers={'Content-Type':'application/json'})
  try: urllib.request.urlopen(req)
  except urllib.error.HTTPError as e: self.assertEqual(e.code,400)

if __name__=='__main__': unittest.main(verbosity=2)

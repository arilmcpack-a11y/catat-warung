from pathlib import Path
import re, unittest
ROOT=Path(__file__).resolve().parents[1]
HTML=(ROOT/'public'/'index.html').read_text()
JS=(ROOT/'public'/'app.js').read_text()
class FrontendContractTests(unittest.TestCase):
 def test_all_static_selectors_exist(self):
  ids=set(re.findall(r'id="([^"]+)"',HTML)); refs=set(re.findall(r"\$\('#([^']+)'\)",JS))
  refs={x for x in refs if ' ' not in x}
  missing=refs-ids
  missing.discard('tabs')
  self.assertFalse(missing, f'JS references missing HTML IDs: {sorted(missing)}')
 def test_translations_cover_ui_keys(self):
  match=re.search(r'const dict=\{id:\{(.*?)\},en:\{(.*?)\}\};',JS)
  self.assertIsNotNone(match)
  idkeys=set(re.findall(r"(?:^|,)([A-Za-z][A-Za-z0-9]*):",match.group(1))); enkeys=set(re.findall(r"(?:^|,)([A-Za-z][A-Za-z0-9]*):",match.group(2)))
  self.assertEqual(idkeys,enkeys)
 def test_interface_writes_to_backend_not_localstorage_for_records(self):
  self.assertIn("api('/api/products'",JS); self.assertIn("api('/api/sales'",JS)
  self.assertIn('/api/reports/products',JS)
  self.assertIn('data-adjust',JS)
  self.assertNotIn("localStorage.setItem('products'",JS)
  self.assertIn("if(!r.ok)throw new Error",JS)
if __name__=='__main__': unittest.main(verbosity=2)

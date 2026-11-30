import tempfile
import unittest
from pathlib import Path
from export_schema_final_001 import verify_toc, verify_sql, output_once, extension_prelude, add_extensions, CHECKPOINT_EXTENSIONS

TOC = b'; Archive created\n1; 2615 100 SCHEMA - sirasa postgres\n2; 1259 101 TABLE sirasa examinations postgres\n3; 1259 102 TABLE sirasa examination_records postgres\n4; 1255 103 FUNCTION sirasa test() postgres\n'
SQL = b'CREATE SCHEMA sirasa;\nCREATE TABLE sirasa.examination_records (id bigint);\n'
NAMES = ['examinations', 'examination_records']

class ExportTests(unittest.TestCase):
    def test_toc(self): self.assertEqual(verify_toc(TOC, NAMES), 2)
    def test_toc_missing(self):
        with self.assertRaises(RuntimeError): verify_toc(TOC, NAMES+['patients'])
    def test_toc_data(self):
        for entry in [b'TABLE DATA sirasa examinations postgres', b'SEQUENCE SET sirasa id_seq postgres', b'MATERIALIZED VIEW DATA sirasa m postgres', b'BLOBS - BLOBS postgres']:
            with self.subTest(entry=entry), self.assertRaises(RuntimeError): verify_toc(TOC+b'5; 0 1 '+entry+b'\n', NAMES)
    def test_sql(self): verify_sql(SQL+b'CREATE FUNCTION test() RETURNS void AS $$ BEGIN\nINSERT INTO sirasa.examination_records VALUES (1);\nEND; $$ LANGUAGE plpgsql;\n')
    def test_copy(self):
        with self.assertRaises(RuntimeError): verify_sql(SQL+b'COPY sirasa.examination_records (id) FROM stdin;\n')
    def test_seq(self):
        with self.assertRaises(RuntimeError): verify_sql(SQL+b"SELECT pg_catalog.setval('sirasa.seq', 50, true);\n")
    def test_missing_exam(self):
        with self.assertRaises(RuntimeError): verify_sql(b'CREATE SCHEMA sirasa;')
    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'schema.sql'; output_once(p, SQL)
            with self.assertRaises(FileExistsError): output_once(p,b'bad')
            self.assertEqual(p.read_bytes(), SQL)

class ExtensionTests(unittest.TestCase):
    def test_exact_inventory(self):
        self.assertIn(b"VERSION '1.4'", extension_prelude(list(CHECKPOINT_EXTENSIONS)))
    def test_unknown(self):
        with self.assertRaises(RuntimeError): extension_prelude(list(CHECKPOINT_EXTENSIONS)+[('other','1','public')])
    def test_missing(self):
        with self.assertRaises(RuntimeError): extension_prelude([('plpgsql','1.0','pg_catalog')])
    def test_wrong_version(self):
        with self.assertRaises(RuntimeError): extension_prelude([('pgcrypto','1.3','public'),('btree_gist','1.8','public'),('plpgsql','1.0','pg_catalog')])
    def test_wrong_schema(self):
        with self.assertRaises(RuntimeError): extension_prelude([('pgcrypto','1.4','sirasa'),('btree_gist','1.8','public'),('plpgsql','1.0','pg_catalog')])
    def test_order_and_preservation(self):
        prefix=b"\\restrict xyz\nSET statement_timeout = 0;\n"
        data=add_extensions(prefix+SQL+b'\\unrestrict xyz\n',list(CHECKPOINT_EXTENSIONS))
        verify_sql(data)
        self.assertTrue(data.startswith(prefix))
        self.assertTrue(data.endswith(SQL+b'\\unrestrict xyz\n'))
        self.assertLess(data.index(b'CREATE EXTENSION IF NOT EXISTS btree_gist'),data.index(b'CREATE SCHEMA sirasa'))
        self.assertIn(b'RAISE EXCEPTION',data)
    def test_duplicate_extension(self):
        with self.assertRaises(RuntimeError): add_extensions(b'CREATE EXTENSION pgcrypto;\n'+SQL,list(CHECKPOINT_EXTENSIONS))
    def test_duplicate_schema(self):
        with self.assertRaises(RuntimeError): add_extensions(SQL+SQL,list(CHECKPOINT_EXTENSIONS))
    def test_missing_schema(self):
        with self.assertRaises(RuntimeError): add_extensions(b'-- no schema',list(CHECKPOINT_EXTENSIONS))

if __name__=='__main__': unittest.main()

"""Run with: python -m unittest"""

import io
import os
import runpy
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from unittest import mock

# Must be set before importing the app, so tests never touch the real datapulse.db
TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["DATAPULSE_DB"] = os.path.join(TMP.name, "test.db")

import pandas as pd
from flask import Flask

import app as datapulse
from database import ENGINE
from pipeline.cleaning import clean_columns, infer_types, slug
from pipeline.quality import QualityEngine, column_kind

datapulse.UPLOAD_DIR = os.path.join(TMP.name, "uploads")
os.makedirs(datapulse.UPLOAD_DIR)


def tearDownModule():
    ENGINE.dispose()
    TMP.cleanup()


def rows(query):
    with closing(sqlite3.connect(os.environ["DATAPULSE_DB"])) as conn:
        return conn.execute(query).fetchall()


class AppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        datapulse.init_db()
        cls.client = datapulse.app.test_client()

    def upload(self, name, content, status=200):
        if isinstance(content, str):
            content = content.encode("utf-8")
        response = self.client.post("/api/upload", data={"file": (io.BytesIO(content), name)})
        self.assertEqual(response.status_code, status, response.get_json())
        return response.get_json()

    def get(self, path, source=None):
        return self.client.get(path, query_string={"source_id": source} if source else None).get_json()

    def sql(self, query):
        response = self.client.post("/api/sql", json={"query": query})
        return response.status_code, response.get_json()


class TypeDetectionTest(unittest.TestCase):
    def check(self, values, expected):
        typed, _ = infer_types(pd.DataFrame({"c": values}, dtype=object))
        result = typed["c"]
        if pd.api.types.is_datetime64_any_dtype(result):
            result = result.dt.strftime("%Y-%m-%d %H:%M")
        self.assertEqual(result.tolist(), expected)

    def test_numbers(self):
        self.check(["1", " 2 "], [1, 2])
        self.check(["1.5", "-2"], [1.5, -2])
        self.check(["1e-05"], [0.00001])
        self.check(["10,50", "1.234,56", "-3"], [10.5, 1234.56, -3])
        self.check(["1.234.567,89"], [1234567.89])
        self.check(["0,500", "1,250"], [0.5, 1.25])

    def test_codes_and_ambiguous_values_stay_text(self):
        for values in (
            ["01310", "4001"],                # CEP
            ["1234567890123456789"],          # too long for a float
            ["+5511999999999"],               # phone
            ["12E5", "34E7"],                 # product codes that look like exponents
            ["1,234", "5,678"],               # 1.234 or 1234?
            ["1,5", "1.5"],                   # mixed styles
            ["10", "N/D"],
        ):
            with self.subTest(values):
                self.check(values, values)

    def test_dates(self):
        self.check(["05/03/2025", "13/03/2025"], ["2025-03-05 00:00", "2025-03-13 00:00"])
        self.check(["05/03/2025 9:07"], ["2025-03-05 09:07"])
        self.check(["03/05/2025", "03/13/2025"], ["2025-03-05 00:00", "2025-03-13 00:00"])  # US column
        self.check(["2025-03-05T10:00:00Z", "05-03-2025"], ["2025-03-05 10:00", "2025-03-05 00:00"])

    def test_doubtful_dates_stay_text(self):
        for values in (["2025-03-05", "pendente"], ["13/03/2025", "03/13/2025"], ["2025-03-05T23:00:00-03:00"]):
            with self.subTest(values):
                self.check(values, values)

    def test_rare_invalid_date_is_flagged(self):
        typed, issues = infer_types(pd.DataFrame({"dia": ["2025-03-05"] * 99 + ["31/02/2025"]}))
        self.assertTrue(pd.isna(typed["dia"].iloc[-1]))
        self.assertEqual(issues.iloc[-1], "invalid dia; ")
        self.assertEqual((issues != "").sum(), 1)

    def test_empty_values(self):
        self.check([None, "  "], [None, None])
        self.assertEqual(len(infer_types(pd.DataFrame({"c": []}))[0]), 0)


class PipelineTest(AppTest):
    def test_column_name_does_not_turn_text_into_dates(self):
        self.upload("cand.csv", "id,candidate_name,updated_by,order_date\n1,Ana,joao,20250305\n")
        self.assertEqual(rows("SELECT candidate_name, updated_by, order_date FROM silver_cand"), [("Ana", "joao", 20250305)])

    def test_brazilian_excel_csv(self):
        content = "id;cidade;valor;data;cep\n1;São Paulo;1.234,50;05/03/2025;01310\n2;Brasília;10,00;13/03/2025;70040\n"
        expected = [("São Paulo", 1234.5, "2025-03-05", "01310"), ("Brasília", 10.0, "2025-03-13", "70040")]
        for encoding in ("cp1252", "utf-8", "utf-8-sig"):
            with self.subTest(encoding):
                self.upload("br.csv", content.encode(encoding))
                self.assertEqual(rows("SELECT cidade, valor, DATE(data), cep FROM silver_br ORDER BY id"), expected)
                self.assertEqual(rows("SELECT id, valor, data FROM bronze_br")[0], ("1", "1.234,50", "05/03/2025"))

        quality = self.client.get("/api/quality").get_json()["by_table"]
        self.assertEqual(next(q["consistency"] for q in quality if q["table"] == "silver_br"), 100)

    def test_rows_longer_than_header_are_rejected(self):
        error = self.upload("torto.csv", "id,valor\n1,10,50\n2,20,00\n", status=400)["error"]
        self.assertIn("mais colunas que o cabeçalho", error)

    def test_suspicious_values_are_flagged_not_changed(self):
        lines = [f"{i},2,10" for i in range(1, 1000)] + ["1000,90000,10", "1001,1,-100"]
        self.upload("vendas.csv", "id,quantity,amount\n" + "\n".join(lines))
        self.assertEqual(
            rows("SELECT quantity, amount, _issues FROM silver_vendas WHERE _issues != '' ORDER BY id"),
            [(90000, 10, "extreme quantity"), (1, -100, "negative amount")],
        )
        alerts = rows("SELECT message FROM alerts WHERE table_name = 'silver_vendas' AND severity = 'warning'")
        self.assertIn("2 suspicious rows", alerts[0][0])

    def test_missing_email_stays_null(self):
        self.upload("contatos.csv", "id,email\n1,ANA@X.COM\n2,\n")
        self.assertEqual(rows("SELECT email FROM silver_contatos ORDER BY id"), [("ana@x.com",), (None,)])

    def test_demo_revenue_only_counts_valid_sales(self):
        result = self.client.post("/api/demo/load").get_json()
        self.assertTrue(result["success"], result)
        valid = "_issues = '' AND status NOT IN ('cancelled', 'returned')"
        count, total, recomputed = rows(
            f"SELECT COUNT(*), SUM(total), SUM(quantity * unit_price) FROM silver_raw_orders WHERE {valid}")[0]
        self.assertAlmostEqual(total, recomputed, delta=1)
        self.assertLess(total / count, 15000)  # at most 5 units of R$ 3,000
        for query in (
            "SELECT revenue, total_orders FROM gold_sales_summary",
            "SELECT SUM(revenue), SUM(total_orders) FROM gold_daily_revenue",
            "SELECT SUM(total_spent), SUM(total_orders) FROM gold_customer_segments",
            "SELECT SUM(revenue), SUM(times_ordered) FROM gold_product_performance",
        ):
            with self.subTest(query):
                revenue, orders = rows(query)[0]
                self.assertAlmostEqual(revenue, total, delta=1)
                self.assertEqual(orders, count)
        self.assertEqual(rows("SELECT COUNT(*) FROM silver_raw_orders WHERE order_date IS NULL"), [(0,)])
        self.assertEqual(rows("SELECT unique_customers FROM gold_sales_summary"),
                         rows(f"SELECT COUNT(DISTINCT customer_id) FROM silver_raw_orders WHERE {valid}"))

        # Re-running must give the same result
        self.client.post("/api/pipeline/run", json={})
        self.assertAlmostEqual(rows("SELECT SUM(revenue) FROM gold_daily_revenue")[0][0], total, delta=1)


class UploadTest(AppTest):
    def test_names(self):
        self.assertEqual(slug("Vendas Março (1)"), "vendas_marco_1")
        self.assertEqual(slug("日本"), "dados")
        self.assertEqual(clean_columns(["Total Value", "total-value", "total_value", " "]),
                         ["total_value", "total_value_2", "total_value_3", "coluna"])

    def test_boolean_with_empty_and_repeated_columns(self):
        self.upload("mistura.csv", "id,Ativo,ativo\n1,True,x\n2,,y\n3,False,z\n")
        self.assertEqual(rows("SELECT ativo, ativo_2 FROM silver_mistura ORDER BY id"), [("True", "x"), (None, "y"), ("False", "z")])

    def test_excel(self):
        book = io.BytesIO()
        with pd.ExcelWriter(book) as writer:
            pd.DataFrame({
                "id": [1, 2], "cep": ["01310", "70040"], "ativo": [True, None], "valor": [10.5, 20],
                "data": [datetime(2025, 3, 5), datetime(2025, 3, 13, 9, 30)], "misto": [1, "N/D"],
            }).to_excel(writer, sheet_name="Março/25".replace("/", "-"), index=False)
            pd.DataFrame({"nome": ["Ana"]}).to_excel(writer, sheet_name="Clientes", index=False)
            pd.DataFrame().to_excel(writer, sheet_name="Vazia", index=False)
        result = self.upload("Relatório 2025.xlsx", book.getvalue())
        self.assertEqual(result["sources"], ["relatorio_2025_marco_25", "relatorio_2025_clientes"])
        self.assertEqual(
            rows("SELECT id, cep, ativo, valor, DATETIME(data), misto FROM silver_relatorio_2025_marco_25 ORDER BY id"),
            [(1, "01310", "True", 10.5, "2025-03-05 00:00:00", "1"), (2, "70040", None, 20.0, "2025-03-13 09:30:00", "N/D")])

    def test_unreadable_files_get_a_clear_error(self):
        for name, content in (("falso.xlsx", b"isto nao e um excel"), ("vazio.csv", b""), ("foto.png", b"x"), ("antigo.xls", b"x")):
            with self.subTest(name):
                self.assertTrue(self.upload(name, content, status=400)["error"])


class InsightsTest(AppTest):
    def test_column_kind(self):
        for name, kind in {"percentage": None, "message": None, "cidade": None, "customer_id": None, "idade": "age", "customer_age": "age",
                           "preço_unitário": "money", "unitprice": "money", "custo": "money", "quantidade": "quantity",
                           "stock_quantity": "stock", "telefone_1": "phone", "email": "email"}.items():
            with self.subTest(name):
                self.assertEqual(column_kind(name), kind)

    def test_accuracy(self):
        good = pd.DataFrame({"phone": ["(11) 98888-7777", "001-820-323-6848x5571", "919.492.5502"], "idade": [0, 30, 150]})
        self.assertEqual(QualityEngine.score_accuracy(good), 100)
        self.assertEqual(QualityEngine.score_accuracy(pd.DataFrame({"phone": ["abc", "123"], "idade": [-1, 200]})), 0)

    def test_freshness_follows_the_age_of_the_data(self):
        for hours, score in ((1, 100), (24 * 4, 50), (24 * 30, 0)):
            self.assertAlmostEqual(QualityEngine.score_freshness(datetime.utcnow() - timedelta(hours=hours)), score, delta=0.1)

    def test_reprocessing_does_not_make_old_data_fresh(self):
        source = self.upload("velho.csv", "id,v\n1,1\n")["source_ids"][0]
        self.assertEqual(self.get("/api/overview", source)["quality_score"], 100)
        with closing(sqlite3.connect(os.environ["DATAPULSE_DB"])) as conn:
            conn.execute("UPDATE table_registry SET last_updated = '2020-01-01 00:00:00.000000' WHERE name = 'bronze_velho'")
            conn.commit()
        self.client.post("/api/pipeline/run", json={"table": "bronze_velho"})
        overview = self.get("/api/overview", source)
        self.assertEqual((overview["freshness_score"], overview["quality_score"]), (0, 85))

    def test_foreign_key_is_not_treated_as_unique(self):
        self.upload("itens.csv", "order_id,item\n1,a\n1,b\n1,c\n2,d\n")
        scores = {q["table"]: q["uniqueness"] for q in self.get("/api/quality")["by_table"]}
        self.assertEqual(scores["silver_itens"], 100)

    def test_dataset_filter(self):
        one = self.upload("filtro_a.csv", "id,amount\n1,5\n1,5\n2,-3\n3,\n")["source_ids"][0]
        self.upload("filtro_b.csv", "id,v\n1,1\n")
        overview = self.get("/api/overview", one)
        self.assertEqual(overview["tables"], ["bronze_filtro_a", "silver_filtro_a"])
        self.assertEqual((overview["duplicates"], overview["suspicious"]), (1, 1))
        self.assertEqual(overview["issues"], [{"table": "silver_filtro_a", "issue": "negative amount", "rows": 1}])
        self.assertEqual([c["column"] for c in overview["empty_columns"]], ["amount"])
        self.assertEqual([t["name"] for t in self.get("/api/layers", one)["silver"]], ["silver_filtro_a"])
        self.assertEqual({q["table"] for q in self.get("/api/quality", one)["by_table"]}, {"bronze_filtro_a", "silver_filtro_a"})
        self.assertEqual({r["target"] for r in self.get("/api/runs", one)}, {"bronze_filtro_a", "silver_filtro_a"})
        self.assertEqual({a["table_name"] for a in self.get("/api/alerts", one)}, {"bronze_filtro_a", "silver_filtro_a"})
        self.assertEqual({n["id"] for n in self.get("/api/lineage", one)["nodes"]}, {"source:filtro_a", "bronze_filtro_a", "silver_filtro_a"})
        self.assertEqual(self.get("/api/overview", 999999)["tables"], [])

    def test_tables_cleaned_by_an_old_version_ask_for_reprocessing(self):
        source = self.upload("antigo_silver.csv", "id,amount\n1,-5\n")["source_ids"][0]
        self.assertFalse(self.get("/api/overview", source)["needs_reprocess"])
        with closing(sqlite3.connect(os.environ["DATAPULSE_DB"])) as conn:
            conn.execute("ALTER TABLE silver_antigo_silver DROP COLUMN _issues")
            conn.commit()
        self.assertTrue(self.get("/api/overview", source)["needs_reprocess"])
        self.assertEqual(len(self.get("/api/lineage", source)["nodes"]), 3)
        self.client.post("/api/pipeline/run", json={"table": "bronze_antigo_silver"})
        overview = self.get("/api/overview", source)
        self.assertEqual((overview["needs_reprocess"], overview["suspicious"]), (False, 1))

    def test_lineage_connects_silver_to_gold(self):
        self.client.post("/api/demo/load")
        graph = self.get("/api/lineage")
        links = {(link["source"], link["target"]) for link in graph["links"]}
        self.assertIn(("silver_raw_orders", "gold_customer_segments"), links)
        self.assertIn(("silver_raw_customers", "gold_customer_segments"), links)
        orders = next(n for n in graph["nodes"] if n["id"] == "silver_raw_orders")
        self.assertEqual((orders["rows"], orders["duplicates"]), (10000, 200))
        self.assertGreater(orders["suspicious"], 0)

        products = next(s["id"] for s in self.get("/api/sources") if s["name"] == "raw_products")
        graph = self.get("/api/lineage", products)
        ids = {n["id"] for n in graph["nodes"]}
        self.assertEqual(ids, {"source:raw_products", "bronze_raw_products", "silver_raw_products", "gold_product_performance"})
        for link in graph["links"]:
            self.assertLessEqual({link["source"], link["target"]}, ids)

    def test_alerts_show_only_current_problems(self):
        self.upload("volume.csv", "id,amount\n" + "\n".join(f"{i},-1" for i in range(100)))
        source = self.upload("volume.csv", "id,amount\n1,-1\n")["source_ids"][0]
        self.client.post("/api/pipeline/run", json={"table": "bronze_volume"})
        alerts = self.get("/api/alerts", source)
        self.assertEqual([a["category"] for a in alerts].count("volume"), 1)
        self.assertEqual(len([a for a in alerts if "suspicious rows" in a["message"]]), 1)
        self.assertNotIn("info", self.get("/api/alerts/summary"))

    def test_gold_is_skipped_without_its_tables(self):
        config = {"name": "x", "query": "SELECT 1", "sources": ["silver_nao_existe"], "description": ""}
        before = rows("SELECT COUNT(*) FROM pipeline_runs")
        self.assertEqual(datapulse.PipelineEngine.run_gold([config]), ([], []))
        self.assertEqual(rows("SELECT COUNT(*) FROM pipeline_runs"), before)


class SecurityTest(AppTest):
    def test_upload_cannot_leave_the_folder(self):
        for name in ("../fora.csv", "..\\fora.csv", os.path.join(TMP.name, "fora.csv")):
            with self.subTest(name):
                self.upload(name, "id,v\n1,1\n")
                self.assertFalse(os.path.exists(os.path.join(TMP.name, "fora.csv")))

    def test_sql_console(self):
        self.upload("numeros.csv", "id,v\n" + "\n".join(f"{i},{i}" for i in range(600)))
        status, data = self.sql("SELECT id FROM silver_numeros")
        self.assertEqual((status, len(data["rows"]), data["truncated"]), (200, 500, True))
        status, data = self.sql("SELECT 'update' AS acao")
        self.assertEqual((status, data["rows"], data["truncated"]), (200, [["update"]], False))
        for query in ("DROP TABLE silver_numeros", "SELECT 1; DROP TABLE silver_numeros", "SELECT * FROM nada"):
            with self.subTest(query):
                self.assertGreaterEqual(self.sql(query)[0], 400)
        self.assertEqual(rows("SELECT COUNT(*) FROM silver_numeros"), [(600,)])

    def test_sql_connection_is_read_only(self):
        connect = sqlite3.connect
        with mock.patch.object(datapulse.sqlite3, "connect", side_effect=connect) as spy:
            self.sql("SELECT 1")
        with closing(connect(*spy.call_args.args, **spy.call_args.kwargs)) as conn:
            with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
                conn.execute("CREATE TABLE invasor (id)")

    def test_slow_sql_is_stopped(self):
        endless = "SELECT COUNT(*) FROM (WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT i FROM n)"
        with mock.patch.object(datapulse, "SQL_TIMEOUT_SEC", 0.2):
            self.assertEqual(self.sql(endless)[0], 408)

    def test_server_is_local_without_debugger(self):
        with mock.patch.object(Flask, "run") as run, mock.patch("builtins.print"):
            runpy.run_path(datapulse.__file__, run_name="__main__")
        self.assertEqual(run.call_args.kwargs["host"], "127.0.0.1")
        self.assertFalse(run.call_args.kwargs.get("debug"))


if __name__ == "__main__":
    unittest.main()

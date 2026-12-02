"""InternalAudit search semantics on a synthetic store (no evidence data)."""
import random
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from audit_query import build_where, search_sql
from search_helpers import replace_placeholders_recursive

# Id: (title, app, web, file, [OCR rows])
CAPTURES = {
    1: ('alpha report', 'Word', None, None, ['secret plan']),
    2: ('beta', 'Chrome', 'https://drive.example/x', None, ['alpha']),
    3: ('gamma', None, None, None, []),
    4: ('delta', 'Word', None, None, ['budget', 'secret']),
    5: ('alpha', 'Chrome', 'https://mail.example/inbox', r'C:\docs\a.txt', ['hello']),
    6: (None, 'Notepad', None, r'D:\x\budget.xlsx', ['alpha', 'gamma']),
}
PRESETS = {'P1': 'alpha || delta', 'P2': '%App% == Chrome', 'P3': '{P1} && !!{P2}'}
CASES = [
    ('alpha', {1, 2, 5, 6}),
    ('!!alpha', {3, 4}),
    ('%App% == Word', {1, 4}),
    ('!!(%App% == Word)', {2, 3, 5, 6}),
    ('(%OCR% == secret || %Title% == beta) && !!(%App% == Chrome)', {1, 4}),
    ('!!secret', {2, 3, 5, 6}),  # 4 has one OCR row without "secret" but must still be excluded
    ('%Web% == N/A', {1, 3, 4, 6}),
    ('%App% == N/A', {3}),
    ('%Title% == N/A', {6}),
    ('%OCR% == N/A', {3}),
    ('(alpha || gamma) && !!(%Web% == mail)', {1, 2, 3, 6}),
    ('%File% == docs', {5}),
    ('{P1} && !!{P2}', {1, 4, 6}),
    ('{P3}', {1, 4, 6}),
    ('((alpha && report) || (budget)) && !!gamma', {1, 4}),
    ('%Title% == alpha || %OCR% == hello', {1, 5}),
    ('alpha && budget', set()),  # 6: "budget" only in the file path, not title/app/OCR
    ('alpha && %File% == budget', {6}),
    ('!!!!alpha', {1, 2, 5, 6}),
    ('()', {1, 2, 3, 4, 5, 6}),
]


def build(path):
    con = sqlite3.connect(path)
    con.executescript('''
        CREATE TABLE WindowCapture (Id INTEGER PRIMARY KEY, ImageToken TEXT, WindowTitle TEXT, TimeStamp INTEGER);
        CREATE TABLE App (Id INTEGER PRIMARY KEY, Name TEXT);
        CREATE TABLE Web (Id INTEGER PRIMARY KEY, Uri TEXT);
        CREATE TABLE File (Id INTEGER PRIMARY KEY, Path TEXT);
        CREATE TABLE WindowCaptureAppRelation (WindowCaptureId INTEGER, AppId INTEGER);
        CREATE TABLE WindowCaptureWebRelation (WindowCaptureId INTEGER, WebId INTEGER);
        CREATE TABLE WindowCaptureFileRelation (WindowCaptureId INTEGER, FileId INTEGER);
        CREATE TABLE WindowCaptureTextIndex_content (id INTEGER PRIMARY KEY, c0, c1, c2);''')
    apps = {}
    for i, (title, app, web, file, ocr) in CAPTURES.items():
        con.execute('INSERT INTO WindowCapture VALUES (?,?,?,?)', (i, 't%d' % i, title, 1000 + i))
        if app:
            aid = apps.setdefault(app, 100 + len(apps))
            con.execute('INSERT OR IGNORE INTO App VALUES (?,?)', (aid, app))
            con.execute('INSERT INTO WindowCaptureAppRelation VALUES (?,?)', (i, aid))
        if web:
            con.execute('INSERT INTO Web VALUES (?,?)', (200 + i, web))
            con.execute('INSERT INTO WindowCaptureWebRelation VALUES (?,?)', (i, 200 + i))
        if file:
            con.execute('INSERT INTO File VALUES (?,?)', (300 + i, file))
            con.execute('INSERT INTO WindowCaptureFileRelation VALUES (?,?)', (i, 300 + i))
        for text in ocr:
            con.execute('INSERT INTO WindowCaptureTextIndex_content (c0, c2) VALUES (?,?)', (i, text))
    con.commit()
    con.close()


def contains(value, term):
    return value is not None and term.lower() in value.lower()


class AuditQueryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.db = cls.tmp / 'audit.db'
        build(cls.db)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_query(self, expression):
        sql, params = search_sql(replace_placeholders_recursive(expression, PRESETS))
        con = sqlite3.connect(self.db)
        try:
            return {int(token[1:]) for _, token in con.execute(sql, params)}
        finally:
            con.close()

    def test_documented_cases(self):
        for expression, expected in CASES:
            with self.subTest(expression=expression):
                self.assertEqual(self.run_query(expression), expected)

    def test_malformed_expressions_are_rejected(self):
        for bad in ('(alpha', 'alpha &&', '|| alpha', 'alpha )', '!!'):
            with self.subTest(expression=bad), self.assertRaises(ValueError):
                build_where(bad)

    def test_random_expressions_match_reference(self):
        rng = random.Random(1234)
        atoms = [
            ('alpha', lambda c: any(contains(v, 'alpha') for v in (c[0], c[1], *c[4]))),
            ('secret', lambda c: any(contains(v, 'secret') for v in (c[0], c[1], *c[4]))),
            ('%App% == Word', lambda c: contains(c[1], 'Word')),
            ('%App% == N/A', lambda c: c[1] is None),
            ('%Web% == mail', lambda c: contains(c[2], 'mail')),
            ('%File% == budget', lambda c: contains(c[3], 'budget')),
            ('%OCR% == gamma', lambda c: any(contains(v, 'gamma') for v in c[4])),
            ('%Title% == alpha', lambda c: contains(c[0], 'alpha')),
            ('%Title% == N/A', lambda c: c[0] is None),
        ]

        def make(depth):
            if depth == 0 or rng.random() < 0.3:
                text, pred = rng.choice(atoms)
                return text, pred
            kind = rng.choice(('and', 'or', 'not'))
            if kind == 'not':
                text, pred = make(depth - 1)
                return '!!(%s)' % text, (lambda c, p=pred: not p(c))
            (lt, lp), (rt, rp) = make(depth - 1), make(depth - 1)
            if kind == 'and':
                return '(%s && %s)' % (lt, rt), (lambda c, a=lp, b=rp: a(c) and b(c))
            return '(%s || %s)' % (lt, rt), (lambda c, a=lp, b=rp: a(c) or b(c))

        for _ in range(300):
            text, pred = make(4)
            expected = {i for i, c in CAPTURES.items() if pred(c)}
            self.assertEqual(self.run_query(text), expected, text)


if __name__ == '__main__':
    unittest.main()

"""InternalAudit search expressions -> SQL WHERE clause evaluated per WindowCapture.

Syntax (unchanged from the original tool):
  term               title, app name or OCR text contains term (LIKE %term%)
  %Field% == value   Field in Title, App, Web, File, OCR; value without spaces/parentheses;
                     value N/A means the capture has no such value
  a && b, a || b     AND binds tighter than OR
  !!x                NOT
  ( ... )            grouping; empty parentheses are true
Presets ({Name}) are expanded before parsing (search_helpers.replace_placeholders_recursive).

Every condition is an EXISTS test on one capture, so NOT means "no related row of this
capture matches" and captures without App/OCR/Web rows are handled without NULL logic.
The OCR text is matched in the FTS5 content table with LIKE, not with FTS MATCH, so the
msft_icu tokenizer is not needed.
"""
import re

FIELD_RE = re.compile(r'%(Web|Title|App|File|OCR)%\s*==\s*([^\s()]+)')

_RELATED = {
    'App': ('WindowCaptureAppRelation r JOIN App x ON x.Id = r.AppId', 'x.Name'),
    'Web': ('WindowCaptureWebRelation r JOIN Web x ON x.Id = r.WebId', 'x.Uri'),
    'File': ('WindowCaptureFileRelation r JOIN File x ON x.Id = r.FileId', 'x.Path'),
}
_OCR = 'WindowCaptureTextIndex_content t WHERE t.c0 = wc.Id'


def _field_sql(field, value):
    na = value.lower() == 'n/a'
    if field == 'Title':
        # IFNULL: a NULL title must give false, not NULL, or NOT/OR results go wrong
        return ('wc.WindowTitle IS NULL', []) if na else ("IFNULL(wc.WindowTitle, '') LIKE ?", ['%' + value + '%'])
    if field == 'OCR':
        if na:
            return 'NOT EXISTS (SELECT 1 FROM %s AND t.c2 IS NOT NULL)' % _OCR, []
        return 'EXISTS (SELECT 1 FROM %s AND t.c2 LIKE ?)' % _OCR, ['%' + value + '%']
    source, column = _RELATED[field]
    if na:
        return ('NOT EXISTS (SELECT 1 FROM %s WHERE r.WindowCaptureId = wc.Id AND %s IS NOT NULL)'
                % (source, column), [])
    return ('EXISTS (SELECT 1 FROM %s WHERE r.WindowCaptureId = wc.Id AND %s LIKE ?)' % (source, column),
            ['%' + value + '%'])


def _term_sql(term):
    title, p1 = _field_sql('Title', term)
    app, p2 = _field_sql('App', term)
    ocr, p3 = _field_sql('OCR', term)
    return '(%s OR %s OR %s)' % (title, app, ocr), p1 + p2 + p3


def tokenize(text):
    tokens, i = [], 0
    while i < len(text):
        ch = text[i]
        if ch.isspace():
            i += 1
        elif ch in '()':
            tokens.append((ch, None))
            i += 1
        elif text.startswith(('&&', '||', '!!'), i):
            tokens.append((text[i:i + 2], None))
            i += 2
        else:
            field = FIELD_RE.match(text, i)
            if field:
                tokens.append(('FIELD', (field.group(1), field.group(2))))
                i = field.end()
                continue
            j = i
            while j < len(text) and text[j] not in '()' and not text.startswith(('&&', '||'), j):
                j += 1
            term = text[i:j].strip()
            if term:
                tokens.append(('TERM', term))
            i = j
    return tokens


class _Parser:
    def __init__(self, tokens):
        self.tokens, self.pos, self.params = tokens, 0, []

    def peek(self):
        return self.tokens[self.pos][0] if self.pos < len(self.tokens) else None

    def take(self):
        token = self.tokens[self.pos]
        self.pos += 1
        return token

    def expr(self):
        parts = [self.conj()]
        while self.peek() == '||':
            self.take()
            parts.append(self.conj())
        return parts[0] if len(parts) == 1 else '(%s)' % ' OR '.join(parts)

    def conj(self):
        parts = [self.unary()]
        while self.peek() == '&&':
            self.take()
            parts.append(self.unary())
        return parts[0] if len(parts) == 1 else '(%s)' % ' AND '.join(parts)

    def unary(self):
        if self.peek() == '!!':
            self.take()
            return '(NOT %s)' % self.unary()
        return self.primary()

    def primary(self):
        kind = self.peek()
        if kind == '(':
            self.take()
            if self.peek() == ')':
                self.take()
                return '(1=1)'
            inner = self.expr()
            if self.peek() != ')':
                raise ValueError('괄호가 닫히지 않았습니다.')
            self.take()
            return inner
        if kind == 'FIELD':
            sql, params = _field_sql(*self.take()[1])
        elif kind == 'TERM':
            sql, params = _term_sql(self.take()[1])
        else:
            raise ValueError('검색식 형식 오류: %s 위치에 검색어가 필요합니다.' % (kind or '끝'))
        self.params.extend(params)
        return '(%s)' % sql


def build_where(expression):
    """Return (sql, params) for a WHERE clause over `WindowCapture wc`; raises ValueError."""
    tokens = tokenize(expression)
    if not tokens:
        return '1=1', []
    parser = _Parser(tokens)
    sql = parser.expr()
    if parser.pos != len(tokens):
        raise ValueError('검색식 형식 오류: 해석하지 못한 부분이 있습니다 (연산자 누락 또는 괄호 불일치).')
    return sql, parser.params


def search_sql(expression):
    where, params = build_where(expression)
    return ('SELECT wc.TimeStamp, wc.ImageToken FROM WindowCapture wc WHERE %s ORDER BY wc.TimeStamp ASC'
            % where, params)

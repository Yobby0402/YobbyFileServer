"""Read editable, bounded Draw.io pages, including the editor's DEFLATE representation."""
import base64
import binascii
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zlib

LIMIT = 8 * 1024 * 1024


def element(raw, limit):
    if (limit is not None and len(raw) > limit) or re.search(br'<!\s*(?:doctype|entity)', raw, re.I) or b'\x00' in raw:
        raise ValueError('图表 XML 无效或超出大小限制')
    return ET.fromstring(raw.decode('utf-8-sig'))


def inspect_graph(raw, *, limit=LIMIT, summarize=True):
    pages = []
    try:
        doc = element(raw, limit)
        if doc.tag == 'mxGraphModel':
            model = doc
            doc = ET.Element('mxfile')
            ET.SubElement(doc, 'diagram').append(model)
        if doc.tag != 'mxfile' or not doc.findall('diagram'):
            raise ValueError('需要原生 Draw.io 图')
        # Ordinary uncompressed web documents keep the site upload policy; compressed pages still need an expansion budget.
        remaining = limit if limit is not None else max(128 * 1024 * 1024, len(raw))
        for page in doc.findall('diagram'):
            model = page.find('mxGraphModel')
            if model is None:
                compressed = base64.b64decode((page.text or '').strip(), validate=True)
                inflater = zlib.decompressobj(-15)
                encoded = inflater.decompress(compressed, remaining + 1)
                if len(encoded) > remaining or not inflater.eof:
                    raise ValueError('图页展开后超出限制或内容不完整')
                remaining -= len(encoded)
                model = element(urllib.parse.unquote_to_bytes(encoded), limit)
                page.text = None
                page.append(model)
            root = model.find('root')
            if model.tag != 'mxGraphModel' or root is None or not len(root):
                raise ValueError('图页缺少图模型')
            nodes, edges, ids = [], [], set()
            for item in root:
                cell = item if item.tag == 'mxCell' else item.find('mxCell')
                if cell is None:
                    continue
                identifier = item.get('id') or cell.get('id')
                if not identifier or identifier in ids:
                    raise ValueError('图元标识缺失或重复')
                ids.add(identifier)
                obj = {'id': identifier, 'value': item.get('label', cell.get('value', ''))} if summarize else {}
                if cell.get('edge') == '1':
                    edges.append(dict(obj, source=cell.get('source'), target=cell.get('target')))
                elif summarize and cell.get('vertex') == '1':
                    nodes.append(obj)
            if not ids:
                raise ValueError('图模型缺少 Draw.io 图元')
            if any(end and end not in ids for e in edges for end in (e['source'], e['target'])):
                raise ValueError('连线端点不存在')
            if summarize:
                pages.append(dict(name=page.get('name', ''), nodes=nodes, edges=edges))
    except (ET.ParseError, UnicodeError, zlib.error, binascii.Error) as exc:
        raise ValueError('不是有效的 Draw.io 文件') from exc
    if summarize:
        return {'pages': pages, 'xml': ET.tostring(doc, encoding='unicode')}

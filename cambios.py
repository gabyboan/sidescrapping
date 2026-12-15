#!/usr/bin/env python3
"""Compara el catálogo completo, conserva cambios y envía resúmenes."""
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from historico import _amount, _money, effective_price
from monitor import clean, get_json

ROOT = Path(__file__).resolve().parent
STATE = ROOT / 'cambios_estado.json'
OUTPUT = ROOT / 'cambios.json'
CATALOG = ROOT / 'catalogo.json'
SITE = 'https://sidecompras.com.ar'
MARKER = re.compile(r'<!-- sidecompras-changes:([A-Za-z0-9_=-]+) -->')
MISSING = object()
MAX_ISSUE_BYTES = 55000


def _now():
    try:
        return datetime.now(ZoneInfo('America/Argentina/Buenos_Aires'))
    except ZoneInfoNotFoundError:
        return datetime.now(timezone(timedelta(hours=-3)))


def _canonical(value):
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise ValueError('El producto contiene una clave no textual')
        return {key: _canonical(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [_canonical(item) for item in value]
    if value is None or type(value) in (str, bool, int):
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError('El producto contiene un valor JSON inválido')


def _load_state():
    if not STATE.exists():
        return None
    data = json.loads(STATE.read_text(encoding='utf-8'))
    if data.get('version') != 2 or not isinstance(data.get('productos'), dict):
        raise ValueError('Archivo de estado de cambios inválido')
    for code, record in data['productos'].items():
        if (not isinstance(code, str) or not code or not isinstance(record, dict)
                or type(record.get('revision')) is not int or record['revision'] < 0
                or type(record.get('presente')) is not bool
                or not isinstance(record.get('datos'), dict)):
            raise ValueError('Registro de cambios inválido')
    return data['productos']


def _save_json(path, data):
    temp = path.with_suffix('.tmp')
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':'),
                                   allow_nan=False) + '\n', encoding='utf-8')
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _field_label(path):
    labels = {
        'codigo': 'Código',
        'titulo': 'Nombre',
        'precio': 'Precio publicado',
        'precio_centavos': 'Precio de lista',
        'precio_vigente_centavos': 'Precio vigente',
        'precio_con_descuento': 'Precio promocional',
        'descuento': 'Descuento',
        'stock': 'Stock',
        'stock_publicado': 'Stock',
        'maximo': 'Máximo por compra',
        'iva': 'IVA',
        'rubro': 'Categoría',
        'comercio': 'Comercio',
        'comercio_codigo': 'Código de comercio',
        'localidad': 'Localidad',
        'vendidos': 'Vendidos',
        'destacado': 'Destacado',
        'reintegro': 'Bonificación',
        'promo': 'Promoción',
        'promos_etq': 'Etiquetas de promoción',
        'nuevo': 'Marcado como nuevo',
        'nuevo_tienda': 'Marcado como nuevo',
        'puntaje': 'Puntaje',
        'opiniones': 'Opiniones',
        'foto': 'Imagen',
        'presente_en_catalogo': 'Presencia en catálogo',
    }
    return labels.get(path, path.replace('.', ' › '))


def _change(path, old, new):
    action = 'agregado' if old is MISSING else 'eliminado' if new is MISSING else 'modificado'
    return {
        'campo': path,
        'etiqueta': _field_label(path),
        'accion': action,
        'anterior': None if old is MISSING else old,
        'nuevo': None if new is MISSING else new,
    }


def _diff(old, new, path=''):
    if old is MISSING and isinstance(new, dict):
        if not new:
            return [_change(path or 'producto', old, new)]
        return [change for key in sorted(new)
                for change in _diff(MISSING, new[key], f'{path}.{key}' if path else key)]
    if new is MISSING and isinstance(old, dict):
        if not old:
            return [_change(path or 'producto', old, new)]
        return [change for key in sorted(old)
                for change in _diff(old[key], MISSING, f'{path}.{key}' if path else key)]
    if isinstance(old, dict) and isinstance(new, dict):
        changes = []
        for key in sorted(set(old) | set(new)):
            field = f'{path}.{key}' if path else key
            previous = old[key] if key in old else MISSING
            current = new[key] if key in new else MISSING
            changes.extend(_diff(previous, current, field))
        return changes
    if old is not MISSING and new is not MISSING and type(old) is type(new) and old == new:
        return []
    return [_change(path or 'producto', old, new)]


def _event(code, revision, kind, product, changes, timestamp):
    title = str(product.get('titulo') or code)
    merchant = str(product.get('comercio') or 'Comercio no informado')
    identity = json.dumps([code, revision, kind, changes], ensure_ascii=True,
                          sort_keys=True, separators=(',', ':'), allow_nan=False)
    return {
        'id': hashlib.sha256(identity.encode()).hexdigest()[:24],
        'tipo': kind,
        'codigo': code,
        'titulo': title,
        'comercio': merchant,
        'url': SITE + '/#/producto/' + quote(code, safe=''),
        'observado': timestamp,
        'cambios': changes,
    }


def _marker(ids):
    if not all(isinstance(item, str) and re.fullmatch(r'[0-9a-f]{24}', item) for item in ids):
        raise ValueError('Identificador de cambio inválido')
    payload = bytes.fromhex(''.join(ids))
    return '<!-- sidecompras-changes:' + base64.urlsafe_b64encode(payload).decode() + ' -->'


def _already_alerted(api, token):
    found = set()
    for page in range(1, 1001):
        issues = get_json(f'{api}/issues?state=all&per_page=100&page={page}', token=token)
        if not isinstance(issues, list):
            raise ValueError('Respuesta inesperada de GitHub')
        for issue in issues:
            for match in MARKER.finditer(issue.get('body') or ''):
                payload = base64.urlsafe_b64decode(match.group(1))
                if len(payload) % 12:
                    raise ValueError('Marcador de cambios inválido')
                found.update(payload[offset:offset + 12].hex()
                             for offset in range(0, len(payload), 12))
        if len(issues) < 100:
            return found
    raise RuntimeError('Demasiadas incidencias para comprobar cambios previos')


def _display_value(field, value):
    if value is None:
        return '(sin valor)'
    if field.endswith('_centavos') and type(value) is int:
        return _money(value) if value > 0 else '(sin precio)'
    if field.split('.')[-1].startswith('precio'):
        cents = _amount(value)
        if cents:
            return _money(cents)
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    elif isinstance(value, bool):
        text = 'Sí' if value else 'No'
    else:
        text = str(value)
    text = text.replace('\n', ' ').replace('\r', ' ').strip()
    return text[:180] + ('…' if len(text) > 180 else '') or '(vacío)'


def _previous_catalog():
    if not CATALOG.exists():
        return None
    data = json.loads(CATALOG.read_text(encoding='utf-8'))
    if (data.get('version') != 1 or not isinstance(data.get('productos'), list)
            or data.get('total') != len(data['productos'])):
        raise ValueError('Catálogo visual previo inválido')
    products = {}
    for product in data['productos']:
        if (not isinstance(product, dict) or not isinstance(product.get('codigo'), str)
                or product['codigo'] in products):
            raise ValueError('Producto inválido en el catálogo visual previo')
        products[product['codigo']] = product
    return products


def _legacy_changes(previous, current):
    photo = MISSING
    if 'foto' in current:
        photo = str(current.get('foto') or '')
        photo = SITE + photo if photo.startswith('/fotos/') else ''
    pairs = (
        ('titulo', current.get('titulo', MISSING)),
        ('rubro', current.get('rubro', MISSING)),
        ('comercio', current.get('comercio', MISSING)),
        ('comercio_codigo', current.get('comercio_codigo', MISSING)),
        ('localidad', current.get('localidad', MISSING)),
        ('vendidos', current.get('vendidos', MISSING)),
        ('destacado', current.get('destacado', MISSING)),
        ('descuento', current.get('descuento', MISSING)),
        ('reintegro', current.get('reintegro', MISSING)),
        ('promo', current.get('promo', MISSING)),
        ('nuevo_tienda', current.get('nuevo', MISSING)),
        ('stock_publicado', current.get('stock', MISSING)),
        ('puntaje', current.get('puntaje', MISSING)),
        ('opiniones', current.get('opiniones', MISSING)),
        ('foto', photo),
        ('precio_centavos', _amount(current.get('precio')) if 'precio' in current else MISSING),
        ('precio_vigente_centavos', effective_price(current) if 'precio' in current else MISSING),
    )
    changes = []
    for old_field, value in pairs:
        if old_field in previous and previous[old_field] != value:
            changes.append(_change(old_field, previous[old_field], value))
    return changes


def _legacy_snapshot(product):
    fields = {
        'codigo': 'codigo',
        'titulo': 'titulo',
        'rubro': 'rubro',
        'comercio': 'comercio',
        'comercio_codigo': 'comercio_codigo',
        'localidad': 'localidad',
        'foto': 'foto',
        'destacado': 'destacado',
        'stock_publicado': 'stock',
        'vendidos': 'vendidos',
        'descuento': 'descuento',
        'reintegro': 'reintegro',
        'promo': 'promo',
        'nuevo_tienda': 'nuevo',
        'puntaje': 'puntaje',
        'opiniones': 'opiniones',
        'precio_centavos': 'precio',
        'precio_vigente_centavos': 'precio_vigente',
    }
    return {key: product[value] for key, value in fields.items() if value in product}


def _body(events):
    timestamp = _now().strftime('%d/%m/%Y %H:%M')
    lines = [
        f'Hola @gabyboan, cambios de Sidecompras detectados en la revisión {timestamp} (hora argentina).',
        f'Este resumen incluye {len(events)} producto(s) con altas, bajas o cambios en cualquier campo del catálogo.',
        '',
    ]
    for event in events:
        kind = {'alta': 'PRODUCTO NUEVO', 'baja': 'PRODUCTO RETIRADO',
                'cambio': 'FICHA MODIFICADA'}[event['tipo']]
        title = clean(event['titulo'][:120])
        merchant = clean(event['comercio'][:100])
        url = SITE + '/#/producto/' + quote(event['codigo'], safe='')
        lines.append(f'### {kind}: [{title}]({url}) — {merchant}')
        for change in event['cambios']:
            old = '(campo nuevo)' if change['accion'] == 'agregado' else _display_value(change['campo'], change['anterior'])
            new = '(campo eliminado)' if change['accion'] == 'eliminado' else _display_value(change['campo'], change['nuevo'])
            lines.append(f"- {clean(change['etiqueta'])}: {clean(old)} → {clean(new)}")
        lines.append('')
    lines.extend([
        '[Abrir historial de cambios completo](https://github.com/gabyboan/sidescrapping/blob/main/cambios.json)',
        '',
        'La revisión compara todas las propiedades del catálogo público. La hora indica detección, no necesariamente el instante exacto en que cambió la tienda.',
        '',
        _marker([event['id'] for event in events]),
    ])
    return '\n'.join(lines)


def _create_issues(api, token, events):
    chunks = []
    current = []
    for event in events:
        candidate = current + [event]
        if len(_body(candidate).encode('utf-8')) > MAX_ISSUE_BYTES:
            if not current:
                raise ValueError('Un cambio individual excede el tamaño permitido para una incidencia')
            chunks.append(current)
            current = [event]
            if len(_body(current).encode('utf-8')) > MAX_ISSUE_BYTES:
                raise ValueError('Un cambio individual excede el tamaño permitido para una incidencia')
        else:
            current = candidate
    if current:
        chunks.append(current)

    for index, chunk in enumerate(chunks, 1):
        result = get_json(api + '/issues', token=token, payload={
            'title': f"Sidecompras: cambios {index}/{len(chunks)} · {len(chunk)} producto(s)",
            'body': _body(chunk),
            'assignees': ['gabyboan'],
        })
        print('Aviso de cambios creado:', result.get('html_url'), flush=True)


def run(current, api, token, *, initial_new_codes=()):
    """Compara un catálogo completo: altas, bajas y todos los cambios de sus campos."""
    if not isinstance(current, dict) or not current:
        raise ValueError('No se procesa un catálogo vacío o inválido')
    products = {}
    for code, product in current.items():
        if not isinstance(code, str) or not code or not isinstance(product, dict):
            raise ValueError('Producto inválido en el catálogo')
        if product.get('codigo') != code:
            raise ValueError('El código del producto no coincide con su clave')
        products[code] = _canonical(product)

    records = _load_state()
    timestamp = _now().isoformat(timespec='seconds')
    next_records = {} if records is None else dict(records)
    events = []

    if records is None:
        previous_catalog = _previous_catalog()
        new_codes = set(initial_new_codes)
        if not new_codes.issubset(products):
            raise ValueError('La referencia inicial incluye productos ausentes')
        for code, product in products.items():
            previous = previous_catalog.get(code) if previous_catalog is not None else None
            if code in new_codes or (previous_catalog is not None and previous is None):
                changes = [_change('presente_en_catalogo', MISSING, True)]
                changes.extend(_diff(MISSING, product))
                events.append(_event(code, 1, 'alta', product, changes, timestamp))
                next_records[code] = {'revision': 1, 'presente': True, 'datos': product}
            else:
                changes = _legacy_changes(previous, product) if previous is not None else []
                if changes:
                    events.append(_event(code, 1, 'cambio', product, changes, timestamp))
                    next_records[code] = {'revision': 1, 'presente': True, 'datos': product}
                else:
                    next_records[code] = {'revision': 0, 'presente': True, 'datos': product}
        if previous_catalog is not None:
            for code, previous in previous_catalog.items():
                if code in products:
                    continue
                data = _legacy_snapshot(previous)
                changes = [_change('presente_en_catalogo', True, False)]
                events.append(_event(code, 1, 'baja', data, changes, timestamp))
    else:
        for code, product in products.items():
            previous = records.get(code)
            if previous is None:
                revision = 1
                changes = _diff(MISSING, product)
                changes.insert(0, _change('presente_en_catalogo', MISSING, True))
                kind = 'alta'
            elif not previous['presente']:
                revision = previous['revision'] + 1
                changes = [_change('presente_en_catalogo', False, True)]
                changes.extend(_diff(previous['datos'], product))
                kind = 'alta'
            else:
                changes = _diff(previous['datos'], product)
                if not changes:
                    continue
                revision = previous['revision'] + 1
                kind = 'cambio'
            events.append(_event(code, revision, kind, product, changes, timestamp))
            next_records[code] = {'revision': revision, 'presente': True, 'datos': product}

        for code, previous in records.items():
            if code in products or not previous['presente']:
                continue
            revision = previous['revision'] + 1
            changes = [_change('presente_en_catalogo', True, False)]
            events.append(_event(code, revision, 'baja', previous['datos'], changes, timestamp))
            next_records[code] = {
                'revision': revision,
                'presente': False,
                'datos': previous['datos'],
            }

    pending = events
    if events:
        already = _already_alerted(api, token)
        pending = [event for event in events if event['id'] not in already]
        if pending:
            _create_issues(api, token, pending)

    previous_log = []
    total_changes = 0
    if OUTPUT.exists():
        old_output = json.loads(OUTPUT.read_text(encoding='utf-8'))
        if old_output.get('version') != 2 or not isinstance(old_output.get('cambios'), list):
            raise ValueError('Historial de cambios anterior inválido')
        previous_log = old_output['cambios']
        total_changes = old_output.get('total_cambios', len(previous_log))
        if type(total_changes) is not int or total_changes < len(previous_log):
            raise ValueError('Contador del historial de cambios inválido')
    existing_ids = {item.get('id') for item in previous_log if isinstance(item, dict)}
    new_log = [event for event in events if event['id'] not in existing_ids]
    log = new_log + previous_log

    _save_json(OUTPUT, {
        'version': 2,
        'actualizado': timestamp,
        'productos_monitoreados': len(products),
        'total_cambios': total_changes + len(new_log),
        'cambios': log[:200],
    })
    if records is None or next_records != records:
        _save_json(STATE, {'version': 2, 'productos': next_records})
    print(f'Cambios: {len(events)} detectados; {len(pending)} avisados; '
          f'{len(products)} productos revisados.', flush=True)

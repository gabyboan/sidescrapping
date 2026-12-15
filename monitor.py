#!/usr/bin/env python3
"""Consulta el catálogo completo y activa su seguimiento de cambios."""
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
STATE = ROOT / 'estado.json'
SITE = 'https://sidecompras.com.ar'


def get_json(url, *, token=None, payload=None):
    headers = {'User-Agent': 'SidecomprasMonitor/1.0', 'Accept': 'application/json'}
    if token:
        headers.update({'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json',
                        'X-GitHub-Api-Version': '2022-11-28'})
    data = None if payload is None else json.dumps(payload).encode('utf-8')
    if data is not None:
        headers['Content-Type'] = 'application/json'
    with urlopen(Request(url, data=data, headers=headers), timeout=30) as response:
        return json.load(response)


def fetch_catalog():
    for attempt in range(3):
        products = {}
        total = pages = None
        for page in range(1, 1001):
            data = get_json(f'{SITE}/api/buscar?orden=nuevos&pagina={page}')
            if page == 1:
                total, pages = data['total'], data['paginas']
                if not isinstance(total, int) or total < 1 or not isinstance(pages, int) or not 1 <= pages <= 1000:
                    raise ValueError('Tamaño de catálogo inesperado')
            if data.get('total') != total or data.get('paginas') != pages or data.get('pagina') != page:
                break
            items = data.get('productos')
            if not isinstance(items, list) or not items:
                break
            for item in items:
                code = item.get('codigo')
                if not isinstance(code, str) or not code or not item.get('titulo'):
                    raise ValueError('Producto sin código o título')
                products[code] = item
            if page == pages:
                if len(products) == total:
                    return products
                break
            time.sleep(.15)
        print(f'Catálogo incompleto ({len(products)}/{total}); reintentando', flush=True)
        time.sleep(2)
    raise RuntimeError('No se pudo obtener el catálogo completo; no se guardaron cambios')


def load_state():
    data = json.loads(STATE.read_text(encoding='utf-8'))
    if data.get('version') != 1 or not isinstance(data.get('vistos'), list):
        raise ValueError('Archivo de estado inválido')
    return set(data['vistos'])


def save_state(codes):
    tmp = STATE.with_suffix('.tmp')
    tmp.write_text(json.dumps({'version': 1, 'vistos': sorted(codes)}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, STATE)


def clean(value):
    # Evitar menciones y enlaces Markdown inesperados procedentes de la tienda.
    value = str(value or 'No informado').replace('@', '@\u200b').replace('\n', ' ').replace('\r', ' ')
    return re.sub(r'([\\`*_\[\]<>])', r'\\\1', value)


def create_test_issue(api, token):
    result = get_json(api + '/issues', token=token,
                      payload={
                          'title': 'Prueba de aviso de Sidecompras',
                          'body': ('Hola @gabyboan, esta es una prueba de las notificaciones del monitor. '
                                   'No representa un cambio real. Podés cerrar esta incidencia.'),
                          'assignees': ['gabyboan'],
                      })
    print('Aviso creado:', result.get('html_url'), flush=True)


def main():
    token = os.environ['GH_TOKEN']
    repo = os.environ['GITHUB_REPOSITORY']
    api = 'https://api.github.com/repos/' + repo
    if '--prueba' in sys.argv:
        create_test_issue(api, token)
        return
    current = fetch_catalog()
    seen = load_state()
    fresh = [p for code, p in current.items() if code not in seen]
    changes_failed = False
    try:
        import cambios
        cambios.run(current, api, token,
                    initial_new_codes={product['codigo'] for product in fresh})
    except Exception as exc:
        changes_failed = True
        print(f'Error en cambios; no se avanzó la referencia: {exc}', file=sys.stderr, flush=True)
    else:
        # Export before saving estado.json so newly detected products keep their first-detection time.
        try:
            from exportar_catalogo import run as export_catalog
            export_catalog(current)
        except Exception as exc:
            print(f'Error al exportar el catálogo visual: {exc}', file=sys.stderr, flush=True)
        if fresh:
            save_state(seen | current.keys())
            print(f'Nuevos detectados para el resumen de cambios: {len(fresh)}.')
        else:
            print(f'Sin productos nuevos. Catálogo: {len(current)} productos.')
    # Un fallo de una fuente de precios no debe impedir ejecutar los otros controles.
    for module_name in ('historico', 'ofertas'):
        try:
            module = __import__(module_name)
            if module_name == 'historico':
                # cambios.py agrupa todas las variaciones de precio en un solo aviso.
                module.run(current, api, token, notify=False)
            else:
                module.run(current, api, token)
        except Exception as exc:
            print(f'Error en {module_name}; se reintentará: {exc}', file=sys.stderr, flush=True)

    if changes_failed:
        raise RuntimeError('No se pudo completar el seguimiento de cambios de Sidecompras')


if __name__ == '__main__':
    main()

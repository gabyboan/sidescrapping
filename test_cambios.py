import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cambios


def product(code='123-A', price='1000', *, promo='', discount='', stock=5, title='Equipo'):
    return {
        'codigo': code,
        'titulo': title,
        'precio': price,
        'precio_con_descuento': '',
        'stock': stock,
        'iva': 21,
        'maximo': 2,
        'rubro': 'Tecnología',
        'foto': '',
        'comercio': 'Tienda',
        'comercio_codigo': 10,
        'localidad': 'Paraná',
        'vendidos': 1,
        'destacado': False,
        'descuento': discount,
        'reintegro': False,
        'promo': promo,
        'promos_etq': [],
        'nuevo': False,
        'puntaje': 0,
        'opiniones': 0,
    }


class ChangeTrackingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.state = patch.object(cambios, 'STATE', root / 'cambios_estado.json')
        self.output = patch.object(cambios, 'OUTPUT', root / 'cambios.json')
        self.catalog = patch.object(cambios, 'CATALOG', root / 'catalogo.json')
        self.state.start()
        self.output.start()
        self.catalog.start()
        self.addCleanup(self.state.stop)
        self.addCleanup(self.output.stop)
        self.addCleanup(self.catalog.stop)
        self.issues = []
        self.network = patch.object(cambios, 'get_json', side_effect=self.api)
        self.network.start()
        self.addCleanup(self.network.stop)

    def api(self, url, token=None, payload=None):
        if payload is None:
            return self.issues[:]
        self.issues.append({'body': payload['body'], 'title': payload['title']})
        return {'html_url': 'https://github.test/issue'}

    def run_catalog(self, *items, initial_new_codes=()):
        catalog = {item['codigo']: item for item in items}
        cambios.run(catalog, 'https://github.test/api', 'token',
                    initial_new_codes=initial_new_codes)

    def write_previous_catalog(self, *items):
        products = []
        for item in items:
            products.append({
                'codigo': item['codigo'],
                'titulo': item['titulo'],
                'rubro': item['rubro'],
                'comercio': item['comercio'],
                'comercio_codigo': item['comercio_codigo'],
                'localidad': item['localidad'],
                'foto': '',
                'precio_centavos': int(item['precio']) * 100,
                'precio_vigente_centavos': int(item['precio']) * 100,
                'descuento': item['descuento'],
                'reintegro': item['reintegro'],
                'promo': item['promo'],
                'stock_publicado': item['stock'],
                'vendidos': item['vendidos'],
                'destacado': item['destacado'],
                'puntaje': item['puntaje'],
                'opiniones': item['opiniones'],
                'nuevo_tienda': item['nuevo'],
            })
        data = {'version': 1, 'total': len(products), 'productos': products}
        cambios.CATALOG.write_text(json.dumps(data), encoding='utf-8')

    def test_initial_run_compares_previous_export_and_reports_additions_and_removals(self):
        old_product = product(code='OLD-1', title='Producto anterior')
        tracked_product = product(code='123-A', title='Nombre anterior', stock=8)
        self.write_previous_catalog(old_product, tracked_product)
        current_product = product()
        del current_product['promo']

        self.run_catalog(current_product, product(code='NEW-1', title='Producto nuevo'))

        self.assertEqual(len(self.issues), 1)
        body = self.issues[0]['body']
        self.assertIn('PRODUCTO RETIRADO', body)
        self.assertIn('Producto anterior', body)
        self.assertIn('PRODUCTO NUEVO', body)
        self.assertIn('FICHA MODIFICADA', body)
        self.assertIn('Nombre: Nombre anterior → Equipo', body)
        self.assertIn('Stock: 8 → 5', body)
        self.assertIn('Promoción: (vacío) → (campo eliminado)', body)

    def test_baseline_then_any_field_changes_are_grouped(self):
        self.run_catalog(product())
        self.assertEqual(self.issues, [])

        self.run_catalog(product(price='900', promo='Oferta', discount='10', stock=4))
        self.assertEqual(len(self.issues), 1)
        self.assertIn('Precio publicado: $1.000 → $900', self.issues[0]['body'])
        self.assertIn('Promoción: (vacío) → Oferta', self.issues[0]['body'])
        self.assertIn('Stock: 5 → 4', self.issues[0]['body'])

        output = json.loads(cambios.OUTPUT.read_text(encoding='utf-8'))
        self.assertEqual(output['version'], 2)
        self.assertEqual(output['cambios'][0]['cambios'][0]['campo'], 'descuento')
        self.run_catalog(product(price='900', promo='Oferta', discount='10', stock=4))
        self.assertEqual(len(self.issues), 1)

    def test_initially_new_products_and_removed_products_are_reported(self):
        self.run_catalog(product(), initial_new_codes={'123-A'})
        self.assertEqual(len(self.issues), 1)
        self.assertIn('PRODUCTO NUEVO', self.issues[0]['body'])
        self.assertIn('Opiniones', self.issues[0]['body'])

        self.run_catalog(product(code='456-B', title='Equipo B'), product(code='789-C'))
        self.assertEqual(len(self.issues), 2)
        self.assertIn('PRODUCTO RETIRADO', self.issues[1]['body'])
        self.assertIn('PRODUCTO NUEVO', self.issues[1]['body'])

    def test_reappearing_product_is_reported_again(self):
        self.run_catalog(product(), product(code='456-B'))
        self.run_catalog(product(code='456-B'))
        self.assertIn('PRODUCTO RETIRADO', self.issues[-1]['body'])
        self.run_catalog(product(), product(code='456-B'))
        self.assertIn('PRODUCTO NUEVO', self.issues[-1]['body'])
        self.assertEqual(len(self.issues), 2)

    def test_added_removed_and_nested_api_fields_are_detected(self):
        baseline = product()
        baseline['metadata'] = {}
        self.run_catalog(baseline)
        changed = product()
        changed['metadata'] = {'labels': ['new']}
        changed['extra'] = []
        self.run_catalog(changed)
        self.assertIn('metadata › labels', self.issues[-1]['body'])
        self.assertIn('extra', self.issues[-1]['body'])

        del changed['metadata']
        del changed['extra']
        self.run_catalog(changed)
        self.assertIn('campo eliminado', self.issues[-1]['body'])
        self.assertEqual(len(self.issues), 2)

    def test_issue_marker_prevents_duplicate_if_state_save_fails(self):
        self.run_catalog(product())
        save_json = cambios._save_json
        fail_state_save = {'enabled': True}

        def fail_once(path, data):
            if Path(path) == cambios.STATE and fail_state_save['enabled']:
                fail_state_save['enabled'] = False
                raise OSError('disk')
            save_json(path, data)

        with patch.object(cambios, '_save_json', side_effect=fail_once):
            with self.assertRaises(OSError):
                self.run_catalog(product(price='500'))
        self.run_catalog(product(price='500'))
        self.assertEqual(len(self.issues), 1)


if __name__ == '__main__':
    unittest.main()

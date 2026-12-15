# Avisos de Sidecompras

## Página visual y cobertura

El tablero público está en https://sidescrapping-gabriel.pages.dev/. El código está en `dashboard/`; se publica con `wrangler pages deploy dashboard --project-name sidescrapping-gabriel --branch main`. La página lee los datos públicos de este repositorio y no necesita una base de datos para estos conjuntos.

`catalogo.json` se actualiza en cada ejecución del monitor de Sidecompras. Incluye el catálogo que la API pudo verificar como completo y conserva el precio vigente separado del precio anterior. El monitor corre cada 30 minutos y publica la hora de la última revisión en hora argentina.

`cambios.json` conserva los 200 eventos más recientes con hora, producto y valores anterior y nuevo. Se compara el objeto completo de cada producto que devuelve la API: altas, bajas, reapariciones, cambios de precio, stock, promociones y cualquier otra propiedad, incluso campos que la API agregue en el futuro. En la primera ejecución, también se aprovecha `catalogo.json` anterior para avisar altas, bajas y cambios en los campos que esa fotografía ya guardaba; a partir de ahí se compara la ficha completa de la API. Los cambios se agrupan en incidencias asignadas a **@gabyboan**, separándolas si superan el límite de tamaño de GitHub. El tablero muestra los 20 eventos más recientes y enlaza al historial completo. Se monitorea el catálogo/API pública, no cambios de diseño o texto fuera de esos datos. La hora registrada es la de detección, no necesariamente el instante exacto en que cambió la tienda.

`supermercados.json` se actualiza aproximadamente cada seis horas mediante el workflow de muestras. Contiene hasta 500 productos de Vea y de Más Online y hasta 120 de XTR, según la respuesta pública de cada sitio. Son muestras de las primeras páginas, no catálogos completos ni un seguimiento de novedades o alertas de esas tiendas. Su orden y disponibilidad pueden cambiar; los precios pueden depender de la ubicación, stock y condiciones comerciales. Si una tienda falla antes de entregar productos se conserva su muestra anterior, con la fecha y el error. Coto, FullH4rd, Compra Gamer y Mercado Libre todavía no tienen catálogo conectado.

GitHub Actions revisa el catálogo público de Sidecompras cada 30 minutos, alrededor de los minutos 12 y 42 UTC (09:12 y 09:42 en Argentina). Cada revisión compara todos los productos y todas sus propiedades; las incidencias se asignan a **@gabyboan** e incluyen los campos que cambiaron y sus valores anterior y nuevo. Si el catálogo completo confirma que un producto ya no aparece, se registra como retirado; si reaparece, se avisa otra vez. GitHub puede retrasar o descartar ejecuciones programadas, por lo que la frecuencia real puede variar.

La referencia de altas históricas está guardada en `estado.json`; el estado completo más reciente por producto se guarda en `cambios_estado.json`. La primera revisión no genera un aviso por cada producto existente: compara lo que puede recuperar de `catalogo.json` y avisa únicamente las diferencias y novedades detectadas. Solo se compara y guarda después de recibir y validar el catálogo completo; si falla la consulta, no se confirma ningún cambio. Las incidencias incluyen marcadores para evitar repetir avisos si falla el guardado posterior.

## Recibir avisos por correo

En [la configuración de notificaciones de GitHub](https://github.com/settings/notifications), activá las notificaciones por email para actividad en la que participás y elegí **gabrielboan14@gmail.com** como dirección de notificación (debe estar agregada y verificada en tu cuenta de GitHub). Las notificaciones de GitHub dependen de esa configuración; el workflow no usa ni necesita una contraseña de Gmail.

Para probarlo desde la pestaña **Actions**, elegí **Avisos de Sidecompras**, pulsá **Run workflow**, activá **Crear una incidencia de prueba** y ejecutalo. Para una revisión real sin esperar el horario, ejecutalo sin esa opción. El repositorio es público: los avisos y los códigos conocidos también serán públicos.

GitHub puede deshabilitar los workflows programados en un repositorio público después de 60 días sin actividad. Si sucede, volvé a habilitarlo en la pestaña Actions.

## Publicar el dashboard

El workflow **Publicar dashboard** despliega `dashboard/` en Cloudflare Pages al cambiar sus archivos y permite ejecutarlo manualmente desde Actions. Para habilitarlo, creá un token de Cloudflare con permiso para editar Pages y guardalo en el repositorio como secreto de Actions llamado `CLOUDFLARE_API_TOKEN`. No lo agregues al código ni lo compartas por chat. Después de guardar el secreto, ejecutá el workflow manualmente una vez para publicar la versión actual.

## Precios y ofertas

El tablero ordena las mejores ofertas por diferencia frente al promedio de precios comparables de otras tiendas, excluyendo el producto destacado del promedio. Cuando solo existe una referencia, muestra su precio y tienda sin llamarlo promedio. Permite consultar los enlaces y precios utilizados y descarta lecturas de más de 48 horas. Para las muestras de Vea y Más Online compara EAN válidos, disponibilidad, presentación y variantes; los archivos `comparaciones.json` y `comparaciones_side.json` se regeneran con sus respectivos catálogos.

`mercado.json` incorpora ofertas de celulares de distintos comercios a partir de SoloPrecio; se regenera en cada revisión (cada 30 minutos) y requiere al menos dos tiendas de referencia, equivalencia verificable de modelo y memoria y un precio al menos 20 % inferior al promedio. SoloPrecio no cubre todas las tiendas y sus datos de precio, stock y moneda se basan en su fuente argentina; verificá la publicación antes de comprar. Las comparaciones de Side y de SoloPrecio se calculan por separado, de modo que una oferta destacada no necesariamente es la más barata de todo el mercado. Las muestras de supermercados tienen cobertura parcial.

El tablero también muestra las cuotas explícitamente sin interés publicadas por Más Online y el precio por transferencia de XTR cuando puede verificarlos para cada producto. Oculta los precios tachados de Vea porque la fuente contiene valores inconsistentes. Las promociones pueden depender del medio de pago y la ubicación y no incluyen necesariamente el envío. Los avisos por correo siguen limitados a Sidecompras.

Para todos los productos del catálogo se guarda el precio publicado y se avisa cuando cambia en cualquier dirección, junto con otros cambios de ficha. Este aviso compara observaciones consecutivas dentro de Sidecompras y por sí solo no demuestra que sea la mejor oferta del mercado. La primera observación sirve de referencia y no genera avisos. Los correos llegan mediante las notificaciones de incidencias de GitHub: activá los avisos por email de actividad en la que participás y verificá la dirección de correo de tu cuenta.

Además, se comparan externamente cinco publicaciones verificadas de celulares con ofertas recientes de SoloPrecio: Galaxy S26 Ultra 12/256, A17 4G 4/128, A36 5G 8/256 y Motorola G15 y G17 4/128. Solo se usan referencias con la RAM indicada, stock y una lectura de hasta 48 horas, y se avisa si Sidecompras publica un precio al menos 20 % menor. Estas comparaciones no cubren todos los artículos; el [listado de comparaciones](OFERTAS.md) se actualiza con cada revisión. Si falla la fuente externa, se reintenta sin cerrar la alerta previa.

El precio de promoción se usa solamente cuando la tienda indica un descuento vigente; no se usa como precio actual el valor tachado. Algunas promociones aplican una bonificación posterior en el resumen, con requisitos de tarjeta y cuotas. Revisá el precio final, vigencia, stock y condiciones antes de comprar. SoloPrecio no incluye todos los comercios; también es posible que alguna ficha externa agrupe variantes equivocadas, por eso hay que verificar los detalles en la tienda.

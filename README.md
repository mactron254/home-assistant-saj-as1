# SAJ AS1 para Home Assistant

Integración de Home Assistant para la batería [SAJ](https://www.saj-electric.com/) AS1, a través de su stick WiFi AIO3.

La AS1 es una batería doméstica con su propio inversor, pensada para añadirla a una instalación solar que ya existe. El AIO3 es el stick WiFi que la conecta a tu red y a la aplicación de SAJ. Esta integración le pregunta a él, por Modbus TCP.

- Lee la batería en tu red local, sin la nube de SAJ.
- Sus entidades encajan en el **panel de Energía** sin ayudantes, plantillas ni cambios de signo.
- **Cambia el modo y las franjas horarias** de carga y descarga, desde una tarjeta para tus paneles o con automatizaciones. Solo si tú se lo permites: de serie, no cambia nada.

> [!IMPORTANT]
> **Lo que todavía no se ha hecho nunca en una batería de verdad: cambiar el modo desde Home Assistant y guardar desde la tarjeta.** Solo se ha probado con un equipo simulado. La primera vez, comprueba el resultado en la aplicación de SAJ.
>
> Las lecturas funcionan en un Home Assistant de verdad desde diciembre de 2026, y las franjas ya se han cambiado con las acciones en una batería de verdad. Todo ello con una sola batería de un módulo: con varias baterías o varios módulos, solo se ha probado con equipos simulados.

> [!WARNING]
> **No la uses a la vez que [`saj_as1_modbus`](https://github.com/mactron254/home-assistant-saj-as1-modbus) con el mismo AIO3.** Cada una abre su propia conexión, y el AIO3 no lleva bien dos a la vez. Deshabilita antes la entrada de la integración anterior: su historial se conserva. Si las dos están activas, Home Assistant te avisará en *Reparaciones*. Tienes los pasos en [Si vienes de `saj_as1_modbus`](#si-vienes-de-saj_as1_modbus).

## Para qué sirve

- **Ver tu energía en un solo sitio:** cuánto compras, vendes, produces, guardas y consumes, cada hora y cada día, en el panel de Energía.
- **Aprovechar los excedentes:** encender el termo o cargar el coche cuando la batería está llena y sobra sol.
- **Saber cuánto aguanta la batería:** el tiempo que le queda para llenarse o para agotarse con el consumo que hay.
- **Decidir cuándo carga y descarga:** por ejemplo, cargar de madrugada con la tarifa barata y gastar la batería en las horas caras.
- **Enterarte a tiempo:** recibir un aviso si la batería da un error, se está agotando o deja de responder.
- **Vigilar su estado:** ciclos, salud y temperatura, para ver cómo envejece.

## Equipos compatibles

| Equipo | Funciona |
| --- | --- |
| SAJ [AS1-3KS-5.1](https://img.saj-electric.com/file/AS1-3KS-5.1-20220602051443921.pdf) (3 kW, 5,1 kWh) con el stick **AIO3** | Sí. Es el equipo con el que se han probado las lecturas y los cambios de franjas |
| Otros modelos de la serie AS1 con el AIO3 | Debería, pero no se ha probado |
| Serie AS1 con otro stick o por cable | No se ha probado |
| Otros equipos de SAJ, como los inversores solares o los híbridos | No. La integración lo comprueba y los rechaza |

Para algunos inversores solares de SAJ, Home Assistant ya trae otra integración, [SAJ Solar Inverter](https://www.home-assistant.io/integrations/saj/). No tiene relación con esta.

## Requisitos

- Home Assistant **2026.12.3** o posterior.
- Una SAJ AS1 con el stick AIO3 conectado a tu red.
- Una dirección IP fija para el AIO3, que se reserva en el router. **Home Assistant no detecta solo un cambio de IP.**

<!-- ha-marketplace:exclude-start -->

## Instalación

Se instala desde el **Marketplace** de Home Assistant, que está en **Configuración**. Es lo que antes se llamaba HACS: desde la versión 2026.11 viene incluido.

### Con el enlace

1. Pulsa este botón y elige abrirlo en tu Home Assistant:

   [![Abrir el repositorio en el Marketplace de tu Home Assistant](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=mactron254&repository=home-assistant-saj-as1&category=integration)

2. Confirma que quieres añadir el repositorio. Si te lo pide, conecta antes tu cuenta de GitHub: hace falta para añadir repositorios por enlace.
3. Pulsa **Instalar**.

Si el botón no funciona, ve a **Configuración > Marketplace > Añadir desde enlace**, pega `https://github.com/mactron254/home-assistant-saj-as1` y elige el tipo **Integración**.

### Con el buscador

Busca **SAJ AS1** en **Configuración > Marketplace > Explorar** y pulsa **Instalar**.

> [!NOTE]
> **El buscador solo la encontrará cuando la acepten en el catálogo.** La revisión puede tardar meses. Hasta entonces, usa el enlace.

### A mano

Copia la carpeta `custom_components/saj_as1` de este repositorio dentro de `custom_components`, en la carpeta de configuración de Home Assistant, y reinicia. Así no recibirás avisos de versiones nuevas.

### Actualizaciones

Las versiones nuevas aparecen en **Configuración**, como las de Home Assistant. Después de actualizar hay que reiniciar. La primera instalación desde el Marketplace no lo necesita.

<!-- ha-marketplace:exclude-end -->

## Configuración

Ve a **Configuración > Dispositivos y servicios > Añadir integración** y busca **SAJ AS1**.

<!-- ha-marketplace:exclude-start -->

[![Añadir la integración a tu Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=saj_as1)

<!-- ha-marketplace:exclude-end -->

| Campo | Qué poner | Dónde encontrarlo |
| --- | --- | --- |
| Dirección | La IP o el nombre de red del AIO3 | En la lista de dispositivos conectados de tu router |
| Puerto | `502` | Es el que usa el AIO3 |
| ID de unidad | `1` | Es el normal. Cámbialo solo si sabes que tu equipo usa otro |

Antes de guardar, la integración comprueba que el equipo es una SAJ AS1 y la lee una vez. Tarda unos segundos. Si falla, repite el intento antes de cambiar nada: el AIO3 deja a veces de aceptar conexiones durante un minuto.

No hay más opciones. Para cambiar cualquiera de los tres datos, abre el menú de la entrada y elige **Reconfigurar**.

Al terminar, la integración solo lee la batería. Para poder cambiarla, enciende [**Permitir cambios**](#permitir-los-cambios).

### Si el AIO3 cambia de dirección

La integración reconoce la batería por su número de serie, pero **no la busca en la red**. Si cambia la IP, las entidades pasan a «No disponible» hasta que indiques la nueva. Hay dos formas:

- **Reconfigurar**, en el menú de la integración.
- **Añadir la batería otra vez** con la dirección nueva. Home Assistant ve que es la misma y actualiza la entrada que ya tienes, sin crear otra.

En los dos casos se conservan las entidades y su historial. Si en la dirección nueva responde otra batería, **Reconfigurar** no cambia nada y te avisa.

Al arrancar o recargar, la integración comprueba el número de serie. Si el router ha dado la IP a otro equipo, no carga las entidades, para no mezclar sus datos con los de tu batería. Mientras funciona no lo vuelve a comprobar.

> [!NOTE]
> Si tu equipo no da su número de serie, la integración funciona igual, pero solo reconoce la batería por su dirección. En ese caso, usa siempre **Reconfigurar**: si la añades otra vez con otra IP, tendrás dos entradas.

### Varias baterías

Añade la integración una vez por batería, cada una con la IP de su AIO3. El número de serie no hay que escribirlo: la integración lo lee sola.

- **Otra subred:** no hace falta configurar nada especial. Basta con que Home Assistant pueda llegar a la IP del AIO3 por el puerto `502`.
- **Cuál es cuál:** cada entrada se llama **SAJ AS1** y lleva entre paréntesis los cuatro últimos caracteres del número de serie, por ejemplo «SAJ AS1 (0001)». Compáralos con la etiqueta de la batería.
- **Cambia el nombre de los dispositivos**, por ejemplo «Batería garaje» y «Batería sótano». Los dos se llaman **SAJ AS1** al principio, y los identificadores de la segunda acaban en `_2`. Si quieres que los identificadores lleven el nombre nuevo, usa **Volver a crear los IDs de entidad** en la página del dispositivo. Hazlo antes de configurar el panel de Energía o crear automatizaciones.

Si una batería falla o la quitas, las demás siguen funcionando. Para el panel de Energía, mira [Con varias baterías](#con-varias-baterías).

### Si te cambian la batería

La integración reconoce la batería por el número de serie del equipo. Por eso, **una batería de sustitución es para ella una batería nueva**, aunque esté en el mismo sitio y con la misma IP.

**Si solo cambian un módulo** y el equipo sigue siendo el mismo, no hay que hacer nada. Todo continúa igual.

**Si cambian el equipo entero**, sigue estos pasos en orden:

1. **Apunta lo que hayas personalizado:** nombres, áreas e identificadores de las entidades. Se pierden al eliminar la entrada.
2. **Elimina la entrada de la batería vieja** en **Configuración > Dispositivos y servicios > SAJ AS1**. El historial del panel de Energía no se borra.
3. **Si la batería nueva no está a estrenar**, mira en la aplicación de SAJ cuánta energía lleva contada. Lee antes [qué pasa con el panel de Energía](#el-panel-de-energía-con-la-batería-nueva).
4. **Añade la batería nueva** como la primera vez, con la dirección de su AIO3. Sus entidades reciben los mismos identificadores que tenían las otras al principio, así que el panel de Energía, los paneles y las automatizaciones que los usen siguen funcionando.
5. **Repite lo que hayas personalizado** y enciende **Permitir cambios**, que vuelve a estar apagado.
6. **Elige otra vez la batería** en la tarjeta y en las acciones que lleven `device_id`. El dispositivo es otro.

| Qué | Cómo queda |
| --- | --- |
| Historial y panel de Energía | Continúan: lo de la batería nueva se suma a lo anterior |
| Energías totales | Las que haya contado la batería nueva. Lo que la integración [sumaba](#la-energía-que-el-equipo-olvida) a la vieja se olvida |
| Capacidad real | Se aprende de nuevo |
| Modo y franjas | Los que tenga puestos la batería nueva |

> [!WARNING]
> **Elimina la vieja antes de añadir la nueva.** Si las dos están a la vez, aunque la vieja esté deshabilitada, los identificadores de la nueva acaban en `_2` y se quedan así aunque luego borres la otra. El historial tampoco continúa.

Si no haces nada, la entrada vieja sigue leyendo lo que haya en esa dirección hasta que se recargue o se reinicie Home Assistant, y mezcla los datos de las dos baterías. No puede cambiar nada: antes de cada cambio comprueba el número de serie. Al recargarse, deja de funcionar y avisa de que «En esta dirección responde otro equipo».

#### El panel de Energía con la batería nueva

- **Lo que la batería nueva ya haya contado aparece de golpe**, en la hora en que la añades. Si está a estrenar, no se nota. Si trae cientos de kWh, verás una barra enorme.
- **Si pasan más de 10 días entre la vieja y la nueva**, esa hora sale con un valor negativo enorme. Home Assistant guarda 10 días de los datos que necesita para continuar un contador. Si has cambiado `purge_keep_days`, son los días que hayas puesto.

Las dos cosas se corrigen en **Configuración > Herramientas > Estadísticas**. Busca la entidad, abre **Ajustar una estadística**, elige esa hora y escribe el valor correcto.

## Panel de Energía

Ve a **Configuración > Energía** y rellena cada apartado así. Los nombres son los que aparecen con Home Assistant en español.

### 1. Red eléctrica → Añadir conexión a la red

| Casilla | Entidad |
| --- | --- |
| Energía importada de la red | **Energía total importada de la red** |
| Energía exportada a la red | **Energía total exportada a la red** |
| Tipo de medición de potencia | **Estándar** |
| Sensor de potencia | **Potencia de la red** |

### 2. Paneles solares → Añadir producción solar

| Casilla | Entidad |
| --- | --- |
| Producción de energía solar | **Energía solar total** |
| Energía de producción solar (es la casilla de potencia) | **Potencia solar** |

### 3. Almacenamiento en batería en casa → Añadir sistema de baterías

| Casilla | Entidad |
| --- | --- |
| ¿Qué mide tu batería? | **Solo entrada y salida total** |
| Energía cargada en la batería | **Energía total cargada en la batería** |
| Energía descargada de la batería | **Energía total descargada de la batería** |
| Tipo de medición de potencia | **Estándar** |
| Potencia de la batería | **Potencia de la batería** |
| Sensor de estado de carga de la batería | **Estado de carga de la batería** |

### 4. Consumo doméstico → Añadir contador doméstico (opcional)

| Casilla | Entidad |
| --- | --- |
| Energía del hogar | **Energía total consumida** |
| Potencia del hogar | **Potencia de consumo** |

### Con varias baterías

- **Baterías:** añade un sistema de baterías por cada una, con sus propias entidades.
- **Red eléctrica:** si todas miden la misma conexión a la red, usa las entidades de **una sola**. Con las de dos, la energía se contaría dos veces.
- **Paneles solares y consumo doméstico:** sigue la misma regla. Añade los de una sola batería si todas miden los mismos paneles o el mismo consumo.

Para saber si miden lo mismo, compara la **Potencia de la red** de cada una: si los valores son casi iguales todo el tiempo, es la misma conexión.

### Signos y primeros datos

No elijas nunca **Invertido**: los signos ya son los que espera el panel.

Usa siempre las energías **totales**, no las de **hoy**. El panel ya calcula solo lo de cada día.

| Entidad | Valor positivo | Valor negativo |
| --- | --- | --- |
| Potencia de la red | importa | exporta |
| Potencia de la batería | descarga | carga |

El panel calcula por horas, así que los primeros datos tardan hasta dos horas en aparecer. Mientras tanto puede avisar de que faltan estadísticas.

### ¿Cuadra con la factura?

Compara un mes completo del panel con la factura. En una instalación con otro medidor en la misma conexión, la importación se quedó un 5 % por debajo de lo que marcaba ese medidor.

**Los totales no tienen por qué coincidir con los de la aplicación de SAJ.** El equipo olvida casi cada medianoche parte de la energía que ha contado, y la integración se la vuelve a sumar. [Más abajo](#la-energía-que-el-equipo-olvida) se explica.

Los medidores del equipo solo ven lo que tienen detrás. Si un cargador de coche está conectado antes que ellos, su consumo no aparece. En ese caso, usa para la red un medidor que lo vea todo.

### Si tu casa es trifásica

La **Potencia de la red** es la suma de las tres fases. Por eso puede ser casi cero aunque una fase esté exportando y las otras importando. Se ha comprobado en una instalación con dos medidores trifásicos, uno en la red y otro en los paneles.

## Cambiar el modo y las franjas

La batería trabaja en uno de estos modos:

| Modo | Qué hace |
| --- | --- |
| **Autoconsumo** | El sol alimenta primero la casa, y lo que sobra carga la batería |
| **Por horario** | La batería carga y descarga en las franjas que le pongas |
| **Reserva** | La batería guarda la carga por si se va la luz |

Una **franja** es un rato en el que la batería carga o descarga. Tiene inicio, fin, días de la semana y potencia. Puedes tener hasta 7 de carga y 7 de descarga, o ninguna.

**La batería solo sigue sus franjas en el modo Por horario.** Cambiar una franja aquí nunca cambia el modo.

**En el modo Por horario y fuera de las franjas, la batería se queda parada:** no carga ni con el sol que sobra, que se va a la red. Se ha visto en una batería, durante unos minutos. Si tienes paneles, vuelve a **Autoconsumo** cuando acabe la franja, como en [este ejemplo](#cargar-de-madrugada).

### Permitir los cambios

De serie, Home Assistant solo lee la batería. Para que pueda cambiarla, enciende **Permitir cambios** en la página del dispositivo.

- **Vale para todo:** la tarjeta, la entidad **Modo de la batería** y las acciones de las automatizaciones.
- **Mientras está apagado, cada intento da un error** que lo explica, y la batería no recibe nada. Ver las franjas sí funciona.
- **Se recuerda** al reiniciar Home Assistant.
- **Al actualizar desde la versión 0.2 también empieza apagado.** Las automatizaciones que cambien la batería fallarán hasta que lo enciendas.

No es un candado para las personas: quien puede manejar tus dispositivos en Home Assistant también puede encenderlo. Sirve para que nada cambie la batería sin que tú lo hayas decidido.

### La tarjeta

Viene con la integración, sin nada más que instalar. En tu panel, elige **Añadir tarjeta** y busca **SAJ AS1**. Si acabas de instalar o de actualizar la integración, recarga antes la página.

- Arriba se elige el **modo**.
- El **dibujo de la semana** muestra a qué horas carga y descarga cada día. Cambia mientras editas, antes de guardar.
- Debajo están las **franjas en uso**. Pulsa una para cambiarla o quitarla, y **Añadir** para poner otra. Cada una conserva su número aunque quites las demás.
- Al cambiar algo aparecen dos botones. **Guardar** lo envía todo a la batería de una vez. Hasta entonces no cambia nada, y **Descartar** deja la tarjeta como estaba.

Toma los colores, las letras y las esquinas del tema que uses, claro u oscuro. Funciona en todos los tipos de vista: secciones, mampostería, barra lateral y panel. Se adapta al sitio que tenga, desde media sección en un móvil hasta la pantalla entera de un ordenador.

| Opción | Para qué sirve | Si no la pones |
| --- | --- | --- |
| Batería (`device_id`) | Elegir la batería. Solo hace falta si tienes más de una | Usa la única que hay |
| Título (`title`) | El texto de arriba | El nombre del dispositivo, si has elegido batería, o «Batería» |
| Ocultar el título (`hide_title`) | Quitarlo, por ejemplo si la sección ya tiene un encabezado | Se muestra |

En YAML es `type: custom:saj-as1-card`. También puedes cambiar solo el modo con la entidad **Modo de la batería**, por ejemplo con una tarjeta de tipo Mosaico.

### Reglas de las franjas

- **Dos franjas no se pueden pisar** el mismo día, ni aunque una sea de carga y otra de descarga. No se sabe qué hace la batería en ese caso, así que la integración no lo guarda. Una sí puede empezar a la hora en que acaba otra.
- **El fin tiene que ser posterior al inicio, el mismo día.** Lo más tarde es 23:59. Para pasar de medianoche hacen falta dos franjas, una hasta las 23:59 y otra desde las 00:00.
- **La potencia va de 0 a 3000 W, de 30 en 30.** La batería la guarda como un porcentaje. Si pones 1000 W, se queda en 990 W.
- **Quitar una franja la desactiva.** La batería recuerda sus horas, pero no la usa.
- **Los números no se recolocan.** Si quitas la 1 y dejas la 2, sigue siendo la 2, para que tus automatizaciones cambien siempre la misma. No se ha comprobado cómo muestra la aplicación de SAJ un hueco entre los números.

Según la aplicación de SAJ, en una franja de descarga se vierte a la red lo que la casa no gaste. Tenlo en cuenta al elegir la potencia.

Si la aplicación de SAJ ha guardado franjas que no cumplen estas reglas, se muestran como están y no te impiden cambiar las demás.

### Qué pasa al guardar

La integración lee primero lo que tiene la batería, escribe solo lo que cambia y lo vuelve a leer para confirmarlo. **Tarda unos 10 segundos para un cambio pequeño, y más de un minuto si el AIO3 rechaza algún intento.** Mientras tanto no se leen las potencias.

- Una franja a medio escribir nunca está en uso, y el modo se cambia siempre al final.
- Si algo falla, verás un error que dice qué ha pasado. Una franja que se estaba cambiando puede haberse quedado sin usar. Vuelve a guardar para terminar el cambio.
- Si alguien ha cambiado los ajustes desde la aplicación de SAJ mientras editabas la tarjeta, no se guarda nada y te avisa.
- Los cambios hechos en la aplicación de SAJ tardan hasta 5 minutos en verse aquí.

### Si también usas la aplicación de SAJ

Esto es lo que hizo la aplicación (Elekeeper) en las pruebas con una batería de verdad:

- **Al guardar franjas, pone la batería en el modo Por horario.** Si la quieres en **Autoconsumo**, vuelve a elegirlo después.
- **Al quitar una franja que no era la última, quitó la que no era.** En la pantalla parecía bien, pero la batería se quedó con la que se había quitado y sin la siguiente. Se vio una vez. Después de quitar una, cierra la aplicación, ábrela de nuevo y comprueba lo que ha quedado.

### Acciones para automatizaciones

Las dos que cambian la batería necesitan que [**Permitir cambios**](#permitir-los-cambios) esté encendido. Las tres tienen el campo `device_id`, para elegir la batería. Solo hace falta si tienes más de una. Más abajo hay [ejemplos](#cargar-de-madrugada).

**`saj_as1.set_slot`** cambia una franja. Lo que no pongas se queda como está.

| Campo | Obligatorio | Valor |
| --- | --- | --- |
| `type` | Sí | `charge` (carga) o `discharge` (descarga) |
| `slot` | Sí | Número de la franja, del 1 al 7 |
| `enabled` | No | `true` para usarla, `false` para quitarla |
| `start`, `end` | No | Inicio y fin, por ejemplo `"01:00"` |
| `days` | No | Lista con `mon`, `tue`, `wed`, `thu`, `fri`, `sat` y `sun` |
| `power` | No | Potencia en W, de 0 a 3000 |

Para estrenar una franja hay que poner `enabled: true`. Sin eso se guardan sus datos, pero la batería no la usa.

**`saj_as1.set_slots`** reemplaza las franjas. Tiene dos campos, `charge` y `discharge`, y hace falta al menos uno. Cada uno es la lista completa: las que no estén en ella se quitan, y una lista vacía `[]` las quita todas. Si no pones un campo, las franjas de ese tipo no cambian. Cada franja necesita `slot`, `start`, `end`, `days` y `power`.

**`saj_as1.get_slots`** devuelve el modo y las franjas en uso, con los mismos nombres: `mode`, `charge` y `discharge`. Son los de la última lectura, de hace 5 minutos como mucho en condiciones normales.

Para cambiar el modo, usa la acción `select.select_option` con **Modo de la batería**. Las opciones son `self_use`, `time_of_use` y `backup`.

Cuando una acción termina sin error, la batería ya ha confirmado el cambio. Si falla, la automatización se para en ese paso.

Hace falta permiso para controlar la batería, que los usuarios normales de Home Assistant tienen.

## Entidades

Todas están en el dispositivo **SAJ AS1**. Los identificadores dependen del idioma de Home Assistant. En español empiezan por `sensor.saj_as1_`, por ejemplo `sensor.saj_as1_potencia_solar`. Los de **Error** y **Advertencia** empiezan por `binary_sensor.saj_as1_`. El de **Modo de la batería** es `select.saj_as1_modo_de_la_bateria`, y el de **Permitir cambios**, `switch.saj_as1_permitir_cambios`.

### Activadas de serie

| Entidad | Unidad | Qué mide |
| --- | --- | --- |
| Potencia de la red | W | Lo que pasa por tu conexión a la red. Positiva al importar, negativa al exportar |
| Potencia solar | W | Lo que producen los paneles |
| Potencia de la batería | W | Positiva al descargar, negativa al cargar |
| Potencia de consumo | W | Lo que gasta la casa. Es un cálculo: [más abajo](#la-potencia-de-consumo) se explica |
| Potencia de carga y de descarga de la batería | W | Lo mismo que **Potencia de la batería**, en dos entidades que nunca son negativas |
| Potencia importada de la red y exportada a la red | W | Lo mismo que **Potencia de la red**, en dos entidades que nunca son negativas |
| Modo de la batería | – | Autoconsumo, Por horario o Reserva. Se puede cambiar. [Más arriba](#cambiar-el-modo-y-las-franjas) se explica |
| Estado de la batería | – | Cargando, Descargando o En reposo, que es por debajo de 30 W |
| Estado de carga de la batería | % | Cuánta carga le queda |
| Energía total importada de la red | kWh | Lo comprado desde que se instaló el equipo |
| Energía total exportada a la red | kWh | Lo vertido a la red |
| Energía total cargada en la batería | kWh | Lo que ha entrado en la batería |
| Energía total descargada de la batería | kWh | Lo que ha salido de la batería |
| Energía total consumida | kWh | Lo que ha gastado la casa |
| Energía solar total | kWh | Lo que han producido los paneles |
| Energía importada de la red, exportada a la red, cargada en la batería, descargada de la batería, consumida y solar **hoy** | kWh | Lo mismo que las seis totales, pero solo de hoy. [Más abajo](#la-energía-de-hoy) se explica |
| Tiempo restante de carga | h | Lo que le falta para llenarse. [Más abajo](#el-tiempo-restante) se explica |
| Tiempo restante de descarga | h | Lo que le falta para llegar a su carga mínima |
| Capacidad real de la batería | kWh | La energía que da de verdad, del 100 % al 0 %. Se aprende con el uso: [más abajo](#la-capacidad-real) se explica |
| Permitir cambios | – | Deja que Home Assistant cambie el modo y las franjas. Apagado de serie. [Más arriba](#permitir-los-cambios) se explica |
| Error | – | Se activa si el equipo da un error. [Más abajo](#errores-y-advertencias) se explica |
| Advertencia | – | Se activa si el equipo da una advertencia |

### Desactivadas de serie

Puedes activarlas desde la página del dispositivo.

| Entidad | Unidad | Qué mide |
| --- | --- | --- |
| Potencia de red a consumo | W | La parte de la importación que va a la casa, sin la que carga la batería |
| Potencia de solar a red | W | La parte de la exportación que viene de los paneles |
| Potencia de batería a consumo | W | La parte de la descarga que va a la casa |
| Módulos de batería | – | Cuántos módulos detecta el equipo |
| Ciclos de la batería | – | Ciclos de carga hechos |
| Estado de salud de la batería | % | Capacidad que conserva, según el equipo |
| Tensión y corriente de la batería | V, A | Corriente positiva al descargar |
| Temperatura de la batería | °C | |
| Tensión, corriente y frecuencia de la red | V, A, Hz | |
| Temperatura del disipador | °C | La del inversor |
| Modo de trabajo | – | Qué hace el inversor: En espera, En funcionamiento, Fallo… [Solo se han visto los dos primeros](#limitaciones-conocidas) |
| Modo de usuario | – | Lo mismo que **Modo de la batería**, solo para verlo |
| Límite de potencia de carga y de descarga | % | Los del primer tramo horario |
| Energía total consumida de la red (parcial) | kWh | Se queda por debajo de la importación real. No la uses en el panel de Energía |

### La energía de hoy

Son seis entidades que **vuelven a 0 a medianoche**, según la hora de tu Home Assistant. Tardan medio minuto como mucho en hacerlo.

- **El primer día ya sale completo**, aunque instales la integración por la tarde: empieza con lo que el equipo lleva contado hoy.
- **Se conserva** al reiniciar Home Assistant y al recargar la integración.
- **Los últimos 5 o 10 minutos antes de medianoche pueden contar para el día siguiente**, porque los contadores se leen cada 5 minutos.
- **Si Home Assistant estaba apagado a medianoche**, ese día empieza con lo que el equipo dice que lleva contado.
- **Puede variar unas centésimas respecto a la aplicación de SAJ**, por esos minutos de medianoche.

### La potencia de consumo

Es la potencia solar, más la de la red, más lo que la batería entrega, menos lo que toma. Todo sale de la misma lectura.

El equipo también da una potencia de la casa, pero no es fiable, y la integración no la usa:

- Con la batería en reposo, dice 0 W hasta que la casa pasa de unos 150 W.
- Mientras la batería carga o descarga, cuenta como consumo lo que se exporta a la red y lo que gasta el propio inversor.

Está en los diagnósticos, como `reported_load_power`.

### El tiempo restante

**Tiempo restante de carga** dice cuánto falta para llegar al 100 %. **Tiempo restante de descarga**, cuánto falta para llegar a la carga mínima que tenga configurada la batería, que es donde deja de descargarse.

- **Depende de lo que esté pasando ahora.** Usa la potencia media de la batería en los últimos 10 minutos, así que sigue el consumo de la casa sin dar saltos.
- **Solo hay uno de los dos cada vez.** Mientras la batería se carga, el de descarga es «Desconocido», y al revés. Si está parada, lo son los dos.
- **Usa la capacidad real de la batería** cuando ya la ha aprendido. Hasta entonces, la que dice el equipo: 5,12 kWh por módulo, menos el desgaste que él calcula.

> [!NOTE]
> **Es una estimación, y con una batería gastada es optimista.** Una batería así puede bajar despacio hasta la mitad y hundirse después de golpe, y este cálculo supone que siempre baja igual. Cerca del 100 % también tarda más, porque la carga se frena.

### La capacidad real

El equipo puede decir que la batería conserva más capacidad de la que tiene. Por eso la integración la mide: compara cuánto baja la carga con la energía que ha salido, y cuánto sube con la que ha entrado.

- **Al principio es «Desconocido».** Hace falta una descarga seguida de al menos el 50 %, por ejemplo del 90 % al 40 %. Con descargas más cortas no aprende.
- **Es la mediana de las 5 últimas**, así que una medida rara no la cambia.
- **Lo que muestra es lo que la batería da.** Para cargarse necesita más, y eso se mide aparte. Solo se usa para el **Tiempo restante de carga**.
- **Se conserva** al reiniciar Home Assistant. Se pierde si borras la entrada.

Es una medida aproximada: supone que el porcentaje de carga del equipo es correcto. Sirve para ver cómo cambia con los meses, no para reclamar una garantía por sí sola.

### Errores y advertencias

El equipo distingue entre errores, que son fallos, y advertencias, que son menos graves. Una advertencia no siempre pide hacer algo: también hay una para cuando queda poca carga en la batería.

**Error** y **Advertencia** muestran «Problema» mientras haya algo activo. Al abrir la entidad, el atributo **Causas** dice qué es, por ejemplo «Tensión de la batería demasiado alta». Si hay varias a la vez, aparecen todas. Cuando el equipo deja de avisar, la lista se vacía.

> [!IMPORTANT]
> **Todavía no se han probado con un fallo de verdad.** Los códigos son los que SAJ publica para la AS1, pero dónde los guarda el equipo se ha deducido del protocolo de otros inversores de la marca. Si la pantalla del equipo o la aplicación de SAJ muestran un fallo, hazles caso aunque aquí no aparezca nada, y [cuéntalo](#informar-de-un-fallo).

Los números de los códigos de SAJ están en [`docs/protocol.md`](docs/protocol.md#faults), en inglés.

## Cómo se actualizan los datos

La integración pregunta al AIO3 cada cierto tiempo. El AIO3 no avisa por su cuenta cuando algo cambia.

| Datos | Se leen cada |
| --- | --- |
| Potencias y estado de carga | 30 s |
| Estado de la batería, de la red y del inversor, con sus errores y advertencias | 1 min |
| Contadores de energía, modo, franjas, carga mínima y límites de potencia | 5 min |

Los intervalos no se pueden cambiar, y pedir una actualización a mano no los adelanta. Son los que se probaron con el equipo.

### Cuándo aparecen como «No disponible»

El AIO3 rechaza lecturas sueltas y corta la conexión de vez en cuando. Para que esos fallos breves no llenen el historial de huecos, el último valor bueno se sigue mostrando un tiempo:

| Entidades | Pasan a «No disponible» tras |
| --- | --- |
| Potencia y estado de carga | 3 lecturas fallidas seguidas, entre minuto y medio y 2 minutos |
| Estado de la batería, de la red y del inversor, con sus errores y advertencias | unos 3 minutos sin una lectura buena |
| Contadores de energía y ajustes | unos 13 minutos sin una lectura buena |

Si no se puede conectar con el AIO3, **todas** pasan a «No disponible» a la vez, al tercer intento fallido seguido. Un corte de alrededor de un minuto, como los que hubo en las pruebas con el equipo, no llega a verse.

El registro lo anota una sola vez al perder el equipo y otra al recuperarlo, en el nivel `info`. Home Assistant no guarda ese nivel si no [se lo pides](#ver-qué-hace-la-integración). En cualquier caso, las entidades aparecen como «No disponible».

**Un contador que aún no se ha leído aparece como «No disponible», nunca como 0.** Con un 0 falso, Home Assistant volvería a sumar todo el total acumulado.

**Si un contador baja, la integración espera a la lectura siguiente para creérselo.** Mientras tanto, unos 5 minutos, los contadores de energía mantienen el valor anterior. Así, una lectura falsa no estropea el panel de Energía. Si las lecturas siguen sin tener sentido, los contadores pasan a «No disponible» en el plazo de la tabla.

Esa protección no cubre tres casos: un valor falso demasiado alto, la primera lectura de una entrada nueva, y el mismo valor falso dos veces seguidas.

### La energía que el equipo olvida

Casi cada medianoche, los contadores del equipo retroceden de golpe y siguen contando desde ahí. Lo que se pierde es energía de verdad, sobre todo de la red y del consumo de la casa: en un mes de diciembre, cerca de un tercio de la importación.

**La integración recuerda lo que falta y lo suma.** Por eso sus totales no bajan nunca, y con el tiempo quedan por encima de los de la aplicación de SAJ.

- **Se conserva** al reiniciar Home Assistant, al recargar la integración y al usar **Reconfigurar**.
- **Se pierde si borras la entrada.** Al añadirla otra vez, los totales vuelven a ser los del equipo.
- **Cuánto se está sumando** aparece en los [diagnósticos](#informar-de-un-fallo), en `energy_lost_by_the_device`.
- **Si un contador baja más de 100 kWh**, la integración entiende que se ha puesto a cero y empieza de nuevo con él. El registro guarda un aviso.

## Ejemplos de automatizaciones

Crea una automatización nueva, elige **Editar en YAML** en su menú y pega el ejemplo que te sirva. Cambia `switch.termo` y `notify.mobile_app_mi_movil` por los tuyos, y ajusta los números a tu casa.

### Encender el termo cuando sobra sol

Lo enciende si la batería está casi llena y llevas 5 minutos exportando más de 1500 W.

```yaml
alias: Encender el termo con excedentes
triggers:
  - trigger: numeric_state
    entity_id: sensor.saj_as1_potencia_de_la_red
    below: -1500
    for: "00:05:00"
conditions:
  - condition: numeric_state
    entity_id: sensor.saj_as1_estado_de_carga_de_la_bateria
    above: 95
actions:
  - action: switch.turn_on
    target:
      entity_id: switch.termo
```

Y lo apaga cuando la casa lleva 5 minutos tirando de la red o de la batería:

```yaml
alias: Apagar el termo sin excedentes
triggers:
  - trigger: numeric_state
    entity_id:
      - sensor.saj_as1_potencia_de_la_red
      - sensor.saj_as1_potencia_de_la_bateria
    above: 200
    for: "00:05:00"
actions:
  - action: switch.turn_off
    target:
      entity_id: switch.termo
```

### Avisar cuando queda poca batería

```yaml
alias: Aviso de batería baja
triggers:
  - trigger: numeric_state
    entity_id: sensor.saj_as1_estado_de_carga_de_la_bateria
    below: 20
actions:
  - action: notify.mobile_app_mi_movil
    data:
      message: "Queda un {{ states('sensor.saj_as1_estado_de_carga_de_la_bateria') }} % de batería."
```

Pon un número por encima de la carga mínima que tenga configurada tu batería. Al llegar a ella deja de descargarse, así que un aviso con ese mismo número puede no saltar nunca.

### Avisar si el equipo da un error

```yaml
alias: Aviso de error de la batería
triggers:
  - trigger: state
    entity_id: binary_sensor.saj_as1_error
    to: "on"
actions:
  - action: notify.mobile_app_mi_movil
    data:
      message: "La batería SAJ da un error. Abre la entidad Error en Home Assistant para ver la causa."
```

Para que avise también de las advertencias, añade `binary_sensor.saj_as1_advertencia` y cambia el texto.

### Avisar si la batería deja de responder

```yaml
alias: Aviso de batería sin conexión
triggers:
  - trigger: state
    entity_id: sensor.saj_as1_estado_de_carga_de_la_bateria
    to: unavailable
    for: "00:10:00"
actions:
  - action: notify.mobile_app_mi_movil
    data:
      message: "Home Assistant lleva 10 minutos sin datos de la batería SAJ."
```

### Cargar de madrugada

Este ejemplo y los tres siguientes cambian la batería, así que necesitan que [**Permitir cambios**](#permitir-los-cambios) esté encendido.

Con una franja de carga ya puesta, esto activa el modo **Por horario** a medianoche y vuelve a **Autoconsumo** a las 8:00:

```yaml
alias: Batería por horario de madrugada
triggers:
  - trigger: time
    at: "00:00:00"
    id: time_of_use
  - trigger: time
    at: "08:00:00"
    id: self_use
actions:
  - action: select.select_option
    target:
      entity_id: select.saj_as1_modo_de_la_bateria
    data:
      option: "{{ trigger.id }}"
```

### Ajustar la carga de cada noche

Cambia la potencia de la primera franja de carga según lo llena que esté la batería. Las horas y los días se quedan como estén:

```yaml
alias: Ajustar la carga de esta noche
triggers:
  - trigger: time
    at: "23:30:00"
actions:
  - action: saj_as1.set_slot
    data:
      type: charge
      slot: 1
      power: "{{ 3000 if states('sensor.saj_as1_estado_de_carga_de_la_bateria') | float(100) < 40 else 1500 }}"
```

### Cambiar el horario en invierno

Deja la batería con estas franjas y ninguna más:

```yaml
alias: Horario de invierno de la batería
triggers:
  - trigger: time
    at: "12:00:00"
conditions:
  - condition: template
    value_template: "{{ now().month == 11 and now().day == 1 }}"
actions:
  - action: saj_as1.set_slots
    data:
      charge:
        - slot: 1
          start: "01:00"
          end: "07:00"
          days: [mon, tue, wed, thu, fri]
          power: 2700
      discharge:
        - slot: 1
          start: "18:00"
          end: "22:00"
          days: [mon, tue, wed, thu, fri]
          power: 2400
```

### Quitar una franja y avisar de cómo queda

```yaml
alias: Quitar la segunda franja de carga
triggers:
  - trigger: time
    at: "09:00:00"
actions:
  - action: saj_as1.set_slot
    data:
      type: charge
      slot: 2
      enabled: false
  - action: saj_as1.get_slots
    response_variable: bateria
  - action: notify.mobile_app_mi_movil
    data:
      message: "Franjas de carga en uso: {{ bateria.charge | count }}."
```

Para volver a usarla con las mismas horas, basta con `enabled: true`.

## Limitaciones conocidas

- **Cambiar el modo desde Home Assistant no se ha hecho nunca en una batería de verdad.** Guardar desde la tarjeta, tampoco. Los dos funcionan con un equipo simulado. Las franjas se han cambiado en una batería de verdad con las acciones `set_slot` y `set_slots`. Comprueba tus primeros cambios en la aplicación de SAJ.
- **Solo cambia el modo y las franjas.** La carga mínima, la reserva y los demás ajustes se cambian en la aplicación de SAJ.
- **El mantenimiento manual no se puede elegir.** Si la batería está en él, la entidad lo muestra, y puedes sacarla de ahí eligiendo otro modo.
- **La potencia de las franjas es la de una AS1 de 3 kW.** La batería guarda un porcentaje, así que en un modelo de otra potencia los vatios no serían los de verdad.
- **No encuentra la batería en la red.** Hay que escribir su dirección, y ponerle una fija en el router.
- **El AIO3 no lleva bien dos conexiones a la vez.** Si otro programa lo lee por Modbus, los dos pueden perder datos.
- **No reacciona al instante.** Un cambio de potencia tarda hasta 30 segundos en verse, así que no sirve para regular un aparato segundo a segundo.
- **No protege de todas las lecturas falsas.** Solo de los contadores que bajan, y no siempre, como se explica [más arriba](#cuándo-aparecen-como-no-disponible).
- **El tiempo restante y la capacidad real son estimaciones.** El tiempo cambia con el consumo, y es optimista si la batería está gastada. Tampoco conoce la reserva del modo **Reserva**, que es otra distinta de la carga mínima. Mira [El tiempo restante](#el-tiempo-restante).
- **Los errores y las advertencias no se han probado con un fallo real.** Mira [Errores y advertencias](#errores-y-advertencias).
- **Los nombres del modo de trabajo vienen de otros inversores de SAJ.** En una AS1 solo se han visto «En espera» y «En funcionamiento», y los dos encajan. Si el equipo da un valor que no está en la lista, el estado es «Desconocido».

## Si vienes de `saj_as1_modbus`

Las dos integraciones pueden estar instaladas, pero **nunca activas a la vez con la misma batería**. Los nombres de esta guía son los de la versión 2.0.1 de la anterior. En las más antiguas pueden cambiar un poco.

### El cambio, paso a paso

1. **Apunta dónde usas las entidades antiguas:** paneles, automatizaciones, scripts y panel de Energía.
2. **Deshabilita la anterior.** En **Configuración > Dispositivos y servicios**, abre el menú de su entrada y elige **Deshabilitar**. No la elimines todavía. Su historial se conserva.
3. **[Instala esta](#instalación) y [añade la batería](#configuración)** con la misma dirección.
4. **Cambia las entidades** en tus paneles, automatizaciones y scripts, con las tablas de abajo. Las nuevas tienen otros identificadores, así que nada se cambia solo.
5. **Enciende [Permitir cambios](#permitir-los-cambios)** si alguna automatización cambia el modo o las franjas.
6. **Añade las entidades nuevas al [panel de Energía](#panel-de-energía).** Puedes dejar también las antiguas: como ya no cuentan nada, solo sirven para seguir viendo los días anteriores.
7. **Cuando todo funcione**, elimina la entrada anterior o déjala deshabilitada.

### Qué entidad sustituye a cada una

Búscalas por el nombre, porque los identificadores antiguos dependen de cuándo la instalaste.

| En `saj_as1_modbus` | Aquí |
| --- | --- |
| Potencia solar total | Potencia solar |
| Potencia casa | Potencia de consumo. La antigua no medía la casa entera |
| Potencia importada de red, exportada a red | Potencia importada de la red, exportada a la red |
| Potencia de red neta | Potencia de la red. Mismo signo |
| Potencia carga batería, descarga batería | Potencia de carga de la batería, de descarga de la batería |
| Potencia de batería neta | Potencia de la batería. Mismo signo |
| Estado de carga batería | Estado de carga de la batería |
| Energía solar total | Energía solar total |
| Energía carga batería total, descarga batería total | Energía total cargada en la batería, descargada de la batería |
| Energía casa total | Energía total consumida |
| Energía importada de red total | Energía total importada de la red. [No es el mismo dato](#las-energías-de-la-red-no-son-las-mismas) |
| Energía exportada a red total | Energía total exportada a la red. [No es el mismo dato](#las-energías-de-la-red-no-son-las-mismas) |
| Capacidad real batería | Capacidad real de la batería. Antes era un cálculo con la salud que dice el equipo, y ahora [se mide](#la-capacidad-real) |
| Tiempo hasta carga completa, descarga completa | Tiempo restante de carga, de descarga. El de descarga acaba ahora en la carga mínima, no en el 0 % |
| Número de baterías | Módulos de batería \* |
| Salud, voltaje, corriente, temperatura y ciclos de la batería | Estado de salud, tensión, corriente, temperatura y ciclos de la batería \* |
| Voltaje, corriente y frecuencia de red L1 | Tensión, corriente y frecuencia de la red \* |
| Temperatura disipador | Temperatura del disipador \* |
| Modo de funcionamiento | Modo de trabajo \*. Los estados tienen otros nombres |
| Contador de errores | No hay. Usa **Error** y **Advertencia** |
| Estado de conexión | No hay. Sin conexión, las entidades pasan a «No disponible» |

\* Desactivada de serie. Puedes activarla en la página del dispositivo.

### El modo y la potencia de las franjas

| En `saj_as1_modbus` | Aquí |
| --- | --- |
| Lista **Modo de usuario** | Lista **Modo de la batería** |
| Opciones `self_use`, `time_of_use` y `backup` | Las mismas |
| Opción `manual` | No se puede elegir. Si la batería está en él, se muestra |
| Opciones con nombre (`Autoconsumo`, `Horario de Uso`, `Reserva`), de antes de la versión 2.0.0 | `self_use`, `time_of_use` y `backup` |
| Número **Potencia de carga primera franja**, en % | Acción `saj_as1.set_slot` con `type: charge`, `slot: 1` y `power` |
| Número **Potencia de descarga primera franja**, en % | Lo mismo con `type: discharge` |
| Acción `saj_as1_modbus.set_profile` | `saj_as1.set_slot` para las potencias y `select.select_option` para el modo |

**La potencia va ahora en vatios:** multiplica el porcentaje por 30. Por ejemplo, el 50 % son 1500 W:

```yaml
- action: saj_as1.set_slot
  data:
    type: charge
    slot: 1
    power: 1500
```

La anterior ponía la franja para todos los días cada vez que cambiaba la potencia. Esta respeta los días que tenga.

### Las energías de la red no son las mismas

> [!WARNING]
> **La integración anterior usa los mismos nombres internos para otros registros.** No unas sus estadísticas con las de esta.

| Clave | Aquí | En `saj_as1_modbus` |
| --- | --- | --- |
| `total_grid_import_energy` | `0x40FD`, importación | `0x410D`, que se queda por debajo de la importación |
| `total_grid_export_energy` | `0x40F5`, exportación | `0x40FD`, que en realidad es importación |

Si en el panel de Energía tenías la **exportada** antigua como energía vertida, esos días muestran como vertido lo que compraste. Quítala de ahí si no quieres verlos así.

### Si vuelves a activar la anterior

Deshabilita antes esta, para que no lean la batería las dos. Además, si sus entidades siguen en el panel de Energía:

- **Lo que no contó mientras estaba deshabilitada aparece de golpe**, en la hora en que la activas.
- **Si ha estado más de 10 días deshabilitada**, esa hora sale con un valor negativo enorme.
- **Esa energía queda contada dos veces**, porque los mismos días ya están en las entidades de esta.

Para evitarlo, quita del panel las entidades antiguas antes de activarla. Si ya ha pasado, se corrige [igual que con una batería nueva](#el-panel-de-energía-con-la-batería-nueva).

## Problemas frecuentes

| Qué ves | Por qué pasa | Qué hacer |
| --- | --- | --- |
| «No se ha podido conectar» | El AIO3 está apagado, tiene otra IP, está ocupado con otro programa o ha dejado de aceptar conexiones un momento | Espera un minuto y repite. Si sigue igual, mira su IP en el router y cierra otros programas que lo lean por Modbus |
| «El equipo responde, pero no dice qué batería es» | El AIO3 ha rechazado esa lectura, o no es el de una AS1 | Repite el intento. Si sigue igual, revisa la IP y el ID de unidad |
| «El equipo responde, pero rechaza todos los registros» | Lo mismo que en el caso anterior | Lo mismo que en el caso anterior |
| «El equipo de esa dirección no es un SAJ AS1» | La IP es de otro equipo, o el ID de unidad no es el correcto | Busca la IP del AIO3 en el router |
| «En esta dirección responde otro equipo» | El router ha dado la IP del AIO3 a otro aparato, o te han cambiado la batería | Mira la IP nueva en el router y usa **Reconfigurar**. Después, resérvasela. Si la batería es otra, sigue [estos pasos](#si-te-cambian-la-batería) |
| «Los cambios en la batería están desactivados» | **Permitir cambios** está apagado, como de serie | [Enciéndelo](#permitir-los-cambios) en la página del dispositivo |
| «Dos integraciones están leyendo la misma batería», en *Reparaciones* | `saj_as1_modbus` sigue activa | Deshabilita su entrada. El aviso se cierra solo |
| La tarjeta no aparece, o sale «Custom element doesn't exist» | El navegador tiene la página abierta desde antes de instalar la integración | Recarga la página. En la aplicación del móvil, ciérrala y ábrela otra vez |
| «Esta batería no deja leer sus franjas» | El AIO3 rechaza esa lectura | El modo se puede cambiar igual. Recarga la entrada para volver a probar, y si sigue igual, [cuéntalo](#informar-de-un-fallo) |
| «La batería ha rechazado el cambio» o «no lo ha guardado entero» | El AIO3 rechaza peticiones sueltas de vez en cuando | Mira en la tarjeta cómo ha quedado y vuelve a guardar |
| Cortes frecuentes | Mala cobertura WiFi, u otro programa conectado al AIO3 | Acerca el router o un repetidor, y cierra el otro programa |
| Faltan datos en el panel de Energía recién configurado | El panel calcula por horas | Espera dos horas |

### Ver qué hace la integración

Para que el registro anote cuándo se pierden y se recuperan la conexión o parte de las lecturas, añade esto a `configuration.yaml` y reinicia:

```yaml
logger:
  logs:
    custom_components.saj_as1: info
```

### Informar de un fallo

Abre el menú de la entrada, elige **Descargar diagnósticos** y adjunta el fichero a la [incidencia](https://github.com/mactron254/home-assistant-saj-as1/issues). No incluye la dirección del AIO3, el número de serie ni el código de producto, pero sí las últimas lecturas y las franjas de la batería.

> [!CAUTION]
> El registro de esta integración no incluye el número de serie completo, solo los cuatro últimos caracteres, que forman parte del nombre de la entrada. El de `tmodbus`, la librería de Modbus de Home Assistant, sí lo incluye: escribe cada respuesta completa en hexadecimal. No lo publiques si lo has activado a mano o si tienes todo el registro en nivel `debug`.

## Desinstalar

1. En **Configuración > Dispositivos y servicios > SAJ AS1**, abre el menú de la entrada y elige **Eliminar**. Se borran el dispositivo y sus entidades.
2. Home Assistant pregunta si quieres desinstalar también SAJ AS1. Elige **Desinstalar** y reinicia. Si la copiaste a mano, borra la carpeta `custom_components/saj_as1` y reinicia.
3. Quita sus entidades del panel de Energía y de tus automatizaciones.
4. Quita la tarjeta **SAJ AS1** de tus paneles.

La batería se queda con el modo y las franjas que tenga en ese momento. Si reservaste una IP en el router solo para esto, puedes quitarla.

## Desarrollo

```bash
uv sync
uv run ruff format --check . && uv run ruff check .
uv run mypy
uv run pytest --cov
```

Los tests no usan ninguna batería: se conectan a un AIO3 simulado con valores inventados. Los de las reglas de la tarjeta necesitan [Node.js](https://nodejs.org/), y sin él se saltan. Algunos repiten cuándo y cómo falló el equipo real en las pruebas, con un reloj simulado, para comprobar un día entero en unos segundos.

La integración no abre conexiones Modbus propias. Pide una unidad compartida a la integración `modbus` de Home Assistant y se la entrega al paquete `api`, que decide qué leer y escribir, cuándo reintentar y cuánto esperar. Ese paquete no depende de Home Assistant. La tarjeta es un solo fichero de JavaScript, `frontend/saj-as1-card.js`, que no hay que compilar. Los registros, los signos y el comportamiento del AIO3 están explicados en [`docs/protocol.md`](docs/protocol.md), en inglés.

## Licencia

[MIT](LICENSE). Proyecto independiente, sin relación con SAJ Electric.

El logotipo y la marca SAJ son de SAJ Electric. Aquí solo sirven para identificar el equipo, y la licencia MIT no los incluye.

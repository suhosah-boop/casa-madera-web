import os
from datetime import datetime
from functools import wraps
from urllib.parse import quote
from werkzeug.utils import secure_filename
from flask import (
    Flask, render_template, request, redirect,
    url_for, flash, session, jsonify, send_from_directory
)
from dotenv import load_dotenv
import psycopg2
from psycopg2.extras import RealDictCursor

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "la_casa_de_la_madera_secret_2026")

BASE_DIR = app.root_path
IMAGENES_ROOT = os.path.join(BASE_DIR, "imagenes")
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "img")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

EXTENSIONES_IMG = (".jpg", ".jpeg", ".png", ".webp", ".gif")


def get_db():
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        raise RuntimeError("Falta DATABASE_URL en .env")
    return psycopg2.connect(db_url, cursor_factory=RealDictCursor)


def listar_imagenes_por_carpeta():
    """Lee las imágenes reales dentro de casa-madera-web/imagenes/<subcarpeta>."""
    mapa = {}
    if not os.path.isdir(IMAGENES_ROOT):
        return mapa

    for subcarpeta in sorted(os.listdir(IMAGENES_ROOT)):
        ruta_sub = os.path.join(IMAGENES_ROOT, subcarpeta)
        if not os.path.isdir(ruta_sub):
            continue
        urls = []
        for archivo in sorted(os.listdir(ruta_sub)):
            if archivo.lower().endswith(EXTENSIONES_IMG):
                rel_path = f"{subcarpeta}/{archivo}"
                urls.append("/imagenes/" + quote(rel_path, safe="/"))
        mapa[subcarpeta.lower()] = urls
    return mapa


def resolver_imagenes_producto(prod, mapa_carpetas):
    """Une imagen_url de la BD y las fotos de la carpeta correspondiente."""
    cat_txt = (prod.get("nombre_categoria") or "").lower()
    nom_txt = (prod.get("nombre_producto") or "").lower()
    combinado = f"{cat_txt} {nom_txt}"

    carpeta_match = None
    if any(k in combinado for k in ["puerta", "puertas"]):
        carpeta_match = "puertas"
    elif any(k in combinado for k in ["closet", "clóset", "ropero", "armario"]):
        carpeta_match = "closets"
    elif any(k in combinado for k in ["comedor", "mesa", "silla", "sillas"]):
        carpeta_match = "juego de comedor de 6 sillas"
    elif any(k in combinado for k in ["repar", "restaur", "mantenimiento", "arregl"]):
        carpeta_match = "reparacion"

    if not carpeta_match and mapa_carpetas:
        for clave in mapa_carpetas:
            if clave in combinado:
                carpeta_match = clave
                break

    galeria = list(mapa_carpetas.get(carpeta_match, [])) if carpeta_match else []

    if not galeria and mapa_carpetas:
        idx = (prod.get("id_producto") or 1) - 1
        claves = list(mapa_carpetas.keys())
        elegida = claves[idx % len(claves)]
        galeria = list(mapa_carpetas[elegida])

    img_bd = (prod.get("imagen_url") or "").strip()
    if img_bd and img_bd not in galeria:
        galeria.insert(0, img_bd)

    principal = galeria[0] if galeria else ""
    return principal, galeria


@app.route("/imagenes/<path:filename>")
def servir_imagen_carpeta(filename):
    if not os.path.isdir(IMAGENES_ROOT):
        return "Carpeta imagenes no encontrada", 404
    return send_from_directory(IMAGENES_ROOT, filename)


def obtener_o_crear_fecha(cur):
    ahora = datetime.now()
    dia_num = ahora.day
    mes_num = ahora.month
    anio_num = ahora.year
    meses_es = [
        "", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
        "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"
    ]

    cur.execute("SELECT id_dia FROM t_dia WHERE dia = %s", (dia_num,))
    row_d = cur.fetchone()
    if row_d:
        id_dia = row_d["id_dia"]
    else:
        cur.execute("INSERT INTO t_dia (dia) VALUES (%s) RETURNING id_dia", (dia_num,))
        id_dia = cur.fetchone()["id_dia"]

    cur.execute("SELECT id_mes FROM t_mes WHERE mes = %s", (mes_num,))
    row_m = cur.fetchone()
    if row_m:
        id_mes = row_m["id_mes"]
    else:
        cur.execute(
            "INSERT INTO t_mes (mes, nombre_mes) VALUES (%s, %s) RETURNING id_mes",
            (mes_num, meses_es[mes_num]),
        )
        id_mes = cur.fetchone()["id_mes"]

    cur.execute('SELECT "id_año" FROM "t_año" WHERE anio = %s', (anio_num,))
    row_a = cur.fetchone()
    if row_a:
        id_anio = row_a["id_año"]
    else:
        cur.execute('INSERT INTO "t_año" (anio) VALUES (%s) RETURNING "id_año"', (anio_num,))
        id_anio = cur.fetchone()["id_año"]

    return id_dia, id_mes, id_anio


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "empleado_id" not in session:
            flash("Inicia sesión como administrador para acceder al panel.", "error")
            return redirect(url_for("index"))
        return f(*args, **kwargs)
    return decorated


def guardar_imagen_producto(archivo, url_texto):
    if archivo and archivo.filename:
        nombre_seguro = secure_filename(archivo.filename)
        marca = datetime.now().strftime("%Y%m%d%H%M%S_")
        nombre_final = marca + nombre_seguro
        ruta_fisica = os.path.join(app.config["UPLOAD_FOLDER"], nombre_final)
        archivo.save(ruta_fisica)
        return f"/static/img/{nombre_final}"
    return (url_texto or "").strip() or None


@app.route("/", methods=["GET"])
def index():
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("SELECT * FROM t_cate_prod ORDER BY id_cate_prod")
        categorias = cur.fetchall()

        cur.execute(
            """
            SELECT p.id_producto, p.nombre_producto, p.medidas, p.precio,
                   COALESCE(p.imagen_url, '') AS imagen_url,
                   c.id_cate_prod, c.nombre_categoria, c.tipo_servicio
            FROM t_producto p
            LEFT JOIN t_cate_prod c ON p.id_cate_prod = c.id_cate_prod
            ORDER BY p.id_producto
            """
        )
        productos_raw = cur.fetchall()
        mapa_carpetas = listar_imagenes_por_carpeta()

        productos = []
        for p in productos_raw:
            item = dict(p)
            principal, galeria = resolver_imagenes_producto(item, mapa_carpetas)
            item["imagen_principal"] = principal
            item["galeria_imgs"] = galeria
            productos.append(item)

        cur.execute("SELECT * FROM t_pa ORDER BY id_pa")
        formas_pago = cur.fetchall()

        mis_cotizaciones = []
        mis_ordenes = []
        if "cliente_id" in session:
            cid = session["cliente_id"]
            cur.execute(
                """
                SELECT cot.id_cotizacion, p.nombre_producto, cot.medidas,
                       cot.cantidad, cot.precio, cot.estado_aprobacion
                FROM t_cotizacion cot
                LEFT JOIN t_producto p ON cot.id_producto = p.id_producto
                WHERE cot.id_cliente = %s
                ORDER BY cot.id_cotizacion DESC
                """,
                (cid,),
            )
            mis_cotizaciones = cur.fetchall()

            cur.execute(
                """
                SELECT ov.id_orden, ov.orden_servicio, ov.estado_construccion,
                       ov.estado_pedido, ov.total, e.estado_entrega, e.direccion_entrega
                FROM t_orden_venta ov
                LEFT JOIN t_entrega e ON ov.id_orden = e.id_orden
                WHERE ov.id_cliente = %s
                ORDER BY ov.id_orden DESC
                """,
                (cid,),
            )
            mis_ordenes = cur.fetchall()

        return render_template(
            "index.html",
            categorias=categorias,
            productos=productos,
            formas_pago=formas_pago,
            mis_cotizaciones=mis_cotizaciones,
            mis_ordenes=mis_ordenes,
        )
    finally:
        cur.close()
        conn.close()


@app.route("/registro_cliente", methods=["POST"])
def registro_cliente():
    nombres = request.form.get("nombres", "").strip()
    dni = request.form.get("dni", "").strip() or None
    celular = request.form.get("celular", "").strip()
    correo = request.form.get("correo", "").strip()
    direccion = request.form.get("direccion", "").strip()
    distrito = request.form.get("distrito", "").strip()
    contrasena = request.form.get("contrasena", "").strip()

    if not nombres or not correo or not contrasena:
        flash("Completa nombres, correo y contraseña.", "error")
        return redirect(url_for("index"))

    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("SELECT id_cliente FROM t_cliente WHERE correo = %s", (correo,))
        if cur.fetchone():
            flash("Ese correo ya está registrado. Inicia sesión.", "error")
            return redirect(url_for("index"))

        cur.execute(
            """
            INSERT INTO t_cliente (nombres, dni, celular, correo, direccion, distrito, contrasena)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING id_cliente, nombres
            """,
            (nombres, dni, celular, correo, direccion, distrito, contrasena),
        )
        cliente = cur.fetchone()
        conn.commit()
        session["cliente_id"] = cliente["id_cliente"]
        session["cliente_nombre"] = cliente["nombres"]
        flash(f"¡Bienvenido, {cliente['nombres']}! Tu cuenta fue creada.", "ok")
    except Exception as e:
        conn.rollback()
        flash(f"Error al registrar: {e}", "error")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("index"))


@app.route("/login_cliente", methods=["POST"])
def login_cliente():
    correo = request.form.get("correo", "").strip()
    contrasena = request.form.get("contrasena", "").strip()

    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT id_cliente, nombres FROM t_cliente WHERE correo = %s AND contrasena = %s",
            (correo, contrasena),
        )
        cliente = cur.fetchone()
        if cliente:
            session["cliente_id"] = cliente["id_cliente"]
            session["cliente_nombre"] = cliente["nombres"]
            flash(f"Hola de nuevo, {cliente['nombres']}.", "ok")
        else:
            flash("Correo o contraseña incorrectos.", "error")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("index"))


@app.route("/login_admin", methods=["POST"])
def login_admin():
    usuario = request.form.get("usuario", "").strip()
    contrasena = request.form.get("contrasena", "").strip()

    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            SELECT id_empleado, nombres, rol
            FROM t_empleado
            WHERE usuario = %s AND contrasena = %s
            """,
            (usuario, contrasena),
        )
        emp = cur.fetchone()
        if emp:
            session["empleado_id"] = emp["id_empleado"]
            session["empleado_nombre"] = emp["nombres"]
            session["empleado_rol"] = emp["rol"]
            flash(f"Acceso concedido al Taller ({emp['nombres']}).", "ok")
            return redirect(url_for("admin_panel"))
        flash("Usuario o contraseña de empleado incorrectos.", "error")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("index"))


@app.route("/logout")
def logout():
    session.clear()
    flash("Sesión cerrada correctamente.", "ok")
    return redirect(url_for("index"))


@app.route("/cotizar", methods=["POST"])
def crear_cotizacion():
    id_producto = request.form.get("id_producto")
    medidas = request.form.get("medidas", "").strip()
    cantidad = int(request.form.get("cantidad", "1") or 1)
    nombres = request.form.get("nombres", "").strip()
    celular = request.form.get("celular", "").strip()
    direccion = request.form.get("direccion", "").strip()
    distrito = request.form.get("distrito", "").strip()

    conn = get_db()
    cur = conn.cursor()
    try:
        id_dia, id_mes, id_anio = obtener_o_crear_fecha(cur)

        if "cliente_id" in session:
            id_cliente = session["cliente_id"]
        else:
            if not nombres:
                flash("Ingresa tu nombre o inicia sesión para cotizar.", "error")
                return redirect(url_for("index"))
            cur.execute(
                """
                INSERT INTO t_cliente (nombres, celular, direccion, distrito, contrasena)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id_cliente
                """,
                (nombres, celular, direccion, distrito, "invitado123"),
            )
            id_cliente = cur.fetchone()["id_cliente"]

        cur.execute("SELECT precio, medidas FROM t_producto WHERE id_producto = %s", (id_producto,))
        prod = cur.fetchone()
        precio_unit = prod["precio"] if prod else 0
        medidas_final = medidas or (prod["medidas"] if prod else "A medida")

        cur.execute(
            """
            INSERT INTO t_cotizacion
            (id_cliente, id_empleado, id_producto, id_dia, id_mes, "id_año", medidas, cantidad, precio, estado_aprobacion)
            VALUES (%s, 1, %s, %s, %s, %s, %s, %s, %s, 'Pendiente')
            """,
            (id_cliente, id_producto, id_dia, id_mes, id_anio, medidas_final, cantidad, precio_unit),
        )
        conn.commit()
        flash("¡Cotización enviada! Un maestro carpintero la revisará en el taller.", "ok")
    except Exception as e:
        conn.rollback()
        flash(f"No se pudo guardar la cotización: {e}", "error")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("index"))


@app.route("/api/asistente", methods=["POST"])
def api_asistente():
    data = request.get_json(silent=True) or {}
    msg = (data.get("mensaje") or "").strip().lower()

    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            SELECT p.nombre_producto, p.medidas, p.precio,
                   c.nombre_categoria, c.tipo_servicio
            FROM t_producto p
            LEFT JOIN t_cate_prod c ON p.id_cate_prod = c.id_cate_prod
            ORDER BY p.id_producto
            """
        )
        productos = cur.fetchall()

        cur.execute("SELECT forma_pago FROM t_pa ORDER BY id_pa")
        pagos = [r["forma_pago"] for r in cur.fetchall()]
    finally:
        cur.close()
        conn.close()

    coincidencias = []
    palabras_clave = [w for w in msg.replace(",", " ").split() if len(w) >= 4]
    for p in productos:
        texto_prod = f"{p['nombre_producto']} {p['nombre_categoria'] or ''}".lower()
        if any(w in texto_prod for w in palabras_clave):
            coincidencias.append(p)

    if coincidencias:
        lineas = []
        for p in coincidencias[:4]:
            med = p["medidas"] or "A medida"
            lineas.append(f"• {p['nombre_producto']} ({med}): S/ {float(p['precio']):.2f}")
        resp = (
            "Esto es lo que tenemos disponible en catálogo:\n"
            + "\n".join(lineas)
            + "\n\n¿Te gustaría cotizar alguno con tus medidas exactas?"
        )
        return jsonify({
            "respuesta": resp,
            "sugerencias": ["Ir a cotizar", "Formas de pago", "Tiempos de entrega"]
        })

    if any(k in msg for k in ["hola", "buenas", "buenos", "hey"]):
        resp = (
            "¡Hola! Bienvenido a La Casa de la Madera. Soy tu asesor virtual de carpintería.\n"
            "Puedo darte precios reales de puertas de madera, clósets, juegos de comedor o reparaciones."
        )
        sugs = ["Ver catálogo y precios", "Pagos digitales", "Tiempos de entrega"]

    elif any(k in msg for k in ["catalogo", "catálogo", "precio", "cuanto", "cuánto", "lista", "productos"]):
        lineas = [f"• {p['nombre_producto']}: S/ {float(p['precio']):.2f}" for p in productos[:6]]
        resp = "Estos son algunos de nuestros productos y servicios vigentes:\n" + "\n".join(lineas)
        sugs = ["Puertas de madera", "Clósets", "Comedores", "Reparación"]

    elif any(k in msg for k in ["pago", "yape", "plin", "tarjeta", "transferencia", "boleta", "factura", "adelanto"]):
        medios = ", ".join(pagos) if pagos else "Yape / Plin, Tarjeta y Transferencia Bancaria"
        resp = (
            f"Aceptamos pagos digitales verificados: {medios}.\n"
            "Trabajamos con 50% de adelanto al aprobar la cotización y 50% contra entrega. Emitimos Boleta o Factura."
        )
        sugs = ["Tiempos de entrega", "Cotizar a medida"]

    elif any(k in msg for k in ["entrega", "envio", "envío", "demora", "tiempo", "lima", "instalacion", "instalación"]):
        resp = (
            "Realizamos entrega e instalación en toda Lima Metropolitana.\n"
            "• Productos estándar: 5 a 8 días hábiles.\n"
            "• Muebles a medida (clósets / comedores): 10 a 15 días hábiles.\n"
            "Si creas tu cuenta, puedes ver el avance en tiempo real (En Taller → Acabado → En Ruta → Entregado)."
        )
        sugs = ["Ver catálogo y precios", "Pagos digitales"]

    elif any(k in msg for k in ["medida", "cotizar", "cotizacion", "cotización", "personalizado"]):
        resp = (
            "Para cotizar a medida solo baja a la sección 'Solicitar Cotización', elige el producto base "
            "e indica tus medidas aproximadas (ej. 2.10m x 0.90m). Un maestro carpintero revisará tu pedido."
        )
        sugs = ["Ver catálogo y precios", "Tiempos de entrega"]

    elif any(k in msg for k in ["repar", "barniz", "mantenimiento", "restaur", "arregl"]):
        resp = (
            "Ofrecemos reparación, ajuste de bisagras, lijado y barnizado para puertas de madera, clósets y comedores.\n"
            "Puedes enviarnos tu solicitud en el cotizador indicando qué mueble necesitas reparar."
        )
        sugs = ["Ir a cotizar", "Tiempos de entrega"]

    else:
        resp = (
            "No encontré ese término exacto, pero puedo ayudarte con:\n"
            "• Precios de puertas de madera, clósets, juegos de comedor o reparaciones\n"
            "• Medios de pago digitales y comprobantes\n"
            "• Tiempos de fabricación e instalación en Lima"
        )
        sugs = ["Ver catálogo y precios", "Pagos digitales", "Tiempos de entrega"]

    return jsonify({"respuesta": resp, "sugerencias": sugs})


@app.route("/admin")
@admin_required
def admin_panel():
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            SELECT cot.id_cotizacion, cl.nombres AS cliente, cl.celular, cl.direccion,
                   p.nombre_producto, cot.medidas, cot.cantidad, cot.precio,
                   (cot.cantidad * COALESCE(cot.precio, 0)) AS subtotal,
                   cot.estado_aprobacion
            FROM t_cotizacion cot
            LEFT JOIN t_cliente cl ON cot.id_cliente = cl.id_cliente
            LEFT JOIN t_producto p ON cot.id_producto = p.id_producto
            ORDER BY cot.id_cotizacion DESC
            """
        )
        cotizaciones = cur.fetchall()

        cur.execute(
            """
            SELECT ov.id_orden, ov.orden_servicio, cl.nombres AS cliente,
                   ov.estado_construccion, ov.estado_pedido, ov.total,
                   e.id_entrega, e.direccion_entrega, e.estado_entrega
            FROM t_orden_venta ov
            LEFT JOIN t_cliente cl ON ov.id_cliente = cl.id_cliente
            LEFT JOIN t_entrega e ON ov.id_orden = e.id_orden
            ORDER BY ov.id_orden DESC
            """
        )
        ordenes = cur.fetchall()

        cur.execute(
            """
            SELECT cp.id_com_pa, cp.id_orden, pa.forma_pago, cp.tipo_comprobante,
                   cp.tipo_pago, cp.monto, cp.estado_pago, cp.nro_operacion
            FROM com_pa cp
            LEFT JOIN t_pa pa ON cp.id_pa = pa.id_pa
            ORDER BY cp.id_com_pa DESC
            """
        )
        pagos = cur.fetchall()

        cur.execute(
            """
            SELECT p.*, COALESCE(p.imagen_url, '') AS imagen_url, c.nombre_categoria
            FROM t_producto p
            LEFT JOIN t_cate_prod c ON p.id_cate_prod = c.id_cate_prod
            ORDER BY p.id_producto
            """
        )
        productos = cur.fetchall()

        cur.execute("SELECT * FROM t_cate_prod ORDER BY id_cate_prod")
        categorias = cur.fetchall()

        cur.execute("SELECT * FROM t_material ORDER BY id_material")
        materiales = cur.fetchall()

        cur.execute("SELECT * FROM t_pa ORDER BY id_pa")
        formas_pago = cur.fetchall()

        return render_template(
            "admin.html",
            cotizaciones=cotizaciones,
            ordenes=ordenes,
            pagos=pagos,
            productos=productos,
            categorias=categorias,
            materiales=materiales,
            formas_pago=formas_pago,
        )
    finally:
        cur.close()
        conn.close()


@app.route("/admin/aprobar_cotizacion/<int:id_cot>", methods=["POST"])
@admin_required
def aprobar_cotizacion(id_cot):
    conn = get_db()
    cur = conn.cursor()
    try:
        id_dia, id_mes, id_anio = obtener_o_crear_fecha(cur)
        cur.execute(
            """
            SELECT cot.*, cl.direccion
            FROM t_cotizacion cot
            LEFT JOIN t_cliente cl ON cot.id_cliente = cl.id_cliente
            WHERE cot.id_cotizacion = %s
            """,
            (id_cot,),
        )
        cot = cur.fetchone()
        if not cot:
            flash("Cotización no encontrada.", "error")
            return redirect(url_for("admin_panel"))

        cur.execute(
            "UPDATE t_cotizacion SET estado_aprobacion = 'Aprobada' WHERE id_cotizacion = %s",
            (id_cot,),
        )
        total = float(cot["precio"] or 0) * int(cot["cantidad"] or 1)
        codigo_os = f"OS-{datetime.now().year}-{id_cot:04d}"

        cur.execute(
            """
            INSERT INTO t_orden_venta
            (id_cotizacion, id_cliente, id_empleado, id_dia, id_mes, "id_año", orden_servicio, estado_construccion, estado_pedido, total)
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'En Taller', 'Confirmado', %s)
            RETURNING id_orden
            """,
            (
                id_cot,
                cot["id_cliente"],
                session["empleado_id"],
                id_dia,
                id_mes,
                id_anio,
                codigo_os,
                total,
            ),
        )
        id_orden = cur.fetchone()["id_orden"]

        cur.execute(
            """
            INSERT INTO t_entrega
            (id_orden, id_empleado, id_dia, id_mes, "id_año", direccion_entrega, estado_entrega)
            VALUES (%s, %s, %s, %s, %s, %s, 'Programado')
            """,
            (
                id_orden,
                session["empleado_id"],
                id_dia,
                id_mes,
                id_anio,
                cot["direccion"] or "Recojo en taller / Lima",
            ),
        )
        conn.commit()
        flash(f"Cotización #{id_cot} aprobada → Orden {codigo_os} generada.", "ok")
    except Exception as e:
        conn.rollback()
        flash(f"Error al aprobar: {e}", "error")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("admin_panel"))


@app.route("/admin/actualizar_orden/<int:id_orden>", methods=["POST"])
@admin_required
def actualizar_orden(id_orden):
    est_const = request.form.get("estado_construccion")
    est_ped = request.form.get("estado_pedido")
    est_ent = request.form.get("estado_entrega")

    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            UPDATE t_orden_venta
            SET estado_construccion = %s, estado_pedido = %s
            WHERE id_orden = %s
            """,
            (est_const, est_ped, id_orden),
        )
        if est_ent:
            cur.execute(
                "UPDATE t_entrega SET estado_entrega = %s WHERE id_orden = %s",
                (est_ent, id_orden),
            )
        conn.commit()
        flash(f"Orden #{id_orden} actualizada.", "ok")
    except Exception as e:
        conn.rollback()
        flash(f"Error al actualizar orden: {e}", "error")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("admin_panel"))


@app.route("/admin/registrar_pago", methods=["POST"])
@admin_required
def registrar_pago():
    id_orden = request.form.get("id_orden")
    id_pa = request.form.get("id_pa")
    tipo_comprobante = request.form.get("tipo_comprobante")
    tipo_pago = request.form.get("tipo_pago")
    monto = request.form.get("monto")
    nro_operacion = request.form.get("nro_operacion", "").strip()

    conn = get_db()
    cur = conn.cursor()
    try:
        id_dia, id_mes, id_anio = obtener_o_crear_fecha(cur)
        cur.execute(
            """
            INSERT INTO com_pa
            (id_orden, id_pa, id_dia, id_mes, "id_año", tipo_comprobante, tipo_pago, monto, estado_pago, nro_operacion)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'Confirmado', %s)
            """,
            (id_orden, id_pa, id_dia, id_mes, id_anio, tipo_comprobante, tipo_pago, monto, nro_operacion),
        )
        conn.commit()
        flash("Comprobante y pago digital registrados en Neon.", "ok")
    except Exception as e:
        conn.rollback()
        flash(f"Error al registrar pago: {e}", "error")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("admin_panel"))


@app.route("/admin/agregar_producto", methods=["POST"])
@admin_required
def agregar_producto():
    id_cate_prod = request.form.get("id_cate_prod")
    nombre_producto = request.form.get("nombre_producto", "").strip()
    medidas = request.form.get("medidas", "").strip()
    precio = request.form.get("precio")
    imagen_final = guardar_imagen_producto(
        request.files.get("imagen_archivo"),
        request.form.get("imagen_url"),
    )

    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO t_producto (id_cate_prod, nombre_producto, medidas, precio, imagen_url)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (id_cate_prod, nombre_producto, medidas, precio, imagen_final),
        )
        conn.commit()
        flash("Nuevo producto/servicio agregado con imagen al catálogo.", "ok")
    except Exception as e:
        conn.rollback()
        flash(f"Error al agregar producto: {e}", "error")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("admin_panel"))


@app.route("/admin/actualizar_imagen/<int:id_prod>", methods=["POST"])
@admin_required
def actualizar_imagen(id_prod):
    imagen_final = guardar_imagen_producto(
        request.files.get("imagen_archivo"),
        request.form.get("imagen_url"),
    )
    if not imagen_final:
        flash("Selecciona una imagen de tu PC o pega una URL válida.", "error")
        return redirect(url_for("admin_panel"))

    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute(
            "UPDATE t_producto SET imagen_url = %s WHERE id_producto = %s",
            (imagen_final, id_prod),
        )
        conn.commit()
        flash(f"Imagen actualizada para el producto #{id_prod}.", "ok")
    except Exception as e:
        conn.rollback()
        flash(f"Error al actualizar imagen: {e}", "error")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("admin_panel"))


@app.route("/admin/agregar_material", methods=["POST"])
@admin_required
def agregar_material():
    nombre_material = request.form.get("nombre_material", "").strip()
    stock_actual = request.form.get("stock_actual")
    stock_minimo = request.form.get("stock_minimo")
    unidad = request.form.get("unidad", "").strip()

    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute(
            """
            INSERT INTO t_material (nombre_material, stock_actual, stock_minimo, unidad)
            VALUES (%s, %s, %s, %s)
            """,
            (nombre_material, stock_actual, stock_minimo, unidad),
        )
        conn.commit()
        flash("Material agregado al inventario.", "ok")
    except Exception as e:
        conn.rollback()
        flash(f"Error al agregar material: {e}", "error")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("admin_panel"))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)